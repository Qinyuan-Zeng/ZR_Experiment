"""Frozen, causal ZRA force estimator. One instance per machine launch.

Call reset at each motion segment, then step at 5 ms using native 50 us
histories ending at the current frame. The instance carries the anchor value
across resets. Create a new instance at an independent startup.
"""

import argparse
import hashlib
import json
import math
from pathlib import Path
from types import ModuleType


ROOT = Path(__file__).resolve().parents[1]
MODEL_PATH = ROOT / "models" / "p4_2_force_model_v1.json"
V2_ROOT = ROOT.parent / "03_摩擦与残差补偿" / "空载基准_V2"
SEAL_PATH = V2_ROOT / "freeze" / "freeze_seal.json"
RELEASE = V2_ROOT / "冻结前定型_Z-V2-DEV" / "release"
V2_MODEL = RELEASE / "Z-V2-MODEL-01_frozen_model.json"
V2_CODE = RELEASE / "v2_frozen_inference.py"
MODEL_SHA = "eb0253d417c2773af2f2ae733bf4836c554c70bc6dce2bfd1b7a95c2727f52b7"
SEAL_SHA = "0b222aabb847e384e6cb6eb0253cda73889dce1b1e12ec553c3185b6998c8587"
V2_MODEL_SHA = "38724712ab5fbf289bf3082c33d92ba7436bbfeaa2deacc9e829fe4c7af8c954"
V2_CODE_SHA = "7ad64dbda0f6e8af10f648da98fa28d854f3c238f2ae9071249a24a9dd5d5f70"
HISTORY = 661
TICK = .00005
GRID = 100
CONTACT_RISK_PULSE = 16000


def checked_bytes(content, expected, name):
    if hashlib.sha256(content).hexdigest() != expected:
        raise ValueError(f"SHA-256 mismatch: {name}")
    return content


def checked(path, expected):
    return checked_bytes(path.read_bytes(), expected, path)


class ZRA_ForceEstimator_V1:
    """Frozen A2 baseline and linear residual-to-force map, with signed output."""

    def __init__(self):
        model = json.loads(checked(MODEL_PATH, MODEL_SHA))
        seal = json.loads(checked(SEAL_PATH, SEAL_SHA))
        sources = {}
        for path, expected in ((V2_MODEL, V2_MODEL_SHA), (V2_CODE, V2_CODE_SHA)):
            key = path.relative_to(ROOT.parent).as_posix()
            if seal["files"].get(key) != expected:
                raise ValueError(f"Frozen V2 seal entry mismatch: {key}")
            sources[path] = checked(path, expected)
        if model["unloaded_baseline"]["v2_seal_sha256"] != SEAL_SHA:
            raise ValueError("P4-2 model references a different V2 seal")
        # Execute the exact verified bytes without a module cache or bytecode writes.
        module = ModuleType("_zra_v2_frozen")
        module.__file__ = str(V2_CODE)
        exec(compile(sources[V2_CODE], str(V2_CODE), "exec"), module.__dict__)
        v2_model = json.loads(sources[V2_MODEL])
        self._baseline = module.ZRA_BaseModel_V2(v2_model, anchor_enabled=True)
        self._force_map = model["force_map"]
        self.model_id = model["model_id"]
        self.alignment_frames = model["development_oof_summary_gf"]["alignment_frames_50us"]
        self.n_per_gf = self._force_map["N_per_gf"]
        self.ai_link_sha256 = model["source_sha256"]["models/p4_0_ai_link_v1.json"]
        self.sha256 = {"force_model": MODEL_SHA, "v2_seal": SEAL_SHA,
                       "v2_model": V2_MODEL_SHA, "v2_inference": V2_CODE_SHA}

    def reset(self, prev_return_dir, pre_hold_s):
        """Reset segment dynamics and latch, preserving the same-launch anchor."""
        if prev_return_dir not in (-1, 0, 1) or not math.isfinite(pre_hold_s) or pre_hold_s < 0:
            raise ValueError("Invalid preceding direction or stationary duration")
        self._baseline.reset(prev_return_dir, pre_hold_s)

    def step(self, encoder_history, planner_position_history, planner_velocity_history,
             current_feedback_raw, *, contact_risk=False):
        """Use native planner velocity in pulse per 50 us frame."""
        if min(map(len, (encoder_history, planner_position_history, planner_velocity_history))) < HISTORY:
            raise ValueError("661 causal native frames required")
        current = float(current_feedback_raw)
        baseline = self._baseline.step(encoder_history, planner_position_history,
                                       planner_velocity_history, current, contact_risk=contact_risk)
        unloaded = baseline["I0_hat"]
        residual = current - unloaded
        params = self._force_map
        return dict(F_hat_gf=params["K_F_gf_per_raw"] * residual + params["b_F_gf"],
                    F_hat_N=params["K_F_N_per_raw"] * residual + params["b_F_N"],
                    I0_hat_raw=unloaded, residual_raw=residual, anchor_bias=baseline["anchor_bias"],
                    strict_position=baseline["strict_position"], strict_speed=baseline["strict_speed"],
                    strict_domain=baseline["strict_domain"], strict_reference=baseline["strict_reference"],
                    history_known=baseline["history_known"])


