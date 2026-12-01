"""Generate the document-only APP-02 draft schedule with fixed, balanced repeats."""
import json
from pathlib import Path
from random import Random

HERE = Path(__file__).resolve().parent
CORE = {
    f"V{n}": (start, target, speed, hold, "core")
    for n, (start, target, speed, hold) in enumerate(
        ((10000, 14000, 6000, 2000), (10000, 14000, 9000, 2000),
         (12500, 16500, 6000, 2000), (12500, 16500, 9000, 2000),
         (14500, 18500, 6000, 4000), (14500, 18500, 9000, 4000)), 1)
}
WEAK = {"W1": (16000, 20000, 5000, 6000, "weak"),
        "W2": (16000, 20000, 7500, 6000, "weak")}


def main():
    conditions = {**CORE, **WEAK}
    slots = []
    for session in (1, 2):
        rng = Random(20261201 + session)
        for repeat in (1, 2):
            weak = f"W{repeat if session == 1 else 3 - repeat}"
            ordering = [*CORE, weak]
            rng.shuffle(ordering)
            for name in ordering:
                start, target, speed, hold, role = conditions[name]
                slots.append(dict(slot_id=f"S{session}-R{repeat}-{name}", session=f"S{session}",
                                  round=repeat, order_in_session=1 + (repeat-1)*7+ordering.index(name),
                                  condition=name, role=role, start_pulse=start, target_pulse=target,
                                  speed_pulse_s=speed, hold_ms=hold))
    assert len(slots) == len({s["slot_id"] for s in slots}) == 28
    assert sum(s["role"] == "core" for s in slots) == 24
    for session in ("S1", "S2"):
        sub = [s for s in slots if s["session"] == session]
        assert len(sub) == 14 and [s["order_in_session"] for s in sub] == list(range(1, 15))
        assert all(sum(s["condition"] == k for s in sub) == (2 if k in CORE else 1) for k in conditions)
    assert all(s["target_pulse"]-s["start_pulse"] == 4000 for s in slots)
    draft = dict(document_type="protocol_draft", protocol_id_candidate="Z-APP-02",
                 status="unsigned_draft", data_purpose="future_independent_validation",
                 units=dict(position="pulse", speed="pulse/s", acceleration="pulse/s²", time="ms"),
                 assumptions=dict(pulse_per_mm=1000, direction=1, profile="single_leg_TRAP",
                                  accel_pulse_s2=400000, decel_pulse_s2=400000,
                                  min_pre_hold_ms=1000, raw_watch_period_us=50, evaluation_grid_ms=5),
                 models=dict(motion="frozen_T1", hold="frozen_SPL", blend_ms=100),
                 separate_weak_rating=True, slots=slots)
    (HERE / "APP-02_28条点表_草案.json").write_text(json.dumps(draft, ensure_ascii=False, indent=2)+"\n",
                                                encoding="utf-8")


if __name__ == "__main__":
    main()

