"""V2 A0 Watch continuity, position, status and plateau checks."""
import numpy as np
import pandas as pd
from a0_replay import digest, require
from b1_run import fields

PERIOD_NS = 50000
HOLD_MS = 6000
MEAS_CAP = 25
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]


def check_trial(raw_dir, trial, limits):
    paths = {ext: raw_dir / (trial["id"] + ext) for ext in (".txt", ".csv", ".sdk.csv", ".batches.csv")}
    hashes = {ext: digest(path) for ext, path in paths.items()}
    m = fields(paths[".txt"])
    require(m["schema"] == "v2_a0_watch_v1" and m["slot_id"] == trial["id"] and
            int(m["stroke_pulse"]) == trial["stroke"] and int(m["direction"]) == trial["sign"] and int(m["start_pulse"]) == trial["start"] and
            int(m["target_pulse"]) == trial["target"] and int(m["hold_ms"]) == trial["hold_ms"] and
            int(m["core_period_ns"]) == PERIOD_NS and m["outcome"] == "complete" and
            m["watch_aligned_contiguous"] == "1", "Incomplete D capture or mismatched configuration")
    raw = pd.read_csv(paths[".csv"])
    require(list(raw.columns) == ["frame", "card_tick_raw", "encoder_position_raw", "current_feedback_raw"]
            and len(raw) > 20000 + 20*trial["hold_ms"] and np.isfinite(raw.to_numpy(float)).all(), "Invalid D Watch shape")
    ticks = raw.card_tick_raw.to_numpy(dtype=np.int64)
    offsets = (ticks - ticks[0]) % (1 << 32)
    require(np.all(np.diff(offsets) == 1) and np.array_equal(raw.frame, np.arange(len(raw))),
            "Incomplete D Watch ticks")
    events = ("setup_hold_begin", "setup_hold_end", "approach_before", "approach_after",
              "approach_settled", "hold_begin", "hold_end")
    e = {name: (int(m[name + "_tick"]) - int(ticks[0])) % (1 << 32) for name in events}
    require(list(e.values()) == sorted(e.values()) and e["hold_end"] <= offsets[-1], "D event order error")
    x = raw.encoder_position_raw.to_numpy()
    start, target = trial["start"], trial["target"]
    require(x.min() >= max(limits["lo"], min(start, target) - 10) and
            x.max() <= min(limits["hi"], max(start, target) + 10), "D Watch position outside path")
    for begin, end, goal, ms in (("setup_hold_begin", "setup_hold_end", start, 1000),
                                 ("hold_begin", "hold_end", target, trial["hold_ms"])):
        z = x[e[begin]:e[end] + 1]
        require(len(z) * PERIOD_NS / 1e6 >= ms and np.abs(z - goal).max() <= 10 and np.ptp(z) <= 10,
                f"D {begin} failed duration or position stability")
    require(np.abs(x[e["approach_settled"]:e["hold_end"] + 1] - target).max() <= 10,
            "D position left HOLD tolerance after arrival")
    segment = x[e["approach_after"]:e["approach_settled"] + 1]
    lag = 100
    require(len(segment) > lag, "D approach not observed")
    v = trial["sign"] * (segment[lag:] - segment[:-lag]) / 5
    require(abs(segment[0] - start) <= 10 and abs(segment[-1] - target) <= 10 and
            np.abs(v).max() <= MEAS_CAP and np.percentile(v, 95) >= .9*trial["speed"], "D approach speed or endpoints failed")
    readback = float(m["approach_speed_readback_pulse_ms"])
    require(abs(readback - trial["speed"]) <= .01, "D-EXT TRAP speed readback mismatch")
    stable = v[np.abs(v - trial["speed"]) <= .10*trial["speed"]]
    require(len(stable) >= 100, "D-EXT measured plateau unavailable")
    host = pd.read_csv(paths[".sdk.csv"])
    codes = [key for key in host if key.startswith("rc_")]
    status = host.status.to_numpy(dtype=np.int64)
    require(len(codes) == 9 and host[codes].eq(0).all(axis=None) and
            {"setup_hold", "approach", "hold"} <= set(host.phase) and
            host.host_begin_us.diff().dropna().gt(0).all() and
            np.all((status & ((1 << 1) | (1 << 5) | (1 << 6))) == 0) and np.all(status & (1 << 9)) and
            np.abs(host.following_error_pulse).max() <= limits["follow"],
            "D invalid host trace or unsafe state recorded")
    require(all(digest(path) == hashes[ext] for ext, path in paths.items()), "D sources changed during replay")
    return dict(measured_speed_mm_s=float(np.median(stable)), arrival_pulse=float(x[e["approach_settled"]]), frames=len(raw), watch_period_us=PERIOD_NS / 1000,
                arrival_to_hold_end_ms=(e["hold_end"] - e["approach_settled"]) * PERIOD_NS / 1e6,
                guaranteed_hold_ms=(e["hold_end"] - e["hold_begin"]) * PERIOD_NS / 1e6,
                inputs={path.relative_to(ROOT).as_posix(): hashes[ext] for ext, path in paths.items()})