def must_reject(action, expected):
    try:
        action()
    except ValueError as exc:
        if expected in str(exc):
            return
        raise
    raise AssertionError(f"Expected rejection: {expected}")


def self_test():
    estimator = ZRA_ForceEstimator_V1()
    for path, expected in ((MODEL_PATH, MODEL_SHA), (SEAL_PATH, SEAL_SHA),
                           (V2_MODEL, V2_MODEL_SHA), (V2_CODE, V2_CODE_SHA)):
        original = checked(path, expected)
        must_reject(lambda: checked_bytes(original + b" ", expected, path), "SHA-256 mismatch")
    print("Frozen force model, V2 seal, model and code verified; 4/4 tampered copies rejected.")

    x = [12500 + .3 * n for n in range(HISTORY)]
    v = [.3] * HISTORY
    estimator.reset(-1, .5)
    twin = ZRA_ForceEstimator_V1()
    twin.reset(-1, .5)
    force_map = json.loads(checked(MODEL_PATH, MODEL_SHA))["force_map"]
    for _ in range(4):
        estimator.step(x, x, v, 80)
        twin.step(x, x, v, 80)
    low = estimator.step(x, x, v, 80)
    high = twin.step(x, x, v, 250)
    assert low["I0_hat_raw"] == high["I0_hat_raw"]
    assert math.isclose(high["F_hat_gf"] - low["F_hat_gf"], 170 * force_map["K_F_gf_per_raw"])
    assert math.isclose(high["F_hat_N"] - low["F_hat_N"], 170 * force_map["K_F_N_per_raw"])
    low_next = estimator.step(x, x, v, 80, contact_risk=True)
    high_next = twin.step(x, x, v, 80, contact_risk=True)
    assert low_next["anchor_bias"] != high_next["anchor_bias"] and low["strict_domain"]
    assert estimator.step(x, x, v, 900)["anchor_bias"] == low_next["anchor_bias"]
    estimator.reset(1, .55)
    assert estimator.step(x, x, v, 900, contact_risk=True)["anchor_bias"] == low_next["anchor_bias"]
    fresh = ZRA_ForceEstimator_V1()
    fresh.reset(0, .5)
    assert fresh.step(x, x, v, 900, contact_risk=True)["anchor_bias"] == 0
    assert not fresh.step([9000] * HISTORY, [9000] * HISTORY, [0.] * HISTORY, 0)["strict_domain"]
    must_reject(lambda: fresh.step(x[:-1], x, v, 0), "661 causal")
    print("Causal current update, force units, native history, strict domain and same-launch anchor latch passed.")
    print("P4-2 offline self-test passed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true", required=True)
    parser.parse_args()
    self_test()


if __name__ == "__main__":
    main()
