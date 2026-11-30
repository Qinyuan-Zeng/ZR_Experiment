"""Frozen T1 scoring for the independently captured application trials."""
import numpy as np
import pandas as pd

from replay import candidate_tables, grid_trace

HOLD = {"hold_0-0.2": (0, 4000), "hold_0.2-1": (4000, 20000),
        "hold_1-2": (20000, 40000), "hold_0.2-2": (4000, 40000),
        "hold_2-4": (40000, 80000)}
CORE = ("hold_0.2-1", "hold_1-2", "hold_0.2-2")
PHASES = ("accelerate", "cruise", "brake", "startup", "near_zero")


def grade(rmse, p95, hold):
    a, b = ((8, 16), (12, 25)) if hold else ((10, 20), (15, 30))
    if rmse <= a[0] and p95 <= a[1]:
        return "A"
    return "B" if rmse <= b[0] and p95 <= b[1] else "C"


def slices(t, settled, hold_ms):
    yield "motion", t.phase.isin(PHASES)
    for phase in PHASES:
        yield phase, t.phase.eq(phase)
    age = t.frame - settled
    for name, (start, end) in HOLD.items():
        if end <= hold_ms * 20:
            mask = age.ge(start) & age.lt(end)
            if int(mask.sum()) != (end - start) // 100:
                raise ValueError(f"Incomplete {name} grid")
            yield name, mask


def summarize(parts, tier, condition, session, phase):
    arrays = [part.loc[part.eligible, "error_raw"].to_numpy() for part in parts]
    expected = sum(map(len, parts))
    supported = sum(map(len, arrays))
    row = dict(tier=tier, condition=condition, session=session, phase=phase,
               repeats=len(parts), supported_trials=sum(bool(len(a)) for a in arrays),
               expected=expected, supported=supported, coverage=supported / expected if expected else None,
               frozen_strict=sum(int(p.T1_strict.sum()) for p in parts),
               extended=sum(int(p.T1_extra.sum()) for p in parts),
               without_output=sum(int((~np.isfinite(p.T1)).sum()) for p in parts), grade="insufficient")
    if not supported:
        return row
    nonempty = [(p, a) for p, a in zip(parts, arrays) if len(a)]
    errors = np.concatenate([a for _, a in nonempty])
    weights = np.concatenate([np.full(len(a), 1 / len(a)) for _, a in nonempty])
    order = np.argsort(np.abs(errors))
    cumulative = np.cumsum(weights[order])
    p95 = abs(errors[order[np.searchsorted(cumulative, .95 * cumulative[-1])]])
    means = np.array([a.mean() for _, a in nonempty])
    rmse = np.sqrt(np.mean([np.mean(a * a) for _, a in nonempty]))
    worst, _ = max(nonempty, key=lambda item: np.mean(item[1] ** 2))
    peak = max((p.loc[p.eligible].loc[lambda s: s.error_raw.abs().idxmax()] for p, _ in nonempty),
               key=lambda s: abs(s.error_raw))
    row.update(rmse_raw=rmse, mae_raw=np.mean([np.abs(a).mean() for _, a in nonempty]),
               p95_raw=p95, bias_raw=means.mean(),
               repeat_bias_sd_raw=means.std(ddof=1) if len(means) > 1 else None,
               within_window_current_sd_raw=np.mean([p.current_raw.std(ddof=0) for p, _ in nonempty]),
               peak_error_raw=peak.error_raw, peak_trial=peak.trace, peak_frame=int(peak.frame),
               worst_rmse_trial=worst.trace.iloc[0])
    if len(nonempty) == len(parts):
        row["grade"] = grade(rmse, p95, phase in HOLD)
    for key, value in list(row.items()):
        if key.endswith("_raw") and value is not None:
            row[key[:-4] + "_mA"] = value * 1.2
    return row


