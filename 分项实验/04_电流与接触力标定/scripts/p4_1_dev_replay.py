"""Offline causal replay and cross-block development analysis for Z-P4-1-DEV-01."""

import argparse
import csv
import hashlib
import importlib.util
import io
import json
import math
from pathlib import Path
import re
import sys
import tempfile

import numpy as np


sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = "Z-P4-1-DEV-01"
SHIFT, TICK, GRID, HISTORY = 486, .00005, 100, 661
ANCHOR_RISK = 16000
FEATURES = ("position_pulse", "velocity_pulse_s", "speed_pulse_s", "acceleration_pulse_s2",
            "direction_memory", "smooth_moving", "log1p_causal_hold_s", "peak_speed_pulse_s")
METHODS = ("A_static", "A0", "A1", "A2", "A_MLP", "A_MLP_off", "A3",
           "A_MLP_seed42", "A_MLP_off_seed42", "A_MLP_seed44", "A_MLP_off_seed44")
PHASES = ("Startup", "PreContact", "Loading", "Arrival", "Hold_0_0p2", "Hold_0p2_1p0", "Hold_1p0_2p0", "Hold_0p2_2p0")
WATCH_HEADER = ("frame", "card_tick_sdk", "encoder_position_raw", "current_feedback_raw",
                "planner_position_watch", "planner_velocity_watch", "ai_sdk")
BATCH_HEADER = ("column", "channel_code", "host_read_begin_us", "host_read_end_us", "frames", "rc", "overflow")
EVENT_HEADER = ("event", "card_clock_ms", "card_tick", "host_us", "pvt_node", "time_ms", "pos_abs_pulse", "vel_pulse_ms")
MONITOR_HEADER = ("host_us", "trial_index", "phase", "enc_pos", "plan_pos", "plan_vel", "follow_err",
                  "atl_torque_raw", "adc_v", "status")
TRIAL_HEADER = ("trial_index", "block", "trial_id", "group", "mode", "target_force_n", "stage1_pulse", "target_pulse",
                "speed_mm_s", "acc_mm_s2", "pvt_duration_ms", "hold_ms", "watch_frames", "watch_discontinuities",
                "peak_force_gf_unaligned", "peak_abs_current_raw", "current_warn_hit", "max_abs_follow_err_pulse",
                "return_zero_drift_gf", "outcome", "watch_file", "events_file")
CODES = (1201, 30000, 61201, 6000, 6001, 33000)
MASK = (1 << 32) - 1


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(content):
    return hashlib.sha256(content).hexdigest()


def checked(path, expected):
    content = path.read_bytes()
    require(sha(content) == expected, f"{path.name}: SHA-256 absent or mismatched")
    return content


def load_frozen():
    base = ROOT.parent / "03_摩擦与残差补偿" / "空载基准_V2"
    release = base / "冻结前定型_Z-V2-DEV" / "release"
    seal_path = base / "freeze" / "freeze_seal.json"
    model_path = release / "Z-V2-MODEL-01_frozen_model.json"
    inference = release / "v2_frozen_inference.py"
    mlp_path = base / "方法对比_MLP基线" / "results/frozen_baseline/mlp_frozen_model.npz"
    ai_path = ROOT / "models/p4_0_ai_link_v1.json"
    spring_path = ROOT / "models/p4_0_hard_spring_v1.json"
    position = ROOT.parent / "01_位置相关空载电流辨识/models/position_B_primary_v1.json"
    manifest = {
        seal_path: "0b222aabb847e384e6cb6eb0253cda73889dce1b1e12ec553c3185b6998c8587",
        mlp_path: "737209f4811bf8b0ea6c5458a345d4c266428f039d5a6041308e6541a8fc83a8",
        ai_path: "decf8526bf0dd3504e95960cdb3e0fdbeb37c98476dc9f94d1a96fb2dee62e4d",
        spring_path: "8c2279dc5775329cee5789d5583c1603ad0069e84e00e96beb6c55e5b602baf8",
        position: "e854bcf3816a68e2b3a3952936c7fb1ef970fb2979cdd947c788e3a75e49e195",
    }
    seal = json.loads(checked(seal_path, manifest[seal_path]))
    require(seal["status"] == "frozen", "Unexpected V2 seal status")
    for p in (model_path, inference):
        manifest[p] = seal["files"][p.relative_to(ROOT.parent).as_posix()]
    model = json.loads(checked(model_path, manifest[model_path]))
    require(model["id"] == "Z-V2-MODEL-01" and model["candidate"] == "C0_base_clamped" and model["tau_anchor"] == .25,
            "Unexpected frozen V2 model or anchor")
    source = checked(inference, manifest[inference])
    spec = importlib.util.spec_from_file_location("p4_1_iv", inference)
    iv = importlib.util.module_from_spec(spec)
    exec(compile(source, str(inference), "exec"), iv.__dict__)
    with np.load(io.BytesIO(checked(mlp_path, manifest[mlp_path])), allow_pickle=False) as archive:
        require(int(archive["selected_seed"]) == 43 and tuple(archive["features"]) == FEATURES,
                "Unexpected frozen network or feature order")
        nets = {seed: {key: archive[f"s{seed}_{key}"] for key in
                       ("x_mean", "x_std", "y_mean", "y_std", *(f"p{i}" for i in range(6)))}
                for seed in (42, 43, 44)}
    ai = json.loads(checked(ai_path, manifest[ai_path]))
    require(ai["dynamic_timing"]["recommended_lag_frames_50us"] == SHIFT, "Unexpected frozen AI delay")
    force = ai["force_calibration_pooled_14pt"]
    spring = json.loads(checked(spring_path, manifest[spring_path]))
    require(spring["protocol_id"] == "Z-P4-0-HARD-01", "Unexpected hard spring model")
    position_model = json.loads(checked(position, manifest[position]))
    require(position_model["extrapolation"] is False and position_model["interpolation"] == "piecewise_linear",
            "Unexpected P1 interpolation")
    return iv, model, nets, (force["ai_sdk"]["gf"]["slope"], force["ai_sdk"]["gf"]["intercept"], force["force_N_per_gf"]), \
        (position_model["node_pulse"], position_model["current_raw"]), {str(p): h for p, h in manifest.items()}


def records(data, header):
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True)
    require(tuple(reader.fieldnames or ()) == header, f"Unexpected CSV header, expected {header[0]}")
    for row in reader:
        require(None not in row and None not in row.values(), f"Malformed CSV row {reader.line_num}")
        yield row


