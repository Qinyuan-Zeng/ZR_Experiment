"""Offline regression on acquired historical raw files. No card access."""
from a0 import PLAN, HERE, ROOT, metrics, fields, definition

assert len(PLAN) == len({r["id"] for r in PLAN}) == 12
assert all(12000 <= min(r["start"],r["target"]) <= max(r["start"],r["target"]) <= 20000
           for r in PLAN)
assert all(r["speed"]**2 / 400 < r["stroke"]/1000 for r in PLAN)
assert definition()["files"]
count = 0
for meta in sorted((ROOT/"APP-02/data/raw/Z-APP-02").glob("*/*.txt")):
    m = fields(meta)
    if m.get("outcome") != "complete" or m.get("target_pulse") != "18500":
        continue
    result = metrics(meta.parent, dict(id=meta.stem, sign=int(m["direction"]),
                       speed=float(m["approach_speed_readback_pulse_ms"]),
                       start=int(m["start_pulse"]),target=int(m["target_pulse"])))
    assert result["passed"] and result["first_speed_band_distance_mm"] < 2
    print(meta.stem, result)
    count += 1
assert count > 0
print(f"12 planned slots; {count} historical waveform regression checks passed.")