def score(records, output):
    groups = {}
    streams = {}
    gaps = []
    for slot, session, watch, legs in records:
        grid, _ = grid_trace(watch, slot, session, legs)
        t = candidate_tables(grid, ["T1"])
        t["error_raw"] = t.current_raw - t.T1
        t["condition"] = slot["condition"]
        t["eligible"] = t.T1_strict & ~(t.phase.isin(PHASES) & (slot["condition"] == "P1"))
        streams[slot["id"]] = t
        for phase, mask in slices(t, legs[0]["settled"], slot["hold_ms"][0]):
            part = t.loc[mask]
            for key in (("trial", slot["id"], session), ("cell", slot["condition"], session),
                        ("condition", slot["condition"], "all"), ("session", "all", session),
                        ("all", "all", "all")):
                # P1 motion is a dedicated boundary result, outside the in-domain motion pool.
                if key[0] in ("session", "all") and slot["condition"] == "P1" and phase not in HOLD:
                    continue
                groups.setdefault((*key, phase), []).append(part)
            missing = part.loc[~part.eligible, "frame"].to_numpy(dtype=int)
            for run in np.split(missing, np.flatnonzero(np.diff(missing) != 100) + 1):
                if len(run):
                    gaps.append(dict(trial=slot["id"], phase=phase, first_frame=int(run[0]),
                                     end_frame_exclusive=int(run[-1] + 100), duration_s=len(run) * .005))
    metrics = pd.DataFrame([summarize(parts, *key) for key, parts in groups.items()])
    metrics.to_csv(output / "metrics.csv", index=False)
    pd.concat(streams.values()).to_csv(output / "waveforms.csv.gz", index=False)
    pd.DataFrame(gaps, columns=["trial", "phase", "first_frame", "end_frame_exclusive", "duration_s"]).to_csv(
        output / "coverage_gaps.csv", index=False)
    peaks = []
    for row in metrics.dropna(subset=["peak_frame"])[["peak_trial", "peak_frame"]].drop_duplicates().itertuples(index=False):
        stream = streams[row.peak_trial]
        peaks.append(stream.loc[(stream.frame - row.peak_frame).abs() <= 2000].assign(peak_frame=int(row.peak_frame)))
    (pd.concat(peaks) if peaks else pd.DataFrame()).to_csv(output / "peak_windows.csv", index=False)

    cells = metrics.loc[metrics.tier.eq("cell")]
    trials = metrics.loc[metrics.tier.eq("trial")]
    comparisons = []
    for (condition, phase), pair in cells.groupby(["condition", "phase"]):
        if len(pair) != 2:
            continue
        pair = pair.sort_values("session")
        biases = pair.bias_raw.to_numpy()
        individual = trials.loc[trials.condition.str.endswith("-" + condition) & trials.phase.eq(phase), "bias_raw"]
        limit = 12 if phase in HOLD else 15
        same_sign = len(individual) == 4 and (individual.gt(0).all() or individual.lt(0).all())
        comparisons.append(dict(condition=condition, phase=phase, first=pair.session.iloc[0],
                                second=pair.session.iloc[-1], bias_change_raw=biases[-1] - biases[0],
                                recurrent_bias=bool(same_sign and np.all(np.abs(biases) > limit))))
    pd.DataFrame(comparisons, columns=["condition", "phase", "first", "second", "bias_change_raw", "recurrent_bias"]).to_csv(output / "session_comparisons.csv", index=False)
    holds = trials.loc[trials.phase.isin(HOLD), ["condition", "session", "phase", "bias_raw", "within_window_current_sd_raw"]]
    changes = []
    for (trial, session), windows in holds.groupby(["condition", "session"]):
        values = windows.set_index("phase").bias_raw
        for left, right in zip(("hold_0-0.2", "hold_0.2-1", "hold_1-2"),
                               ("hold_0.2-1", "hold_1-2", "hold_2-4")):
            if left in values and right in values:
                changes.append(dict(trial=trial, session=session, first=left, second=right,
                                    bias_change_raw=values[right] - values[left]))
    pd.DataFrame(changes).to_csv(output / "hold_window_changes.csv", index=False)
    ranked = metrics.loc[~metrics.tier.eq("trial")]
    required = ranked.phase.isin(CORE)
    required |= ranked.phase.isin(("motion", "cruise")) & ranked.condition.ne("P1")
    # Mixed-speed pools contain deliberately excluded short ramps. Judge each ramp at its own condition.
    required |= (ranked.tier.isin(("cell", "condition")) & ranked.phase.isin(("accelerate", "brake"))
                 & ranked.supported.gt(0))
    ranked = ranked.assign(primary=required)
    ranked.to_csv(output / "scope.csv", index=False)
    failed = ranked.loc[ranked.primary & ~ranked.grade.isin(("A", "B"))]
    levels = ("A", "B", "C", "insufficient")
    worst_grade = max(ranked.loc[ranked.primary, "grade"], key=levels.index)
    return dict(candidate="T1", trials=len(streams), primary_grade=worst_grade, primary_metrics_pass=failed.empty,
                primary_failures=len(failed), purpose_review_required=True)