def fields(content):
    result = {}
    for line in content.decode("utf-8-sig").splitlines():
        key, equals, val = line.partition("=")
        if equals:
            result[key] = val.strip()
    return result


def matrix():
    result = {
        "G0_v4": ("G0", "TRAP", 0, 16000, 16000, 4, 150, 0, 2000),
        "G0_v10": ("G0", "TRAP", 0, 16000, 16000, 10, 200, 0, 2000),
    }
    for speed, acc in ((4, 150), (10, 200)):
        for token, force, pulse in (("0p2", .2, 16642), ("0p5", .5, 16848), ("1p0", 1, 17179),
                                    ("2p0", 2, 17786), ("3p0", 3, 18266)):
            result[f"G1_{token}N_v{speed}"] = ("G1", "TRAP", force, pulse, pulse, speed, acc, 0, 2500)
    for force, pulse, duration in ((1, 17179, 300), (2, 17786, 400), (3, 18266, 400)):
        result[f"G2_{force}p0N_pvt"] = ("G2", "SEG_PVT", force, 16000, pulse, 10, 200, duration, 2500)
    result["G3_0p2_3p0N_pvt"] = ("G3", "PRELOAD_PVT", 3, 16642, 18266, 4, 150, 400, 2500)
    return result


CONDITIONS = matrix()


