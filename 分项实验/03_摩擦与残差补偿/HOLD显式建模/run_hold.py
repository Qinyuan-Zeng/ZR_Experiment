"""Offline HOLD development and sealed historical diagnostics on the original grid."""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from identify import NAMES, P95_TOL, fit, measure, predict

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "收尾与E"))
from frozen_replay import predict as frozen_predict, sha, weight
from replay import c

SOURCES = {
    "D": ROOT / "联合建模_v1/joint_samples.csv.gz",
    "H": ROOT / "收尾与E/pvt_qualification/Z-CLOSEOUT-PVT01/supplement_selection/selection_waves.csv.gz",
    "E02": ROOT / "收尾与E/E/manifest/Z-CLOSEOUT-E02/waveforms.csv.gz",
    "APP01": ROOT / "应用导向E/results/Z-E-APP-01/S1-recapture/waveforms.csv.gz",
}
OUT = HERE / "结果"
MODELS = ("M0", "M1", "M2", "M3")
WINDOWS = ((0, .2), (.2, 1), (1, 2), (.2, 2), (2, 4), (4, 6))


def save(name, obj):
    (OUT / name).write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")


def load(name):
    path = SOURCES[name]
    g = pd.read_csv(path, low_memory=False)
    if name == "D":
        g = g.loc[g.cohort.eq("D")]
    if name == "H":
        g = g.loc[g.family.eq("H")]
    g = g.reset_index(drop=True)
    ticks = g.groupby("trace").frame.diff().dropna()
    assert len(g) and ticks.eq(100).all(), name
    g["direction"] = pd.to_numeric(g.direction).fillna(0).astype(int)
    g["target"] = 0
    hold = g.phase.eq("hold")
    # Each HOLD uses its commanded position cell. All archived targets lie on the 500-pulse lattice.
    epoch = (~hold | g.groupby("trace").hold_age_s.diff().lt(0)).cumsum()
    final = g.loc[hold].groupby(["trace", epoch[hold]]).x_pulse.transform("median")
    target = np.rint(final / 500).astype(int) * 500
    assert (final-target).abs().le(10).all(), name
    g.loc[hold, "target"] = target
    g["valid_hold"] = hold & g.candidate & g.hold_zero & g.direction.ne(0) & g.m1_raw.notna()
    g["residual"] = (g.current_raw - g.m1_raw).where(g.valid_hold)
    return g


def slices(g):
    yield "motion", g.loc[g.phase.isin(["accelerate", "cruise", "brake", "startup", "near_zero"])]
    yield "hold", g.loc[g.phase.eq("hold")]
    for lo, hi in WINDOWS:
        sub = g.loc[g.hold_age_s.ge(lo-1e-9) & g.hold_age_s.lt(hi-1e-9)]
        # Exclude trials whose scheduled HOLD does not cover this window.
        end = g.loc[g.phase.eq("hold")].groupby("trace").hold_age_s.max()
        if hi > 2:
            sub = sub.loc[sub.trace.isin(end.index[end.ge(hi-.00501)])]
        yield f"{lo:g}-{hi:g}s", sub


def residual_analysis(data):
    trial = []
    for dataset, g in data.items():
        for window, sub in slices(g):
            if window == "motion":
                continue
            for trace, q in sub.groupby("trace"):
                row = q.iloc[0]
                trial.append(dict(dataset=dataset, trace=trace, window=window, target=row.target,
                                  direction=row.direction, speed_mm_s=row.speed,
                                  **measure(q, pd.Series(0., index=q.index), q.valid_hold, observed="residual")))
    t = pd.DataFrame(trial)
    t.to_csv(OUT / "保持残差逐试次.csv", index=False)
    group = t.groupby(["dataset", "window", "direction", "target", "speed_mm_s"])
    group.agg(repeats=("bias", "count"), mean_raw=("bias", "mean"), repeat_sd_raw=("bias", "std"),
              minimum_raw=("bias", "min"), maximum_raw=("bias", "max")).reset_index().to_csv(
        OUT / "保持残差工况.csv", index=False)


def select(d, h):
    d = d.loc[d.phase.eq("hold")]
    h = h.loc[h.phase.eq("hold")]
    assert sorted(d["round"].unique()) == [1, 2, 3]
    oof = pd.DataFrame(index=d.index, columns=NAMES, dtype=float)
    folds = {}
    for round_id in (1, 2, 3):
        test = d.loc[d["round"].eq(round_id)]
        train = d.loc[~d["round"].eq(round_id)]
        folds[str(round_id)] = {k: fit(train, k) for k in NAMES}
        for name, model in folds[str(round_id)].items():
            oof.loc[test.index, name] = predict(test, model)
    models = {k: fit(d, k) for k in NAMES}
    middle = d.loc[d.target.eq(16000)]
    edges = {k: fit(d.loc[d.target.ne(16000)], k) for k in NAMES}
    position = pd.DataFrame({k: predict(middle, v) for k, v in edges.items()})
    external = pd.DataFrame({k: predict(h, v) for k, v in models.items()})
    rows = []

    def record(label, g, pred):
        common = g.valid_hold & pred.notna().all(axis=1)
        for name in NAMES:
            for scope, mask in (("common", common), ("own", g.valid_hold & pred[name].notna())):
                rows.append(dict(split=label, model=name, support=scope,
                                 **measure(g, pred[name], mask, observed="residual")))

    record("D_oof", d, oof)
    for r in (1, 2, 3):
        test = d.loc[d["round"].eq(r)]
        record(f"D_round_{r}", test, oof.loc[test.index])
    record("D_16k", middle, position)
    for (sg, target), test in middle.groupby(["direction", "target"]):
        record(f"D_16k_direction_{sg}", test, position.loc[test.index])
    record("H_all", h, external)
    for speed, test in h.groupby("speed"):
        record(f"H_speed_{speed:g}", test, external.loc[test.index])
    pd.DataFrame(rows).to_csv(OUT / "候选验证.csv", index=False)
    table = pd.DataFrame(rows).query("split == 'D_oof' and support == 'common'").set_index("model")
    chosen = "H0"
    decisions = []
    for k in NAMES[1:]:
        base, sub = table.loc[chosen], table.loc[k]
        gain = 1-sub.rmse/base.rmse
        p95_increase = sub.p95-base.p95
        upgraded = gain >= .05 and p95_increase <= P95_TOL
        decisions.append(dict(candidate=k, reference=chosen, rmse_gain=float(gain),
                              p95_increase=float(p95_increase), upgraded=bool(upgraded)))
        if upgraded:
            chosen = k
    save("开发封存.json", dict(choice=chosen, transition_ms=100, decisions=decisions,
                            source_hashes={k:sha(v) for k,v in SOURCES.items() if k in ("D","H")},
                            mechanism_hashes={str(x.relative_to(ROOT.parent)):sha(x)
                                              for x in (c.prep.POSITION,c.prep.ALPHA,c.prep.FRICTION)},
                            t1_sha256=sha(weight("T1")), parameters=models, folds=folds, edge_fit=edges))
    return chosen, models[chosen], oof[chosen]


