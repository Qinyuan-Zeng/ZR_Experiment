"""Derive like-for-like diagnostic tables from the completed one-shot result."""
import numpy as np
import pandas as pd

from prepare_blind import OUT, r

MODELS = {"R0": "R0", "C0_anchor_off": "I0_hat_anchor_off", "C0_base_clamped": "I0_hat"}
METRICS = ("rmse", "mae", "p95", "bias")
RAW_TO_MA = 1.2


def read_data():
    main = pd.read_csv(OUT / "predictions_5ms.csv.gz")
    aux = pd.read_csv(OUT / "diagnostic_predictions_5ms.csv.gz")
    assert main[["trial", "frame"]].equals(aux[["trial", "frame"]])
    assert main.trial.nunique() == 90 and main.groupby("trial").frame.diff().dropna().eq(100).all()
    for name in aux.columns[2:]:
        main[name] = aux[name]
    return main


def subsets(table):
    e = table.group.eq("E")
    return {"D2": table.group.eq("D2"), "E": e, "E_single": e & table.subset.eq("single"),
            "E_dual": e & table.subset.eq("dual")}


def add_units(row):
    for metric in METRICS:
        value = row.pop(metric)
        row[f"{metric}_raw"] = value
        row[f"{metric}_mA"] = value * RAW_TO_MA if value is not None else None
    return row


def csv_file(name, rows):
    pd.DataFrame(rows).to_csv(OUT / name, index=False, encoding="utf-8-sig", mode="x")


def calculate():
    g = read_data()
    scopes = subsets(g)
    vectors = {key: g[col].to_numpy() for key, col in MODELS.items()}
    extended = []
    breakdown = []

    def add(rows, mask, **labels):
        models = vectors if rows is extended else {"C0_base_clamped": vectors["C0_base_clamped"]}
        for name, values in models.items():
            rows.extend(add_units(dict(**labels, model=name, **x)) for x in r.score(g, values, mask))

    for subset, mask in scopes.items():
        add(extended, mask, scope=subset)
        for field in ("session", "direction"):
            for level in sorted(g.loc[mask, field].unique()):
                add(breakdown, mask & g[field].eq(level), scope=subset, field=field, level=level)
        for session in ("B1", "B2"):
            selected = mask & g.session.eq(session)
            for level, test in (("first_6", g.ordinal.le(6)), ("later", g.ordinal.gt(6))):
                add(breakdown, selected & test, scope=subset, field="session_ordinal", level=f"{session}:{level}")

    for condition in sorted(g.loc[scopes["D2"], "condition"].unique()):
        add(breakdown, scopes["D2"] & g.condition.eq(condition), scope="D2", field="condition", level=condition)
    for scope, field in (("E_single", "target_pulse"), ("E_dual", "low_speed")):
        for val in sorted(g.loc[scopes[scope], field].unique()):
            mask = scopes[scope] & g[field].eq(val)
            add(breakdown, mask, scope=scope, field=field, level=int(val))
            for direction in (1, -1):
                add(breakdown, mask & g.direction.eq(direction), scope=scope, field=field+"_direction",
                    level=f"{int(val)}:{direction:+d}")
            for session in ("B1", "B2"):
                add(breakdown, mask & g.session.eq(session), scope=scope, field=field+"_session",
                    level=f"{int(val)}:{session}")

    # The sensitivity resets at physical-session boundaries and changes no weights or scoring masks.
    resuming = g.groupby("session").launch_id.nunique()
    for scope, mask in {**scopes, "B1_all":g.session.eq("B1"), "B2_all":g.session.eq("B2"),
                        "B1-045":g.trial.eq("B1-045")}.items():
        main = list(r.score(g, vectors["C0_base_clamped"], mask))
        continuous = list(r.score(g, g.I0_hat_session_anchor.to_numpy(), mask))
        for old, new in zip(main, continuous, strict=True):
            assert (old["mode"], old["window"], old["points"]) == (new["mode"], new["window"], new["points"])
            row = add_units(dict(scope=scope, field="anchor_reset", level="actual_session_id",
                                 model="C0_base_clamped_sensitivity", **new))
            for key in METRICS:
                delta = new[key]-old[key] if new[key] is not None else None
                row[f"delta_{key}_raw_vs_launch"] = delta
                row[f"delta_{key}_mA_vs_launch"] = delta * RAW_TO_MA if delta is not None else None
            breakdown.append(row)

    checks = []
    for trial, q in g.groupby("trial", sort=False):
        braking = q[q.braking]
        before = q.iloc[:q.index.get_loc(braking.index[0])] if len(braking) else q
        arrival_index = np.flatnonzero(q.arrival_age_s.ge(0).to_numpy())[0]
        checks.append(dict(trial=trial, session=q.session.iloc[0], group=q.group.iloc[0], subset=q.subset.iloc[0],
                           condition=q.condition.iloc[0], ordinal=int(q.ordinal.iloc[0]),
                           pre_braking_cruise_points=int(before.cruise.sum()),
                           pre_braking_max_contiguous_cruise_points=max_contiguous(before.cruise.to_numpy()),
                           anchor_first_braking_elapsed_s=braking.elapsed_s.iloc[0] if len(braking) else None,
                           bias_changed_in_trial=bool(q.anchor_bias.diff().fillna(0).ne(0).any()),
                           arrival_adjacent_prediction_delta_raw=q.I0_hat.iloc[arrival_index]-q.I0_hat.iloc[arrival_index-1],
                           arrival_adjacent_feedback_delta_raw=q.current_raw.iloc[arrival_index]-q.current_raw.iloc[arrival_index-1]))
    assert g.loc[g.session.eq("B2"), "I0_hat"].equals(g.loc[g.session.eq("B2"), "I0_hat_session_anchor"])
    assert resuming.to_dict()=={"B1":2, "B2":1}
    csv_file("extended_comparison_raw_mA.csv", extended)
    csv_file("session_and_direction_breakdown.csv", breakdown)
    csv_file("trial_anchor_events.csv", checks)


def max_contiguous(values):
    edges = np.diff(np.r_[False, values, False].astype(int))
    return int(max(np.flatnonzero(edges==-1)-np.flatnonzero(edges==1), default=0))


if __name__ == "__main__":
    calculate()