def read_trial_rows(content, pilot):
    trials = list(records(content, TRIAL_HEADER))
    require(len(trials) == (4 if pilot else 32), "Incomplete trial matrix")
    condition_order = []
    for index, row in enumerate(trials, 1):
        trial_id = row["trial_id"]
        expected_prefix = f"T{index:02}_"
        require(trial_id.startswith(expected_prefix) and int(row["trial_index"]) == index, "Bad trial ID/order")
        name = trial_id[len(expected_prefix):]
        require(name in CONDITIONS, f"Unknown condition {name}")
        group, mode, *movement = CONDITIONS[name]
        names = ("target_force_n", "stage1_pulse", "target_pulse", "speed_mm_s", "acc_mm_s2", "pvt_duration_ms", "hold_ms")
        require((row["group"], row["mode"]) == (group, mode)
                and [float(row[key]) for key in names] == movement, f"{trial_id}: motion differs from frozen condition")
        require(int(row["block"]) == (0 if pilot else 1 + (index - 1) // 16)
                and row["outcome"] == "complete" and int(row["watch_discontinuities"]) == 0,
                f"{trial_id}: development block or capture outcome invalid")
        condition_order.append(name)
    if pilot:
        require(condition_order == ["G0_v10", "G1_1p0N_v4", "G1_3p0N_v10", "G2_3p0N_pvt"], "Pilot order invalid")
    else:
        for i in (0, 16):
            require(condition_order[i] == "G0_v10" and set(condition_order[i:i+16]) == set(CONDITIONS),
                    "Bad DEV block matrix")
    return trials


def wrap_tick(value):
    tick = float(value)
    require(math.isfinite(tick) and tick.is_integer() and -(1 << 31) <= tick <= MASK, "Invalid Watch tick")
    return int(tick) & MASK


def hold_duration_ok(begin, end, ms):
    return end - begin >= ms * 20 - 100


def read_capture(watch, batches, events, row, meta):
    source = list(records(watch, WATCH_HEADER))
    count = len(source)
    key = row["trial_id"]
    require(2 <= count < 300000 and count == int(row["watch_frames"]), f"{key}: Watch length mismatch")
    require(all(int(line["frame"]) == i for i, line in enumerate(source)), f"{key}: Watch frame index mismatch")
    ticks = np.fromiter((wrap_tick(line["card_tick_sdk"]) for line in source), dtype=np.int64, count=count)
    require(np.all(((ticks[1:] - ticks[:-1]) & MASK) == 1), f"{key}: tick discontinuity")
    values = np.asarray([[float(line[k]) for k in WATCH_HEADER[2:]] for line in source], dtype=float)
    x, current, plan, velocity, ai = values.T
    require(np.isfinite(values).all() and np.all((current >= -32768) & (current <= 32767) & (current == np.rint(current))),
            f"{key}: invalid Watch fields")
    require(np.all((x >= 0) & (x <= 18450) & (plan >= 0) & (plan <= 18450)),
            f"{key}: native Watch position exceeds hard envelope")
    for label in ("stopped", "after_read"):
        require(int(meta[f"{key}.{label}.run"]) == 0 and int(meta[f"{key}.{label}.time"]) == count
                and int(meta[f"{key}.{label}.var_count"]) == 6, f"{key}: invalid {label} Watch state")
    require(meta[f"{key}.stopped.head"] == meta[f"{key}.after_read.head"], f"{key}: Watch head changed")
    read_rows = list(records(batches, BATCH_HEADER))
    require(len(read_rows) == 6, f"{key}: missing Watch batch")
    previous = 0
    for i, (line, code) in enumerate(zip(read_rows, CODES), 1):
        require((int(line["column"]), int(line["channel_code"]), int(line["frames"]), int(line["rc"])) == (i, code, count, 0)
                and previous <= int(line["host_read_begin_us"]) <= int(line["host_read_end_us"])
                and line["overflow"] == "unavailable", f"{key}: invalid Watch column {i}")
        previous = int(line["host_read_end_us"])
    duration = int(row["pvt_duration_ms"])
    names = ["watch_before", "pre_hold_begin", "pre_hold_end", "stage1_before", "stage1_after", "stage1_settled"]
    if duration:
        names += ["mid_pause_begin", "mid_pause_end", "stage2_before", "stage2_after", "stage2_settled"]
    names += ["hold_begin", "hold_end"]
    if duration:
        names.append("trap_restored")
    names += ["return_before", "return_after", "return_settled", "post_hold_begin", "post_hold_end", "watch_after"]
    lines = list(records(events, EVENT_HEADER))
    eventlines = [line for line in lines if line["event"] != "pvt_node"]
    nodes = [line for line in lines if line["event"] == "pvt_node"]
    require([line["event"] for line in eventlines] == names, f"{key}: phase events missing or out of order")
    before, *inside, after = [int(line["card_tick"]) for line in eventlines]
    require(all(0 <= tick <= MASK for tick in (before, *inside, after)), f"{key}: invalid event tick")
    bracket = (after - before) & MASK
    first = int(ticks[0])
    require(bracket < 1 << 31 and np.all(((ticks - before) & MASK) <= bracket), f"{key}: Watch outside bracket")
    indices = [(tick - first) & MASK for tick in inside]
    require(indices == sorted(indices) and indices[-1] < count and
            all(int(a["host_us"]) <= int(b["host_us"]) for a, b in zip(eventlines, eventlines[1:])),
            f"{key}: event outside Watch or unordered")
    event = dict(zip(names[1:-1], indices))
    holds = {"pre_hold": 500, "hold": int(row["hold_ms"]), "post_hold": 500}
    if duration:
        holds["mid_pause"] = 500
    for hold, ms in holds.items():
        require(hold_duration_ok(event[hold + "_begin"], event[hold + "_end"], ms), f"{key}: {hold} shortened")
    require(len(nodes) == (21 if duration else 0), f"{key}: PVT node count incorrect")
    if nodes:
        require([int(n["pvt_node"]) for n in nodes] == list(range(21)), f"{key}: PVT node indices")
        t, px, pv = np.asarray([[float(n[k]) for k in EVENT_HEADER[-3:]] for n in nodes]).T
        start = px[0]
        end = int(row["target_pulse"])
        u = np.linspace(0, 1, 21)
        require(abs(start - int(row["stage1_pulse"])) <= 1 and abs(plan[event["stage2_before"]] - start) <= 1e-5
                and np.allclose(t, duration * u, atol=1e-7, rtol=0)
                and np.allclose(px, start + (end - start) * (10*u**3 - 15*u**4 + 6*u**5), atol=1e-7, rtol=0)
                and np.allclose(pv, (end-start) / duration * (30*u**2 - 60*u**3 + 30*u**4), atol=1e-7, rtol=0),
                f"{key}: absolute PVT records or planner origin disagree")
    require(np.max(np.abs(current)) == float(row["peak_abs_current_raw"]), f"{key}: peak current summary mismatch")
    return values, event


def verify_monitor(data, rows, limit):
    previous, last_trial = -1, -1
    force = overcurrent = 0
    phases = {}
    for record in records(data, MONITOR_HEADER):
        host = int(record["host_us"])
        index = int(record["trial_index"])
        require(0 <= index <= len(rows) and index >= last_trial and host >= previous, "Monitor chronology mismatch")
        if index != last_trial:
            force = overcurrent = 0
        previous, last_trial = host, index
        enc, plan, speed, err, volts = (float(record[k]) for k in ("enc_pos", "plan_pos", "plan_vel", "follow_err", "adc_v"))
        current, status = (int(record[k]) for k in ("atl_torque_raw", "status"))
        require(all(map(math.isfinite, (enc, plan, speed, err, volts))) and 0 <= enc <= 18450 and 0 <= plan <= 18450
                and abs(err) < limit and abs(enc - plan) < limit and abs(volts) < 9.90
                and status & 512 and not status & ((1 << 1) | (1 << 5) | (1 << 6)),
                "Monitor contains hard protection or invalid state")
        force = force + 1 if volts >= 3.70 else 0
        overcurrent = overcurrent + 1 if abs(current) >= 1500 else 0
        require(force < 2 and overcurrent < 2, "Monitor contains a two-sample hard threshold")
        phases.setdefault(index, set()).add(record["phase"])
    for i, row in enumerate(rows, 1):
        needed = {"stage1", "hold", "return", "pre_hold", "post_hold"}
        if int(row["pvt_duration_ms"]):
            needed |= {"stage2", "mid_pause"}
        require(needed <= phases.get(i, set()) and 0 <= float(row["max_abs_follow_err_pulse"]) < limit,
                f"{row['trial_id']}: monitor phases/follow limit cannot be verified")
        require(row["current_warn_hit"] in ("0", "1")
                and (float(row["peak_abs_current_raw"]) < 1333 or row["current_warn_hit"] == "1"),
                f"{row['trial_id']}: current warning flag mismatch")


class Replay:
    def __init__(self, frozen):
        self.iv, self.model, self.nets, self.force, self.p1, _ = frozen
        self.on = self.iv.ZRA_BaseModel_V2(self.model, anchor_enabled=True)
        self.off = self.iv.ZRA_BaseModel_V2(self.model, anchor_enabled=False)
        self.anchors = {seed: self.iv.Anchor(.25) for seed in self.nets}

    def new_segment(self, direction, age):
        self.on.reset(direction, age)
        self.off.reset(direction, age)
        for anchor in self.anchors.values():
            anchor.reset_trial()

    def mlp_residual(self, seed, z):
        net = self.nets[seed]
        h = np.tanh((z-net["x_mean"])/net["x_std"] @ net["p0"] + net["p1"])
        h = np.tanh(h @ net["p2"] + net["p3"])
        return (h @ net["p4"] + net["p5"])[:, 0] * net["y_std"] + net["y_mean"]

    def run(self, values, e, row, direction):
        x, current, px, pv, ai = values.T
        # Each inference segment starts on its command marker's own 5 ms phase.
        # Stationary prehistory remains available to native derivatives.
        stage1, stage2, end = e["stage1_after"], e.get("stage2_after"), e["hold_end"]
        require(stage1 - HISTORY + 1 >= e["pre_hold_begin"] and stage1 <= end < len(x),
                "Insufficient causal native prehistory or hold range")
        first_end = e["stage1_settled"] if stage2 is not None else end
        require(stage1 <= first_end <= end, "Invalid stage 1 frame range")
        stage1_grid = np.arange(stage1, first_end + 1, GRID)
        age1 = (e["pre_hold_end"] - e["pre_hold_begin"]) * TICK
        grid = stage1_grid
        starts = [(0, len(stage1_grid), direction, age1, False)]
        if stage2 is not None:
            require(first_end <= stage2 - HISTORY + 1 and stage2 <= end,
                    "Insufficient stationary native history for stage 2")
            stage2_grid = np.arange(stage2, end + 1, GRID)
            grid = np.concatenate((stage1_grid, stage2_grid))
            age2 = (stage2 - first_end) * TICK
            starts.append((len(stage1_grid), len(grid), 1, age2, True))
        encoder = x[grid]
        current_grid = current[grid]
        out = {method: np.empty(len(grid)) for method in METHODS}
        strict, history = np.zeros(len(grid), bool), np.zeros(len(grid), bool)
        bias = np.zeros(len(grid))
        risk = np.zeros(len(grid), bool)
        empty_cruise = np.zeros(len(grid), bool)
        out["A_static"] = np.interp(encoder, *self.p1)
        for left, right, previous, age, lock_contact in starts:
            self.new_segment(previous, age)
            pos = encoder[left:right]
            ii = np.arange(len(pos))
            v = (pos-pos[np.maximum(0, ii-5)]) / .025
            a = (pos-2*pos[np.maximum(0, ii-3)]+pos[np.maximum(0, ii-6)]) / .015**2
            z, pure = [], []
            memory, stopped, peak = previous, 0, 0.
            for p, vv, aa in zip(np.clip(pos, self.iv.LO, self.iv.HI), np.clip(v, -self.iv.VMAX, self.iv.VMAX), a):
                speed = abs(vv)
                if speed > 500:
                    memory, stopped = (1 if vv > 0 else -1), 0
                else:
                    stopped += 1
                peak = max(peak, speed)
                z.append((p, vv, speed, aa, memory or 1, self.iv.blend(speed), np.log1p(stopped*.005), peak))
                pure.append(self.iv.mechanism(self.model["mechanism"], p, vv, aa, memory or 1))
            unanchored = {seed: pure + self.mlp_residual(seed, np.asarray(z)) for seed in self.nets}
            b_pre, prior, reached_risk = [], 0., lock_contact
            for i in range(left, right):
                f = int(grid[i])
                stop = f + 1
                histories = tuple(a[stop-HISTORY:stop] for a in (x, px, pv))
                reached_risk |= encoder[i] >= ANCHOR_RISK
                risk[i] = reached_risk
                current_point = current_grid[i]
                v2 = self.on.step(*histories, current_point, contact_risk=reached_risk)
                no_anchor = self.off.step(*histories, current_point, contact_risk=reached_risk)
                _, fused, _, _, cruise, braking = self.iv.estimate(*histories, self.model["lag_frames"])
                allowed = cruise and v2["strict_reference"] and v2["strict_speed"] and v2["history_known"]
                strict[i], history[i], bias[i] = v2["strict_domain"], v2["history_known"], v2["anchor_bias"]
                out["A0"][i], out["A1"][i], out["A2"][i] = v2["mechanism_raw"], no_anchor["I0_hat"], v2["I0_hat"]
                empty_cruise[i] = allowed and not reached_risk and not braking and f >= e["stage1_after"] + 1000
                # Use only preceding cruiser samples. At the split, keep the most
                # recent segment-1 correction for the stage-2 diagnostic.
                if left and i == left:
                    prior = float(out["A3"][i-1] - out["A2"][i-1])
                out["A3"][i] = out["A2"][i] + prior
                if empty_cruise[i]:
                    b_pre.append(current_point - out["A2"][i])
                    prior = float(np.median(b_pre))
                for seed, anchor in self.anchors.items():
                    base = unanchored[seed][i-left]
                    mlp_bias = anchor.step(np.clip(fused, -self.iv.VMAX, self.iv.VMAX), base, current_point, allowed,
                                           braking or reached_risk)
                    suffix = "" if seed == 43 else f"_seed{seed}"
                    out["A_MLP"+suffix][i], out["A_MLP_off"+suffix][i] = base + mlp_bias, base
        scale, offset, _ = self.force
        raw = ai[grid] * scale + offset
        aligned = np.full(len(grid), np.nan)
        effective = grid + SHIFT < len(ai)
        aligned[effective] = ai[grid[effective]+SHIFT] * scale + offset
        return grid, encoder, current_grid, out, raw, aligned, strict, history, risk, bias, empty_cruise


def phase_masks(grid, encoder, aligned, e, loaded):
    stage1 = e["stage1_after"]
    stage2 = e.get("stage2_after")
    arrival = e.get("stage2_settled", e["stage1_settled"])
    startup = (grid >= stage1) & (grid < stage1 + 1000)
    mid = np.zeros(len(grid), bool)
    if stage2 is not None:
        startup |= (grid >= stage2) & (grid < stage2 + 1000)
        mid = (grid >= e["mid_pause_begin"]) & (grid < stage2)
    found = np.flatnonzero((grid >= stage1) & (grid < arrival) & (aligned >= 5)) if loaded else []
    loading = ((grid >= grid[found[0]]) & (grid < arrival) & ~mid & ~startup) if len(found) else np.zeros(len(grid), bool)
    hold = e["hold_begin"]
    settle_to_core = (grid >= arrival) & (grid < hold + 4000)
    return {
        "Startup": startup,
        "PreContact": (grid >= stage1 + 1000) & (grid < e["stage1_settled"]) & (encoder < ANCHOR_RISK),
        "Loading": loading, "Arrival": settle_to_core,
        "Hold_0_0p2": (grid >= hold) & (grid < hold + 4000),
        "Hold_0p2_1p0": (grid >= hold + 4000) & (grid < hold + 20000),
        "Hold_1p0_2p0": (grid >= hold + 20000) & (grid < hold + 40000),
        "Hold_0p2_2p0": (grid >= hold + 4000) & (grid < hold + 40000),
    }


def score_trial(replay, values, event, row, previous):
    grid, encoder, current, out, raw, aligned, strict, history, risk, bias, cruise = replay.run(values, event, row, previous)
    masks = phase_masks(grid, encoder, aligned, event, float(row["target_force_n"]) > 0)
    for name, target in (("pre_hold", 10500), ("hold", int(row["target_pulse"])), ("post_hold", 10500)):
        end = event[name+"_end"]
        encoder_tolerance = 25 if target > ANCHOR_RISK else 10
        require(abs(float(np.median(values[end-4000:end, 0])) - target) <= encoder_tolerance,
                f"{row['trial_id']}: unconfirmed hold or parking position")
    coverage = {phase: {"expected": int(np.count_nonzero(mask)), "strict": int(np.count_nonzero(mask & strict)),
                        "history_known": int(np.count_nonzero(mask & history)),
                        "aligned_valid": int(np.count_nonzero(mask & np.isfinite(aligned)))}
                for phase, mask in masks.items()}
    return {"row": row, "grid": grid, "masks": masks, "strict": strict, "history": history, "raw": raw, "aligned": aligned,
            "residual": {name: current - prediction for name, prediction in out.items()},
            "coverage": coverage, "risk": risk, "bias": bias, "cruise": cruise,
            "precontact_force_ge_5gf_samples": int(np.count_nonzero(masks["PreContact"] & (aligned >= 5)))}


def metric(errors, n_per_gf):
    if not len(errors):
        return None
    values = {"RMSE": float(np.sqrt(np.mean(errors**2))), "P95": float(np.percentile(abs(errors), 95)),
              "Max": float(np.max(abs(errors))), "Bias": float(np.mean(errors))}
    return {"n": len(errors), "gf": values, "N": {k: v*n_per_gf for k, v in values.items()}}


def combined(trials, key, method):
    xx, yy = [], []
    for trial in trials:
        p = trial["masks"]
        if key == "joint":
            mask = p["Loading"] | p["Hold_0p2_2p0"]
        else:
            mask = p[key]
        valid = mask & trial["strict"] & np.isfinite(trial["aligned"])
        xx.extend(trial["residual"][method][valid])
        yy.extend(trial["aligned"][valid])
    return np.asarray(xx), np.asarray(yy)


def fit(trials, which, method, degree=1):
    x, y = combined(trials, which, method)
    if len(x) <= degree:
        return None
    mean, sd = np.mean(x), np.std(x)
    if sd <= 1e-10:
        return None
    z = (x - mean) / sd
    coeff, _, rank, _ = np.linalg.lstsq(np.stack([z**i for i in range(degree+1)], axis=1), y, rcond=None)
    if rank != degree + 1:
        return None
    c = coeff[2]/sd**2 if degree == 2 else 0
    k = coeff[1]/sd - 2*c*mean
    b = coeff[0] - coeff[1]*mean/sd + c*mean**2
    return {"K_F_gf_per_raw": float(k), "b_F_gf": float(b), "c2_gf_per_raw2": float(c), "samples": len(x)}


def predict(x, params):
    return params["b_F_gf"] + params["K_F_gf_per_raw"] * x + params["c2_gf_per_raw2"] * x**2


def select(trial, phase):
    # Compare both force labels on the identical scored set. Invalid aligned
    # tail and V2-clamped points stay in the coverage audit.
    return trial["masks"][phase] & trial["strict"] & np.isfinite(trial["aligned"])


def pooling(trials, method, oof, phase, truth, factor):
    errors = []
    for trial in trials:
        pars = oof[int(trial["row"]["block"])]
        if pars is not None:
            mask = select(trial, phase)
            errors.extend(predict(trial["residual"][method][mask], pars) - trial[truth][mask])
    return metric(np.asarray(errors), factor)


def compare_calibration(trials, method, factor):
    by_block = {i: [t for t in trials if int(t["row"]["block"]) == i] for i in (1, 2)}
    windows = ("Loading", "Hold_0p2_2p0", "joint")
    folds = {}
    for test in (1, 2):
        train = 3-test
        setups = {key: fit(by_block[train], key, method) for key in windows}
        tests = {}
        for fit_window, pars in setups.items():
            if pars is None:
                continue
            tests[fit_window] = {}
            for check in windows[:2]:
                x, y = combined(by_block[test], check, method)
                tests[fit_window][check] = metric(predict(x, pars) - y, factor)
        held, joint = setups["Hold_0p2_2p0"], setups["joint"]
        change = None
        if held is not None and joint is not None and held["K_F_gf_per_raw"] != 0:
            change = 100*(joint["K_F_gf_per_raw"] / held["K_F_gf_per_raw"] - 1)
        folds[test] = {"train_block": train, "test_block": test, "linear": setups,
                       "joint_quadratic": fit(by_block[train], "joint", method, 2),
                       "joint_minus_hold_slope_percent": change, "cross_window_aligned": tests}
    linear = {b: fold["linear"]["joint"] for b, fold in folds.items()}
    quadratic = {b: fold["joint_quadratic"] for b, fold in folds.items()}
    combined_linear, combined_quadratic = [], []
    for block in (1, 2):
        x, y = combined(by_block[block], "joint", method)
        if linear[block] is not None and quadratic[block] is not None:
            combined_linear.extend(predict(x, linear[block]) - y)
            combined_quadratic.extend(predict(x, quadratic[block]) - y)
    both = (metric(np.asarray(combined_linear), factor), metric(np.asarray(combined_quadratic), factor))

    phases = {phase: {truth: pooling(trials, method, linear, phase, truth, factor)
                      for truth in ("raw", "aligned")} for phase in PHASES}
    def breakdown(key):
        groups = {}
        for trial in trials:
            groups.setdefault(key(trial["row"]), []).append(trial)
        return {group: {"trials": len(items),
                        "peak_current_raw": max(float(t["row"]["peak_abs_current_raw"]) for t in items),
                        "peak_current_A": max(float(t["row"]["peak_abs_current_raw"]) for t in items)*.0012,
                        "phases": {phase: {truth: pooling(items, method, linear, phase, truth, factor)
                                          for truth in ("raw", "aligned")} for phase in PHASES}}
                for group, items in groups.items()}
    false_positive = []
    for trial in trials:
        mask = select(trial, "PreContact")
        pars = linear[int(trial["row"]["block"])]
        if pars is not None:
            false_positive.extend(np.maximum(0, predict(trial["residual"][method][mask], pars)))
    quantiles = None
    if len(false_positive):
        p95, p99, p999 = map(float, np.percentile(false_positive, (95, 99, 99.9)))
        quantiles_gf = {"P95": p95, "P99": p99, "P99.9": p999, "Max": float(max(false_positive))}
        quantiles = {"n": len(false_positive), "gf": quantiles_gf,
                     "N": {key: val*factor for key, val in quantiles_gf.items()},
                     "candidate_gf": p999, "candidate_N": p999*factor,
                     "basis": "OOF positive precontact estimates. Tune/validate a trigger threshold separately."}
    return {"folds": folds, "joint_fit_candidate": fit(trials, "joint", method), "phases": phases,
            "by_group": breakdown(lambda r: r["group"] + (f"_{float(r['speed_mm_s']):g}mm_s" if r["group"] == "G1" else "")),
            "by_force_N": breakdown(lambda r: f"{float(r['target_force_n']):.1f}"),
            "linear_vs_quadratic_aligned_OOF": {"linear": both[0], "quadratic": both[1],
                                                  "quadratic_lower_RMSE": both[1]["gf"]["RMSE"] < both[0]["gf"]["RMSE"] if all(both) else None},
            "F_min": quantiles}, linear


def evaluate(trials, factor, pilot=False):
    report = {"trial_count": len(trials), "protocol": PROTOCOL, "alignment_frames": SHIFT, "alignment_ms": 24.30,
              "scoring": "5 ms samples; hard/strict domain coverage retained; fit aligned labels in the other block; score both labels on the same frames.",
              "trial_audit": [{"trial": t["row"], "v2_coverage": t["coverage"], "empty_cruise_samples": int(t["cruise"].sum()),
                               "precontact_force_ge_5gf_samples": t["precontact_force_ge_5gf_samples"]} for t in trials]}
    details = []
    if pilot:
        report.update(calibration_status="pilot_only_no_cross_block_fit")
        for trial in trials:
            details.append({"trial_id": trial["row"]["trial_id"], "block": 0,
                            "peak_abs_current_raw": trial["row"]["peak_abs_current_raw"],
                            "watch_frames": trial["row"]["watch_frames"]})
        return report, details
    report.update(calibration_status="development_CV", methods={})
    for method in METHODS:
        item, models = compare_calibration(trials, method, factor)
        report["methods"][method] = item
        for trial in trials:
            row = trial["row"]
            b = int(row["block"])
            pars = models[b]
            for phase in PHASES:
                mask = select(trial, phase)
                for truth in ("raw", "aligned"):
                    err = predict(trial["residual"][method][mask], pars) - trial[truth][mask] if pars else np.empty(0)
                    stats = metric(err, factor)
                    details.append({"trial_id": row["trial_id"], "block": b, "group": row["group"],
                                    "target_force_n": row["target_force_n"], "method": method,
                                    "phase": phase, "truth": truth, "samples": len(err),
                                    "peak_abs_current_raw": row["peak_abs_current_raw"], "watch_frames": row["watch_frames"],
                                    **{f"{k}_{unit}": v for unit in ("gf", "N") for k, v in (stats[unit].items() if stats else [])}})
    report["F_min_recommendation"] = report["methods"]["A2"]["F_min"]
    return report, details


def analyze(root, session, frozen):
    require(re.fullmatch(r"Z-P4-1-(?:DEV|PILOT)_[A-Za-z0-9_-]+", session), "Invalid session ID")
    manifest_path = root / "manifest" / f"{session}.txt"
    manifest_bytes = manifest_path.read_bytes()
    meta = fields(manifest_bytes)
    require(meta.get("protocol") == PROTOCOL and meta.get("session_id") == session
            and meta.get("outcome") == "complete" and meta.get("GTN_Close.rc") == "0"
            and meta.get("core_period_ns") == "50000", "Incomplete session, cleanup or Watch period")
    for name, value in (("park_pulse", 10500), ("contact_risk_pulse", 16000), ("max_position_pulse", 18450),
                        ("current_warn_raw", 1333), ("current_abort_raw", 1500), ("monitor_gap_ms", 50),
                        ("watch_read_capacity", 300000), ("hard_safety_adc_v", 3.70)):
        require(float(meta[name]) == value, f"{name}: manifest differs from protocol")
    pilot = meta.get("run_mode") == "pilot_4"
    require(meta.get("run_mode") in ("pilot_4", "dev_32") and pilot == session.startswith("Z-P4-1-PILOT_"),
            "Session and mode disagree")
    hashes = {manifest_path.relative_to(root).as_posix(): sha(manifest_bytes)}

    def read(relative):
        path = root / relative
        expected = meta.get("sha256." + relative, "")
        content = checked(path, expected)
        hashes[relative] = expected
        return content

    raw = "data/raw/"
    rows = read_trial_rows(read(raw+session+".trials.csv"), pilot)
    limit = float(meta["follow_limit_pulse"])
    require(0 < limit <= 500, "Invalid follow protection")
    verify_monitor(read(raw+session+".monitor.csv"), rows, limit)
    replay = Replay(frozen)
    results = []
    first_direction = int(meta["first_trial_preceding_direction"])
    require(first_direction in (-1, 0, 1), "Unknown direction code")
    for i, row in enumerate(rows):
        stem = session + "/" + row["trial_id"]
        require(row["watch_file"] == stem+".watch.csv" and row["events_file"] == stem+".events.csv",
                "Untrusted trial path")
        values, event = read_capture(read(raw+stem+".watch.csv"), read(raw+stem+".batches.csv"),
                                     read(raw+stem+".events.csv"), row, meta)
        results.append(score_trial(replay, values, event, row, first_direction if i == 0 else -1))
    report, details = evaluate(results, frozen[3][2], pilot)
    report.update(session_id=session, input_sha256=hashes, frozen_input_sha256=frozen[-1],
                  first_trial_preceding_direction=first_direction,
                  first_trial_history_source="observed transfer" if first_direction else "unknown, deterministic fallback",
                  startup_evidence=meta.get("axis_startup_evidence", "not_verified"))
    return report, details


def render(report):
    lines = [f"# {report['session_id']} P4-1 开发回放", "",
             f"协议 {PROTOCOL}，完成 {report['trial_count']} 条。原始与 +486 帧（24.30 ms）对齐使用相同的评分帧。",
             "力模型按对齐标签在另一块拟合。各试次和两阶段按时间顺序推进，锚定只读取当时的电流与历史。",
             "", "## 采集与覆盖", "",
             "| 试次 | 块 | 力档 (N) | 当前峰值 (raw) | Loading 域内/期望 | 核心 Hold 域内/期望 |",
             "|---|---:|---:|---:|---:|---:|"]
    for audit in report["trial_audit"]:
        r, c = audit["trial"], audit["v2_coverage"]
        pairs = [f"{c[name]['strict']} / {c[name]['expected']}" for name in ("Loading", "Hold_0p2_2p0")]
        lines.append(f"| {r['trial_id']} | {r['block']} | {r['target_force_n']} | {r['peak_abs_current_raw']} "
                     f"| {pairs[0]} | {pairs[1]} |")
    if "methods" not in report:
        lines.extend(["", "Pilot 仅用于首件安全核查，跨块力标定待完整开发集。"])
    else:
        lines.extend(["", "## 双口径跨块分相位指标", "",
                      "| 方法 | 相位 | 真值 | 点数 | RMSE (gf / N) | P95 (gf / N) | Max (gf / N) | Bias (gf / N) |",
                      "|---|---|---|---:|---:|---:|---:|---:|"])
        for method, result in report["methods"].items():
            for phase, metrics in result["phases"].items():
                for truth, score in metrics.items():
                    if score:
                        cells = " | ".join(f"{score['gf'][k]:.3f} / {score['N'][k]:.5f}"
                                           for k in ("RMSE", "P95", "Max", "Bias"))
                        lines.append(f"| {method} | {phase} | {truth} | {score['n']} | {cells} |")
        lines.extend(["", "## 力标定审计", "",
                      "| 方法 | 联合候选 K_F (gf/raw) | b_F (gf) | OOF 线性 RMSE (gf) | OOF 二次 RMSE (gf) |",
                      "|---|---:|---:|---:|---:|"])
        for method, result in report["methods"].items():
            fit = result["joint_fit_candidate"]
            oof = result["linear_vs_quadratic_aligned_OOF"]
            if fit and oof["linear"] and oof["quadratic"]:
                lines.append(f"| {method} | {fit['K_F_gf_per_raw']:.6g} | {fit['b_F_gf']:.6g} | "
                             f"{oof['linear']['gf']['RMSE']:.3f} | {oof['quadratic']['gf']['RMSE']:.3f} |")
        lines.extend(["", "加载单窗、核心保持单窗和联合拟合的跨窗误差，以及各力档和工况拆解见 JSON。"])
        rec = report["F_min_recommendation"]
        if rec:
            lines.extend(["", "## 接触阈值候选", "",
                          f"A2 空载趋近 OOF 正估力 P95 / P99 / P99.9 / Max 为 "
                          f"{rec['gf']['P95']:.3f} / {rec['gf']['P99']:.3f} / {rec['gf']['P99.9']:.3f} / "
                          f"{rec['gf']['Max']:.3f} gf。建议以 P99.9 对应的 **{rec['candidate_gf']:.3f} gf** "
                          f"（{rec['candidate_N']:.5f} N）作为门限开发候选。"])
    lines.extend(["", "## 输入 SHA-256", ""])
    hashes = {**report["input_sha256"], **report["frozen_input_sha256"]}
    lines.extend(f"- {name} — {value}" for name, value in sorted(hashes.items()))
    return "\n".join(lines) + "\n"


def write_report(report, details, prefix):
    prefix.parent.mkdir(parents=True, exist_ok=True)
    output = [prefix.with_name(prefix.name+ending) for ending in (".p4_1_dev.json", ".p4_1_dev.md", ".p4_1_trials.csv")]
    output[0].write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)+"\n", encoding="utf-8")
    output[1].write_text(render(report), encoding="utf-8")
    headers = list(dict.fromkeys(key for item in details for key in item))
    with output[2].open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=headers)
        writer.writeheader()
        writer.writerows(details)
    return output