def ablate(g, explicit, duration=.1):
    shaped, original, supported = frozen_predict(g, "T1")
    if "T1" in g:
        assert np.array_equal(np.isfinite(original), g.T1.notna())
        assert np.nanmax(abs(original-g.T1)) < 1e-5
        assert np.array_equal(supported, g.T1_native)
    g = g.copy()
    hold = g.phase.eq("hold")
    m3_mechanism = shaped.ip_raw + shaped.ia_raw + shaped.if_raw
    delta = pd.Series(original, index=g.index)-m3_mechanism
    frac = (g.hold_age_s.fillna(0)/duration).clip(0, 1)
    w = frac*frac*(3-2*frac)
    g["M0"] = g.m1_raw.where(g.candidate)
    g["M1"] = pd.Series(original, index=g.index).where(supported)
    g["M2"] = g.M0.where(~hold, (g.m1_raw+explicit).where(g.valid_hold))
    blend = m3_mechanism + (1-w)*delta.where(w.lt(1), 0.) + w*explicit.where(w.gt(0), 0.)
    g["M3"] = g.M1.where(~hold, blend.where(g.valid_hold & (supported | w.eq(1))))
    return g


def outputs(dataset, g, suffix, metrics, switches):
    dimensions = [("all", g)]
    for col in ("family", "session", "unit", "direction", "speed", "target"):
        if col in g:
            dimensions += [(f"{col}:{key}", sub) for key, sub in g.groupby(col)]
    if "condition" in g:
        dimensions += [(f"condition:{key}", sub) for key, sub in g.groupby("condition")]
    for group, sub in dimensions:
        for window, q in slices(sub):
            if q.empty:
                continue
            common = q[list(MODELS)].notna().all(axis=1)
            for model in MODELS:
                for support, mask in (("common", common), ("own", q[model].notna())):
                    metrics.append(dict(dataset=dataset, transition_ms=suffix, group=group,
                                        window=window, model=model, support=support,
                                        **measure(q, q[model], mask)))
    for trace, q in g.groupby("trace"):
        first = q.phase.eq("hold") & ~q.phase.eq("hold").shift(fill_value=False)
        for onset in q.index[first]:
            t = q.loc[onset, "time_s"]
            sub = q.loc[q.time_s.between(t-.100001,t+.200001)]
            common = sub[list(MODELS)].notna().all(axis=1)
            for model in MODELS:
                for scope, covered in (("common", common), ("own", sub[model].notna())):
                    pairs = covered & covered.shift(fill_value=False)
                    delta = sub[model].diff()
                    switches.append(dict(dataset=dataset, transition_ms=suffix, trace=trace,
                                         onset_s=t, model=model, support=scope, pairs=int(pairs.sum()),
                                         expected_pairs=len(sub)-1, max_jump_raw=delta[pairs].abs().max(),
                                         onset_jump_raw=delta.loc[onset] if pairs.loc[onset] else None))


def main():
    OUT.mkdir(exist_ok=True)
    d, h = (load(k) for k in ("D", "H"))
    residual_analysis(dict(D=d,H=h))
    chosen, model, d_pred = select(d,h)
    metrics, switches = [], []
    for key, g, estimate in (("D_oof",d,d_pred.reindex(d.index)), ("H",h,predict(h,model))):
        for ms in (50, 100, 200):
            outputs(key, ablate(g,estimate,ms/1000), ms, metrics, switches)
    # Historical E is opened only after the development models and the 100 ms protocol are sealed.
    historical = {}
    for key in ("E02", "APP01"):
        path = SOURCES[key]
        if key == "E02" or path.is_file():
            g = load(key)
            outputs(key, ablate(g,predict(g,model)), 100, metrics, switches)
            historical[key] = dict(sha256=sha(path), trials=sorted(g.unit.unique()))
    pd.DataFrame(metrics).to_csv(OUT/"消融指标.csv",index=False)
    pd.DataFrame(switches).to_csv(OUT/"切换连续性.csv",index=False)
    save("诊断来源.json", historical)
    print(chosen,{k:len(v["trials"]) for k,v in historical.items()})


if __name__ == "__main__":
    main()
