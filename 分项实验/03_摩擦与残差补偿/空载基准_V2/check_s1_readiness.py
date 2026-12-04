"""Read-only S1 preparation audit. Temporary replay output never replaces history."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

from v2_inference import AnchorState, ZRA_BaseModel_V2

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for directory in ("scripts", "D-EXT", "APP-02", "联合建模_v1"):
    sys.path.insert(0, str(ROOT / directory))

from prepare_joint import ALPHA, FRICTION, POSITION
from run_ext import ledger as dext_ledger
import analysis_ext
import analysis_app02 as app
import app02


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inference_checks():
    sources = {"position": POSITION, "alpha": ALPHA, "friction": FRICTION}
    actual = {key: sha(path) for key, path in sources.items()}
    provenance = read(ROOT / "B0/audit_provenance.json")
    assert actual == {key: provenance[k] for key, k in (
        ("position", "position_model_sha256"), ("alpha", "alpha_source_sha256"),
        ("friction", "friction_model_sha256"))}
    position = read(POSITION)
    model = ZRA_BaseModel_V2(position, read(ALPHA)["alpha"], read(FRICTION)["models"]["F1"], .5)
    def step(v, x=16491, braking=False, contact=False, feedback=100):
        return model.step(x_encoder_pulse=x, v_pulse_s=v, a_pulse_s2=0,
                          direction_memory=1, residual_raw=0, feedback_raw=feedback,
                          cruise_allowed=True, braking=braking, contact_risk=contact)
    for v in (0, 1000, 2000, 2000, 1800, 2000, 2000, 2000, 2000):
        assert step(v)["bias_raw"] == 0
        assert model.anchor.state == AnchorState.WAITING
    assert step(2000)["bias_raw"] == 0 and model.anchor.state == AnchorState.ANCHORING
    old = model.anchor.bias_raw
    assert step(1800)["bias_raw"] == old and model.anchor.bias_raw != old
    step(1550)
    assert model.anchor.state == AnchorState.WAITING
    for _ in range(5):
        step(2000)
    old = model.anchor.bias_raw
    assert step(10000, braking=True, feedback=9999)["bias_raw"] == old
    assert step(10000, feedback=9999)["bias_raw"] == old == model.anchor.bias_raw
    model.begin_trial()
    arrival = step(0, contact=True)["mechanism_raw"]
    assert arrival == np.interp(16491,position["node_pulse"],position["current_raw"])
    assert step(0,x=16500)["mechanism_raw"] != arrival
    assert step(10000, feedback=9999)["bias_raw"] == old == model.anchor.bias_raw
    print("Inference tests passed:", actual)


def dext_check():
    expected_dir = analysis_ext.OUT
    known = dext_ledger()
    assert len(known) == 27
    with TemporaryDirectory() as tmp:
        try:
            analysis_ext.OUT = Path(tmp)
            analysis_ext.summarize(known)
            for name in ("逐试次分窗.csv", "工况汇总.csv", "锚点对照.csv"):
                a, b = (pd.read_csv(p / name) for p in (expected_dir, analysis_ext.OUT))
                pd.testing.assert_frame_equal(a,b,check_dtype=False,atol=1e-8,rtol=1e-8)
        finally:
            analysis_ext.OUT = expected_dir
    print("D-EXT historical Ip residual tables reproduced:", Counter(q["session"] for q in known.values()))


def app_check():
    known, _ = app02.ledger()
    sealed = read(app02.DIR / "S1-blind-seal.json")
    assert len(known) == 14 and sealed["accepted"] == {k:r["attempt"] for k,r in known.items()}
    marker = read(app02.DIR / "S1-score-complete.json")
    for name, expected in marker["result_hashes"].items():
        assert sha(app.OUT / name) == expected
    plan = app02.slots(read(app02.DIR / "point_table.json"))
    session = read(app02.DIR / "S1.json")["session"]
    trials = []
    for t in plan:
        if t["role"] != "core":
            continue
        record = known[t["id"]]
        frame = app.replay_grid(t, app.HERE/"data/raw"/app02.ID/record["attempt"], session)
        frame["actual_v"] = record["quality"]["measured_speed_mm_s"]
        trials.append(frame)
    core = pd.concat(trials, ignore_index=True)
    motion, hold = app.compare(core, read(app02.TRACK)["full"]["SPL"])
    metric = [
        app.stats(core.loc[core.phase.isin(app.PHASES)], motion.loc[core.phase.isin(app.PHASES)], "loading"),
        app.stats(core.loc[core.hold_age_s.ge(.2-1e-9)&core.hold_age_s.lt(2-1e-9)],
                  hold.loc[core.hold_age_s.ge(.2-1e-9)&core.hold_age_s.lt(2-1e-9)],"hold"),
    ]
    recorded = pd.read_csv(app.OUT/"逐试次分窗分相位.csv")
    recorded = recorded.loc[recorded.group.eq("core_all") & recorded.window.isin(("all","0.2-2s"))]
    for data, (_, ref) in zip(metric, recorded.iterrows()):
        for key in ("expected","valid","rmse","p95","bias"):
            assert np.isclose(data[key],ref[key]), (key,data[key],ref[key])
        print("APP-02 historical T1/SPL:", {k:data[k] for k in ("valid","expected","rmse","p95","bias")})


if __name__ == "__main__":
    checks = {"inference":inference_checks,"dext":dext_check,"app":app_check}
    for name in sys.argv[1:] or checks:
        checks[name]()