def synthetic_trial(frozen, number, force, block, pvt):
    events = {"pre_hold_begin": 20, "pre_hold_end": 10020, "stage1_before": 10195, "stage1_after": 10200,
              "stage1_settled": 24400}
    target = 18266 if force == 3 else 17179
    stage1 = 16000 if pvt else target
    if pvt:
        events.update(mid_pause_begin=24410, mid_pause_end=34410, stage2_before=34622,
                      stage2_after=34627, stage2_settled=42700)
    hold = events.get("stage2_settled", 24400)+20
    events.update(hold_begin=hold, hold_end=hold+50010, return_before=hold+50020,
                  return_after=hold+50030, return_settled=hold+83000,
                  post_hold_begin=hold+83010, post_hold_end=hold+93020)
    if pvt:
        events["trap_restored"] = hold+50015
    frames = np.arange(events["post_hold_end"]+30)
    second_start = events.get("stage2_after", 34600)
    x = np.interp(frames, [0, 10200, 24400, second_start, 42700, events["return_after"], events["return_settled"]],
                  [10500, 10500, stage1, stage1, target, target, 10500] if pvt else
                  [10500, 10500, target, target, target, target, 10500])
    # Use gradual PVT and TRAP edge ramps. The delayed AI is generated from a
    # causal plant, including a nonzero dynamic load-to-current relationship.
    if pvt:
        mask = (frames >= second_start) & (frames <= second_start + 8000)
        u = (frames[mask]-second_start)/8000
        x[mask] = stage1 + (target-stage1)*(10*u**3-15*u**4+6*u**5)
    planvel = np.diff(x, prepend=x[0])
    force_gf = np.clip((x-16500) / (target-16500), 0, 1) * force / frozen[3][2]
    current = np.rint(np.interp(x, *frozen[4]) + 12 + force_gf / .55)
    ai = np.rint((force_gf[np.maximum(0, frames-SHIFT)] - frozen[3][1]) / frozen[3][0])
    row = {"trial_id": f"T{number:02}_fixture", "block": str(block), "group": "G2" if pvt else "G1",
           "mode": "SEG_PVT" if pvt else "TRAP", "target_force_n": str(force), "stage1_pulse": str(stage1),
           "target_pulse": str(target), "speed_mm_s": "10", "hold_ms": "2500", "pvt_duration_ms": "400" if pvt else "0",
           "watch_frames": str(len(x)), "peak_abs_current_raw": str(int(max(abs(current))))}
    return np.column_stack((x, current, x, planvel, ai)), events, row


def csv_bytes(header, values):
    result = io.StringIO(newline="")
    writer = csv.writer(result)
    writer.writerow(header)
    writer.writerows(values)
    return result.getvalue().encode("utf-8")


def fixture_capture(values, events, row):
    count, first = len(values), MASK - 30
    watch = csv_bytes(WATCH_HEADER, ((i, (first+i) & MASK, *sample) for i, sample in enumerate(values)))
    batches = csv_bytes(BATCH_HEADER, ((i, code, 100*i, 100*i+1, count, 0, "unavailable") for i, code in enumerate(CODES, 1)))
    ordered = [("watch_before", -2), *sorted(events.items(), key=lambda item: item[1]), ("watch_after", count+1)]
    event_rows = [(name, max(0, frame//20), (first+frame) & MASK, max(0, frame*50), "", "", "", "")
                  for name, frame in ordered]
    if int(row["pvt_duration_ms"]):
        start, end = int(row["stage1_pulse"]), int(row["target_pulse"])
        duration = int(row["pvt_duration_ms"])
        for i in range(21):
            u = i/20
            event_rows.append(("pvt_node", "", "", "", i, u*duration,
                               start+(end-start)*(10*u**3-15*u**4+6*u**5),
                               (end-start)/duration*(30*u**2-60*u**3+30*u**4)))
    evt = csv_bytes(EVENT_HEADER, event_rows)
    key = row["trial_id"]
    meta = {f"{key}.{stage}.{field}": str(value) for stage in ("stopped", "after_read")
            for field, value in (("run", 0), ("time", count), ("var_count", 6), ("head", count))}
    actual, mapped = read_capture(watch, batches, evt, row, meta)
    np.testing.assert_array_equal(values, actual)
    require(mapped == events, "Event mapping or wraparound failed")
    bad = watch.split(b"\n", 4)
    firstrow = bad[2].split(b",")
    firstrow[1] = str((int(firstrow[1])+1) & MASK).encode()
    bad[2] = b",".join(firstrow)
    try:
        read_capture(b"\n".join(bad), batches, evt, row, meta)
    except ValueError as error:
        require("tick discontinuity" in str(error), "Incorrect Watch fault rejection")
    else:
        raise ValueError("Tick discontinuity was accepted")


def self_test(frozen):
    target = ROOT / "tmp_selftest"
    target.mkdir()
    try:
        with tempfile.TemporaryDirectory(dir=target) as directory:
            tmp = Path(directory)
            class AuditedReplay(Replay):
                def __init__(self, models):
                    super().__init__(models)
                    self.resets = []

                def new_segment(self, direction, age):
                    old = [self.on.anchor.value, *(anchor.value for anchor in self.anchors.values())]
                    super().new_segment(direction, age)
                    retained = [self.on.anchor.value, *(anchor.value for anchor in self.anchors.values())]
                    require(old == retained, "Segment reset erased current anchor")
                    self.resets.append((direction, age))

            require(hold_duration_ok(0, 9900, 500) and not hold_duration_ok(0, 9899, 500),
                    "The hold-duration tolerance must be exactly 100 ticks")
            replay = AuditedReplay(frozen)
            trials = []
            for i, (block, force, pvt) in enumerate(((1,1,False),(1,3,True),(2,1,False),(2,3,True)), 1):
                values, events, row = synthetic_trial(frozen, i, force, block, pvt)
                if i <= 2:
                    fixture_capture(values, events, row)
                # A stable 11-pulse load deflection is permitted for the
                # loaded platform, including the raw Watch hold audit.
                if i == 1:
                    end = events["hold_end"]
                    values[end-4000:end, 0] -= 11
                if pvt:
                    # Exercise unconditional segment-2 lock below the risk line.
                    values[events["stage2_after"], 0] -= 2
                replay.resets.clear()
                sample = score_trial(replay, values, events, row, -1)
                trials.append(sample)
                start, finish = events["stage1_after"], events["hold_end"]
                expected_age = (events["pre_hold_end"] - events["pre_hold_begin"]) * TICK
                expected_resets = [(-1, expected_age)]
                if pvt:
                    stop1, start2 = events["stage1_settled"], events["stage2_after"]
                    first_grid = np.arange(start, stop1 + 1, GRID)
                    expected = np.r_[first_grid, np.arange(start2, finish + 1, GRID)]
                    expected_resets.append((1, (start2 - stop1) * TICK))
                    require(sample["risk"][len(first_grid):].all(), "Stage 2 contact risk not locked from its first grid")
                    require(sample["grid"][len(first_grid)] == start2, "Stage 2 grid did not restart at its own epoch")
                    require(sample["bias"][len(first_grid)] == sample["bias"][len(first_grid)-1],
                            "Stage 2 did not retain the stage 1 V2 anchor")
                else:
                    expected = np.arange(start, finish + 1, GRID)
                np.testing.assert_array_equal(sample["grid"], expected)
                require(replay.resets == expected_resets, "Incorrect reset age or extra reset")
                assert np.all(np.isfinite(sample["residual"]["A_MLP"]))
                assert not np.array_equal(sample["residual"]["A_MLP"], sample["residual"]["A_MLP_off"])
                where_risk = np.flatnonzero(sample["risk"])
                require(len(where_risk) and np.ptp(sample["bias"][where_risk]) < 1e-10 and
                        all(anchor.frozen for anchor in replay.anchors.values()), "Contact-risk anchor lock failed")
                low, high = sample["raw"], sample["aligned"]
                require(np.isfinite(high).all() and np.any(np.abs(low-high) > .5),
                        "Scored hold should have aligned data supplied by the later Watch frames")
                scale, intercept, _ = frozen[3]
                np.testing.assert_array_equal(high, values[sample["grid"] + SHIFT, -1] * scale + intercept)
                if i == 1:
                    shortened = values[:finish+1]
                    native_grid, *_, aligned, strict, history, risk, bias, cruise = Replay(frozen).run(shortened, events, row, -1)
                    np.testing.assert_array_equal(np.isnan(aligned), native_grid + SHIFT >= len(shortened))
            report, details = evaluate(trials, frozen[3][2])
            report.update(session_id="Z-P4-1-DEV_fixture", input_sha256={}, frozen_input_sha256=frozen[-1])
            for m in METHODS:
                require(report["methods"][m]["folds"][1]["train_block"] == 2 and
                        report["methods"][m]["folds"][2]["train_block"] == 1 and
                        report["methods"][m]["phases"]["Loading"]["aligned"] is not None,
                        "Missing out-of-fold loaded result")
            baseline = tmp / "hash_input"
            baseline.write_bytes(b"watch")
            require(checked(baseline, sha(b"watch")) == b"watch", "Valid SHA-256 rejected")
            baseline.write_bytes(b"tampered")
            try:
                checked(baseline, sha(b"watch"))
            except ValueError:
                pass
            else:
                raise ValueError("Tampered file passed SHA-256 check")
            outputs = write_report(report, details, tmp / "fixture")
            require(all(p.stat().st_size > 0 for p in outputs), "Report generation failed")
            print(f"Validated frozen V2 plus MLP seeds 42/43/44, {len(METHODS)} variants, two held-out blocks "
                  f"and {len(details)} trial-phase rows.")
    finally:
        target.rmdir()
    print("P4-1 offline self-test passed: native tick wrap/gap, 5 ms hold tolerance, motion-epoch grids, "
          "paused-history reset/anchor lock, +486-frame alignment, SHA-256, CV and reports.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    sub = parser.add_subparsers(dest="command")
    command = sub.add_parser("analyze")
    command.add_argument("session", help="session ID, manifest path or data/raw session directory")
    command.add_argument("--output-prefix", type=Path)
    args = parser.parse_args()
    if args.self_test == bool(args.command):
        parser.error("choose analyze or --self-test")
    try:
        frozen = load_frozen()
        if args.self_test:
            self_test(frozen)
        else:
            path = Path(args.session)
            if path.suffix == ".txt" and path.is_file() and path.parent.name == "manifest":
                root, session = path.resolve().parents[1], path.stem
            elif path.is_dir() and path.resolve().parent.name == "raw":
                root, session = path.resolve().parents[2], path.name
            else:
                root, session = ROOT, args.session
            report, details = analyze(root, session, frozen)
            for result in write_report(report, details, args.output_prefix or root / "results" / session):
                print(result)
    except (OSError, ValueError, KeyError, TypeError, AssertionError, csv.Error) as error:
        print(f"P4-1 replay: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
