"""Offline replay of the Z-P4-0-HARD-01 hard spring sweep."""

import argparse
from bisect import bisect_left, bisect_right
from collections import defaultdict
import csv
import hashlib
import io
import json
import math
from pathlib import Path
import re
import statistics
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = "Z-P4-0-HARD-01"
AI_FILE = Path("models/p4_0_ai_link_v1.json")
POSITION_FILE = Path("../01_位置相关空载电流辨识/models/position_B_primary_v1.json")
AI_SHA256 = "decf8526bf0dd3504e95960cdb3e0fdbeb37c98476dc9f94d1a96fb2dee62e4d"
PERIOD_NS, MASK, CAPACITY = 50_000, (1 << 32) - 1, 600_000
AMP_PER_RAW = 0.0012
MODES = {"pilot_1N": (18500, 1.05, 1000, 1500, 1000), "full_3p2N": (20000, 3.35, 1000, 2000, 1500)}
TARGETS_N = (0.2, 0.5, 1.0, 1.5, 2.0, 2.5, 3.0)
CHANNEL_CODES = (1201, 30000, 61201, 6000, 6001, 33000)
WATCH_FIELDS = ("frame", "card_tick_sdk", "encoder_position_raw", "current_feedback_raw",
                "planner_position_watch", "planner_velocity_watch", "ai_sdk")
BATCH_FIELDS = ("column", "channel_code", "host_read_begin_us", "host_read_end_us", "frames", "rc", "overflow")
EVENT_FIELDS = ("event", "card_clock_ms", "card_tick", "host_us")
EVENT_ORDER = ("pre_hold_begin", "pre_hold_end", "press_before", "press_after", "force_trigger",
               "press_stopped", "peak_hold_begin", "peak_hold_end", "return_before", "return_after",
               "return_settled", "post_hold_begin", "post_hold_end")
HOLDS = ("pre_hold", "peak_hold", "post_hold")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def number(value, label):
    try:
        result = float(value)
    except (ValueError, TypeError) as error:
        raise ValueError(f"{label}: invalid number {value!r}") from error
    require(math.isfinite(result), f"{label}: nonfinite number")
    return result


def integer(value, label):
    result = number(value, label)
    require(result.is_integer(), f"{label}: expected integer")
    return int(result)


def sha256(content):
    return hashlib.sha256(content).hexdigest()


def rows(content, fields, label):
    reader = csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
    require(tuple(next(reader, ())) == fields, f"{label}: invalid CSV header")
    for row in reader:
        require(len(row) == len(fields), f"{label}: wrong CSV width at line {reader.line_num}")
        yield row


def load_models(root):
    files = {path.as_posix(): (root / path).read_bytes() for path in (AI_FILE, POSITION_FILE)}
    hashes = {path: sha256(content) for path, content in files.items()}
    require(hashes[AI_FILE.as_posix()] == AI_SHA256, "Frozen AI model SHA-256 does not match Z-P4-0-HARD-01")
    ai, position = (json.loads(files[path.as_posix()]) for path in (AI_FILE, POSITION_FILE))
    platform = ai["platform"]
    require(platform["watch_core_period_ns"] == PERIOD_NS and platform["pulse_per_mm"] == 1000
            and tuple(platform["watch_6ch_codes"]) == CHANNEL_CODES
            and ai["ai_channel_semantics"]["watch_ai_equals_adc_count_1_to_1"] is True, "Unexpected AI model platform")
    force = ai["force_calibration_pooled_14pt"]
    calibration = {"gf_per_sdk": number(force["ai_sdk"]["gf"]["slope"], "SDK slope"),
                   "gf_intercept": number(force["ai_sdk"]["gf"]["intercept"], "SDK intercept"),
                   "N_per_gf": number(force["force_N_per_gf"], "gf to N"),
                   "delay_ms": number(ai["dynamic_timing"]["recommended_common_delay_ms"], "AI delay"),
                   "shift_frames": integer(ai["dynamic_timing"]["recommended_lag_frames_50us"], "AI shift frames"),
                   "observed_meter_range_g": force["observed_meter_range_g"],
                   "ai_model_id": ai["model_id"]}
    require(calibration["gf_per_sdk"] > 0 and calibration["N_per_gf"] > 0
            and calibration["shift_frames"] == 486 and calibration["delay_ms"] == 24.3125, "Unexpected AI force calibration")
    require(position["role"] == "B_primary" and position["interpolation"] == "piecewise_linear"
            and position["extrapolation"] is False and position["conditions"]["current_unit"] == "raw"
            and integer(position["conditions"]["pulse_per_mm"], "B pulse scale") == 1000, "Unexpected B model definition")
    xs = [number(v, "B position") for v in position["node_pulse"]]
    ys = [number(v, "B current") for v in position["current_raw"]]
    require(len(xs) == len(ys) and len(xs) >= 2 and all(a < b for a, b in zip(xs, xs[1:]))
            and position["range_pulse"] == [xs[0], xs[-1]], "Invalid B model nodes")
    return calibration, (xs, ys), hashes


class Session:
    def __init__(self, root, name):
        require(re.fullmatch(r"[A-Za-z0-9_-]+", name), f"Invalid session ID: {name!r}")
        self.root, self.name = root, name
        self.raw = root / "data" / "raw"
        self.hashes, self.meta = {}, {}
        manifest = root / "manifest" / f"{name}.txt"
        for line in self.read(manifest).decode("utf-8-sig").splitlines():
            key, delimiter, value = line.partition("=")
            if delimiter:
                self.meta[key] = value.strip()
        require(self.meta.get("session_id") == name and self.meta.get("protocol") == PROTOCOL
                and self.meta.get("entry") == "probe" and self.meta.get("mode") in MODES,
                f"{name}: manifest session, protocol or mode mismatch")
        require(self.meta.get("outcome") == "complete" and self.meta.get("GTN_Close.rc") == "0",
                f"{name}: capture or controller cleanup incomplete")
        self.mode = self.meta["mode"]
        self.stop_reason = self.meta.get("stop_reason")
        require(self.stop_reason in ("force_threshold", "reached_max_command_pulse")
                and self.meta_int("force_triggered") == int(self.stop_reason == "force_threshold"),
                "Unknown or inconsistent press stop reason")
        command, threshold, *self.hold_ms = MODES[self.mode]
        for key, expected in (("core_period_ns", PERIOD_NS), ("unloaded_pulse", 15500),
                              ("max_command_pulse", command), ("watch_read_capacity", CAPACITY),
                              ("watch_interval", 0), ("watch_discontinuities", 0)):
            require(self.meta_int(key) == expected, f"{name}: {key} differs from protocol")
        require(number(self.meta.get("stop_trigger_v"), "trigger voltage") == threshold, "Mode trigger voltage differs")
        self.stopped_pulse = self.meta_int("stopped_pulse")
        require(15480 <= self.stopped_pulse <= command + 20, "Recorded stop outside motion envelope")
        if self.stop_reason == "force_threshold":
            trigger_v = number(self.meta.get("trigger_adc_v"), "trigger ADC")
            require(threshold <= trigger_v < 3.90, "Invalid ADC value for a normal force stop")
        else:
            require(abs(self.stopped_pulse - command) <= 10, "Position fallback did not settle near its target")
        self.read(self.raw / f"{name}.monitor.csv", checked=True)

    def read(self, path, *, checked=False):
        content = path.read_bytes()
        digest = sha256(content)
        if checked:
            expected = self.meta.get(f"sha256.{path.name}", "")
            require(re.fullmatch(r"[0-9a-fA-F]{64}", expected) and digest == expected.lower(),
                    f"{path.name}: SHA-256 missing or mismatched")
        self.hashes[path.relative_to(self.root).as_posix()] = digest
        return content

    def meta_int(self, key):
        return integer(self.meta.get(key), f"{self.name}: {key}")

    def csv(self, suffix, header):
        path = self.raw / f"{self.name}.{suffix}.csv"
        return rows(self.read(path, checked=True), header, path.name)

    def capture(self):
        count = self.meta_int("watch_frames")
        before = self.meta_int("watch_before.clock_tick")
        after = self.meta_int("watch_after.clock_tick")
        bracket = (after - before) & MASK
        require(2 <= count < CAPACITY and 0 <= before <= MASK and 0 <= after <= MASK
                and bracket < (1 << 31) and self.meta_int("watch_span_ns") == (count - 1) * PERIOD_NS,
                "Invalid Watch frame count, span or card clock bracket")
        for label in ("stopped", "after_read"):
            require(self.meta_int(f"{label}.run") == 0 and self.meta_int(f"{label}.time") == count
                    and self.meta_int(f"{label}.var_count") == 6, f"Invalid Watch buffer state ({label})")
        require(self.meta_int("stopped.head") == self.meta_int("after_read.head"), "Watch head changed during readback")

        xs, current, ai = [], [], []
        first, previous = None, None
        for index, row in enumerate(self.csv("watch", WATCH_FIELDS)):
            require(integer(row[0], "frame index") == index, f"Watch frame index mismatch at {index}")
            signed = integer(row[1], "card tick")
            require(-(1 << 31) <= signed <= MASK, f"Invalid 32-bit tick at frame {index}")
            tick = signed & MASK
            if first is None:
                first = tick
            require(previous is None or ((tick - previous) & MASK) == 1,
                    f"Watch tick discontinuity at frame {index}")
            require(((tick - before) & MASK) <= bracket, f"Watch tick outside clock bracket at frame {index}")
            previous = tick
            xs.append(number(row[2], "encoder position"))
            torque = integer(row[3], "feedback current")
            require(-32768 <= torque <= 32767, f"Invalid signed ATL_TORQUE at frame {index}")
            current.append(torque)
            number(row[4], "planner position")
            number(row[5], "planner velocity")
            ai.append(number(row[6], "AI"))
        require(len(xs) == count, "Watch frame count disagrees with manifest")

        batches = list(self.csv("batches", BATCH_FIELDS))
        require(len(batches) == len(CHANNEL_CODES), "Expected six Watch column reads")
        previous_us = 0
        for index, (code, row) in enumerate(zip(CHANNEL_CODES, batches), 1):
            number_column, value_code, begin, end, frames, rc = (integer(v, "batch field") for v in row[:6])
            require((number_column, value_code, frames, rc) == (index, code, count, 0)
                    and previous_us <= begin <= end and row[6] == "unavailable", f"Invalid batch for channel {code}")
            previous_us = end

        event_rows = list(self.csv("events", EVENT_FIELDS))
        require(tuple(row[0] for row in event_rows) == EVENT_ORDER, "Phase events missing or out of order")
        events = {}
        previous_frame = previous_us = -1
        for name, ms, card_tick, us in event_rows:
            clock_ms, tick, host_us = (integer(v, name) for v in (ms, card_tick, us))
            frame = (tick - first) & MASK
            require(0 <= tick <= MASK and 0 <= clock_ms <= MASK and previous_frame <= frame < count
                    and previous_us <= host_us and host_us >= 0, f"{name}: event absent from Watch or out of order")
            require(tick == self.meta_int(f"{name}.clock_tick") and clock_ms == self.meta_int(f"{name}.clock_ms"),
                    f"{name}: event disagrees with manifest")
            events[name] = {"watch_frame": frame, "card_tick": tick, "card_clock_ms": clock_ms, "host_us": host_us}
            previous_frame, previous_us = frame, host_us
        if self.stop_reason == "reached_max_command_pulse":
            require(events["force_trigger"]["card_tick"] == events["press_stopped"]["card_tick"],
                    "Expected a coincident placeholder force event for the position fallback")
        return first, events, xs, current, ai


def linear_fit(xs, ys):
    if len(xs) < 3:
        return None
    x0, y0 = statistics.fmean(xs), statistics.fmean(ys)
    sum_xx = math.fsum((x - x0) ** 2 for x in xs)
    if not sum_xx:
        return None
    slope = math.fsum((x - x0) * (y - y0) for x, y in zip(xs, ys)) / sum_xx
    intercept = y0 - slope * x0
    residuals = [y - (y0 + slope * (x - x0)) for x, y in zip(xs, ys)]
    return {"samples": len(xs), "slope": slope, "intercept": intercept,
            "rmse": math.sqrt(statistics.fmean(r * r for r in residuals)),
            "max_abs_residual": max(map(abs, residuals))}


def stiffness(xs, force, indices, low_n, high_n, n_per_gf):
    selected = [i for i in indices if low_n <= force[i] * n_per_gf <= high_n]
    fit = linear_fit([xs[i] for i in selected], [force[i] for i in selected])
    result = {"band_N": [low_n, high_n], "samples": len(selected), "status": "insufficient_positive_stiffness"}
    if not fit or fit["slope"] <= 0:
        return result, selected
    result.update(status="ok", xc_pulse=-fit["intercept"] / fit["slope"],
                  k_gf_per_mm=fit["slope"] * 1000, k_N_per_mm=fit["slope"] * 1000 * n_per_gf,
                  rmse_gf=fit["rmse"], rmse_N=fit["rmse"] * n_per_gf,
                  max_abs_residual_gf=fit["max_abs_residual"], max_abs_residual_N=fit["max_abs_residual"] * n_per_gf,
                  observed_force_N=[min(force[i] for i in selected) * n_per_gf,
                                    max(force[i] for i in selected) * n_per_gf])
    return result, selected


def sustained_touch(xs, force, indices, threshold):
    consecutive = 0
    needed = 10_000_000 // PERIOD_NS
    for frame in indices:
        consecutive = consecutive + 1 if force[frame] > threshold else 0
        if consecutive == needed:
            first = frame - needed + 1
            return {"threshold_gf": threshold, "first_frame": first, "confirmed_frame": frame,
                    "encoder_pulse": xs[first], "minimum_duration_ms": 10}
    return {"threshold_gf": threshold, "encoder_pulse": None, "minimum_duration_ms": 10}


def bin_curves(xs, raw, aligned, indices, width):
    bins = defaultdict(list)
    for i in indices:
        bins[math.floor(xs[i] / width)].append(i)
    positions, raw_means, aligned_means, weights = [], [], [], []
    for key in sorted(bins):
        group = bins[key]
        positions.append(statistics.fmean(xs[i] for i in group))
        raw_means.append(statistics.fmean(raw[i] for i in group))
        aligned_means.append(statistics.fmean(aligned[i] for i in group))
        weights.append(len(group))
    return positions, raw_means, aligned_means, weights


def interpolate(x, xs, ys):
    require(xs and xs[0] <= x <= xs[-1], "Interpolation requested outside measured/model support")
    right = bisect_right(xs, x)
    if right == len(xs):
        return ys[-1]
    left = right - 1
    return ys[left] + (x - xs[left]) * (ys[right] - ys[left]) / (xs[right] - xs[left])


def hysteresis(xs, raw, aligned, press, release, peak_n, n_per_gf):
    width = 50
    px, pr, pa, _ = bin_curves(xs, raw, aligned, press, width)
    rx, rr, ra, _ = bin_curves(xs, raw, aligned, release, width)
    low_n, high_n = 0.2, min(3.0, peak_n - 0.1)
    grid = []
    if len(px) >= 2 and len(rx) >= 2 and low_n <= high_n:
        lower, upper = max(px[0], rx[0]), min(px[-1], rx[-1])
        first = math.ceil((lower - width / 2) / width) * width + width // 2
        for position in range(first, math.floor(upper) + 1, width):
            press_aligned, release_aligned = interpolate(position, px, pa), interpolate(position, rx, ra)
            if not all(low_n <= f * n_per_gf <= high_n for f in (press_aligned, release_aligned)):
                continue
            press_raw, release_raw = interpolate(position, px, pr), interpolate(position, rx, rr)
            grid.append({"pulse": position, "press_raw_gf": press_raw, "release_raw_gf": release_raw,
                         "press_aligned_gf": press_aligned, "release_aligned_gf": release_aligned,
                         "raw_delta_gf": press_raw - release_raw,
                         "aligned_delta_gf": press_aligned - release_aligned})

    def stats(key):
        values = [row[key] for row in grid]
        return {"mean_gf": statistics.fmean(values), "median_gf": statistics.median(values),
                "max_abs_gf": max(map(abs, values))} if values else None

    return {"bin_width_pulse": width, "force_band_N": [low_n, high_n], "paired_bins": len(grid),
            "unaligned": stats("raw_delta_gf"), "aligned": stats("aligned_delta_gf"), "grid": grid}


def isotonic(values, weights):
    """Weighted pooled-adjacent-violators fit on the measured position grid."""
    blocks = []
    for value, weight in zip(values, weights):
        blocks.append((value * weight, weight, 1))
        while len(blocks) > 1 and blocks[-2][0] / blocks[-2][1] > blocks[-1][0] / blocks[-1][1]:
            a, b = blocks[-2:]
            blocks[-2:] = [(a[0] + b[0], a[1] + b[1], a[2] + b[2])]
    return [total / weight for total, weight, size in blocks for _ in range(size)]


def force_targets(xs, aligned, press, fit, n_per_gf):
    # Bin by one pulse before enforcing monotonicity. Invert the fitted
    # measured curve within its support, keeping model extrapolations explicit.
    positions, _, forces, weights = bin_curves(xs, aligned, aligned, press, 1)
    monotone = isotonic(forces, weights)
    targets = []
    for newtons in TARGETS_N:
        gf = newtons / n_per_gf
        target, origin = None, "unavailable"
        if len(monotone) >= 2 and monotone[0] <= gf <= monotone[-1]:
            right = bisect_left(monotone, gf)
            if monotone[right] == gf:
                target = positions[right]
            else:
                left = right - 1
                fraction = (gf - monotone[left]) / (monotone[right] - monotone[left])
                target = positions[left] + fraction * (positions[right] - positions[left])
            origin = "observed"
        elif fit["status"] == "ok":
            target = fit["xc_pulse"] + 1000 * newtons / fit["k_N_per_mm"]
            origin = "extrapolated"
        targets.append({"force_N": newtons, "force_gf": gf, "target_pulse": target, "source": origin,
                        "rounded_command_pulse": round(target) if target is not None else None})
    return targets


def trajectory(targets, fit, contacts):
    initial, final = targets[0], targets[-1]
    approach_start, duration = 10500, 0.4
    x0, x1 = initial["target_pulse"], final["target_pulse"]
    contact = fit.get("xc_pulse")
    touch = contacts["3_gf"]["encoder_pulse"]
    result = {"model": "quintic (10u^3 - 15u^4 + 6u^5)", "duration_s": duration,
              "start_pulse": x0, "end_pulse": x1,
              "start_source": initial["source"], "end_source": final["source"],
              "approach_start_pulse": approach_start,
              "unloaded_approach_to_xc_pulse": contact - approach_start if contact is not None else None,
              "approach_to_3gf_touch_pulse": touch - approach_start if touch is not None else None,
              "v2_domain": {"position_pulse": [10000, 22000], "speed_mm_s": [2, 20], "acceleration_mm_s2": [50, 600]},
              "velocity_acceleration_scope": "Average and peak speed, and peak absolute acceleration. Quintic endpoints are at rest.",
              "all_force_targets_observed": all(point["source"] == "observed" for point in targets)}
    if x0 is None or x1 is None or x1 <= x0:
        result.update(status="insufficient_target_support", within_v2_domain=None)
        return result
    travel = (x1 - x0) / 1000
    average = travel / duration
    peak = 1.875 * average
    acceleration = (10 / math.sqrt(3)) * travel / duration ** 2
    checks = {"position": 10000 <= approach_start <= x0 <= x1 <= 22000,
              "average_speed": 2 <= average <= 20, "peak_speed": 2 <= peak <= 20,
              "peak_acceleration": 50 <= acceleration <= 600,
              "precontact_approach_available": contact is not None and approach_start < contact <= x0}
    result.update(status="evaluated", travel_pulse=x1 - x0, travel_mm=travel, average_speed_mm_s=average,
                  peak_speed_mm_s=peak, peak_acceleration_mm_s2=acceleration, checks=checks,
                  within_v2_domain=all(checks.values()))
    return result


def current_preview(xs, current, aligned, selected, base_nodes, n_per_gf):
    reference_x, reference_i = base_nodes
    result = {"basis": "Frozen position_B_primary_v1; 0.5 mm/s positive-motion friction remains in the intercept.",
              "usage": "Preview only. Formal P4-1 calibration uses Z-V2-MODEL-01."}
    if not selected or min(xs[i] for i in selected) < reference_x[0] or max(xs[i] for i in selected) > reference_x[-1]:
        result["status"] = "no_supported_position_baseline_fit"
        return result
    residual = [current[i] - interpolate(xs[i], reference_x, reference_i) for i in selected]
    fit = linear_fit(residual, [aligned[i] for i in selected])
    if not fit:
        result["status"] = "insufficient_current_excursion"
        return result
    result.update(status="ok", samples=fit["samples"], slope_gf_per_raw=fit["slope"],
                  slope_N_per_A=fit["slope"] * n_per_gf / AMP_PER_RAW, intercept_gf=fit["intercept"],
                  intercept_N=fit["intercept"] * n_per_gf, rmse_gf=fit["rmse"], rmse_N=fit["rmse"] * n_per_gf,
                  peak_abs_residual_gf=fit["max_abs_residual"], current_residual_range_raw=[min(residual), max(residual)])
    return result


def analyze(root, session_name, model_root=ROOT):
    session = Session(root, session_name)
    calibration, nodes, model_hashes = load_models(model_root)
    first, events, xs, current, ai = session.capture()
    n_per_gf = calibration["N_per_gf"]
    raw = [calibration["gf_per_sdk"] * value + calibration["gf_intercept"] for value in ai]
    aligned = raw[calibration["shift_frames"]:]
    require(aligned, "Watch does not cover model delay")
    frame = {name: event["watch_frame"] for name, event in events.items()}

    holds = {}
    for phase, minimum in zip(HOLDS, session.hold_ms):
        end, begin = frame[f"{phase}_end"], frame[f"{phase}_begin"]
        require(end - begin >= round(minimum * 1_000_000 / PERIOD_NS) - 1, f"{phase}: hold shorter than protocol")
        tail = end - 500_000_000 // PERIOD_NS
        clipped_end = min(end, len(aligned))
        require(clipped_end > tail, f"{phase}: aligned hold tail missing")
        raw_level = statistics.median(raw[tail:clipped_end])
        aligned_level = statistics.median(aligned[tail:clipped_end])
        torque = statistics.median(current[tail:clipped_end])
        holds[phase] = {"window_first_frame": tail, "window_end_exclusive": clipped_end,
                        "requested_tail_ms": 500, "covered_tail_ms": (clipped_end - tail) * PERIOD_NS / 1e6,
                        "clipped_frames": end - clipped_end, "encoder_pulse": statistics.median(xs[tail:clipped_end]),
                        "raw_force_gf": raw_level, "raw_force_N": raw_level * n_per_gf,
                        "aligned_force_gf": aligned_level, "aligned_force_N": aligned_level * n_per_gf,
                        "current_raw": torque, "current_A": torque * AMP_PER_RAW}
    for phase in ("pre_hold", "post_hold"):
        require(abs(holds[phase]["encoder_pulse"] - 15500) <= 20, f"{phase}: unloaded plateau outside envelope")
    require(abs(holds["peak_hold"]["encoder_pulse"] - session.stopped_pulse) <= 20,
            "Peak plateau outside recorded holding tolerance")
    press = range(frame["press_after"], min(frame["press_stopped"] + 1, len(aligned)))
    return_end = frame["return_settled"]
    release = range(frame["return_after"], min(return_end + 1, len(aligned))) if frame["return_after"] < return_end else range(0)
    require(len(press) >= 2, "No measured press interval")
    peak_n = holds["peak_hold"]["aligned_force_N"]
    contacts = {f"{threshold}_gf": sustained_touch(xs, aligned, press, threshold) for threshold in (3, 5)}
    fit, selected = stiffness(xs, aligned, press, 0.2, 3.0 if peak_n >= 2.5 else 0.9 * peak_n, n_per_gf)
    local = []
    if session.mode == "full_3p2N":
        for low, high in ((0.2, 1.0), (1.0, 2.0), (2.0, 3.0)):
            segment, _ = stiffness(xs, aligned, press, low, high, n_per_gf)
            local.append(segment)
    targets = force_targets(xs, aligned, press, fit, n_per_gf)
    peak_raw = max(current, key=abs)
    drift = {kind: holds["post_hold"][f"{kind}_force_gf"] - holds["pre_hold"][f"{kind}_force_gf"]
             for kind in ("raw", "aligned")}
    return {
        "session_id": session_name, "protocol": PROTOCOL, "mode": session.mode, "structure_ok": True,
        "first_tick": first, "watch_frames": len(xs), "core_period_ns": PERIOD_NS, "events": events,
        "stop_reason": session.stop_reason, "stopped_pulse": session.stopped_pulse,
        "force_calibration": calibration,
        "alignment_rule": "aligned[i] = raw[i + shift_frames]; discard unavailable tail frames.",
        "holds": holds, "return_zero_drift_gf": drift,
        "return_zero_drift_N": {key: value * n_per_gf for key, value in drift.items()},
        "contact": contacts, "stiffness": fit, "local_stiffness": local,
        "hysteresis": hysteresis(xs, raw, aligned, press, release, peak_n, n_per_gf),
        "force_targets": targets, "phase5_quintic": trajectory(targets, fit, contacts),
        "current": {"absolute_peak_signed_raw": peak_raw, "absolute_peak_signed_A": peak_raw * AMP_PER_RAW,
                    "positive_peak_raw": max(current), "negative_peak_raw": min(current),
                    "peak_hold_median_raw": holds["peak_hold"]["current_raw"],
                    "peak_hold_median_A": holds["peak_hold"]["current_A"], "A_per_raw": AMP_PER_RAW},
        "quasistatic_KF_preview": current_preview(xs, current, aligned, selected, nodes, n_per_gf),
        "input_sha256": {**session.hashes, **model_hashes},
    }


def fmt(value, decimals=3):
    return "—" if value is None else f"{value:.{decimals}f}"


def markdown(report):
    cal, fit = report["force_calibration"], report["stiffness"]
    trajectory_result = report["phase5_quintic"]
    lines = [f"# {report['session_id']} 硬弹簧特性摸底", "",
             f"协议 {PROTOCOL}，模式 {report['mode']}，{report['watch_frames']:,} 帧六通道 Watch 结构验收通过。",
             f"停轴原因 {report['stop_reason']}，停稳位置 {report['stopped_pulse']:,} pulse。",
             f"固化 AI 对齐延时 +{cal['delay_ms']} ms，按 +{cal['shift_frames']} 原生帧处理。",
             f"固化力换算原先的仪表实测范围为 {cal['observed_meter_range_g'][0]} 至 "
             f"{cal['observed_meter_range_g'][1]} g。更高力采用同一模型外推。",
             "", "## 平台与回零", "",
             "| 阶段 | 位置 (pulse) | 原始力 (gf / N) | 对齐力 (gf / N) | 电流 (raw / A) | 有效尾段 (ms) |",
             "|---|---:|---:|---:|---:|---:|"]
    for name, hold in report["holds"].items():
        lines.append(f"| {name} | {fmt(hold['encoder_pulse'])} | {fmt(hold['raw_force_gf'])} / {fmt(hold['raw_force_N'])} "
                     f"| {fmt(hold['aligned_force_gf'])} / {fmt(hold['aligned_force_N'])} "
                     f"| {fmt(hold['current_raw'], 1)} / {fmt(hold['current_A'])} | {fmt(hold['covered_tail_ms'], 1)} |")
    drift = report["return_zero_drift_gf"]
    lines.extend(["", f"回零减起点的力偏移为原始 {drift['raw']:+.3f} gf、对齐 {drift['aligned']:+.3f} gf。",
                  "", "## 初触与刚度", ""])
    for contact in report["contact"].values():
        lines.append(f"- 持续 10 ms 超过 {contact['threshold_gf']} gf 的首次位置为 {fmt(contact['encoder_pulse'])} pulse。")
    lines.extend(["", "| 力段 (N) | 样本 | 刚度 (gf/mm / N/mm) | 有效接触点 (pulse) | RMSE (gf / N) | 最大残差 (gf / N) |",
                  "|---|---:|---:|---:|---:|---:|"])
    for item in (fit, *report["local_stiffness"]):
        lo, hi = item["band_N"]
        pair = " | ".join(" / ".join(fmt(item.get(key)) for key in keys) for keys in
                          (("k_gf_per_mm", "k_N_per_mm"), ("rmse_gf", "rmse_N"),
                           ("max_abs_residual_gf", "max_abs_residual_N")))
        stiff_pair, errors = pair.split(" | ", 1)
        lines.append(f"| {lo:.3f}–{hi:.3f} | {item['samples']} | {stiff_pair} | {fmt(item.get('xc_pulse'))} | {errors} |")

    hyst = report["hysteresis"]
    lines.extend(["", "## 加卸载滞回", "",
                  f"共同力区间 {hyst['force_band_N'][0]:.3f}–{hyst['force_band_N'][1]:.3f} N。"
                  f"以 50 pulse 网格比较压缩减卸载，共 {hyst['paired_bins']} 格。",
                  "", "| 对齐口径 | 均值 (gf) | 中位数 (gf) | 最大绝对差 (gf) |", "|---|---:|---:|---:|"])
    for key in ("unaligned", "aligned"):
        item = hyst[key] or {}
        label = "未对齐" if key == "unaligned" else "+24.31 ms 对齐"
        lines.append(f"| {label} | {fmt(item.get('mean_gf'))} | {fmt(item.get('median_gf'))} | {fmt(item.get('max_abs_gf'))} |")
    lines.extend(["", "## 目标力与第五阶段 0.4 s 轨迹", "",
                  "| 目标 (N) | 插值位置 (pulse) | 取整位置 (pulse) | 来源 |", "|---:|---:|---:|---|"])
    for target in report["force_targets"]:
        lines.append(f"| {target['force_N']:.1f} | {fmt(target['target_pulse'])} "
                     f"| {fmt(target['rounded_command_pulse'], 0)} | {target['source']} |")
    lines.append("")
    if "travel_mm" in trajectory_result:
        passed = trajectory_result["within_v2_domain"]
        lines.append(f"净行程 {trajectory_result['travel_pulse']:.1f} pulse，"
                     f"均速 {trajectory_result['average_speed_mm_s']:.3f} mm/s，峰速 {trajectory_result['peak_speed_mm_s']:.3f} mm/s，"
                     f"峰加速度 {trajectory_result['peak_acceleration_mm_s2']:.3f} mm/s²。"
                     f"V2.0 域核算{'通过' if passed else '未通过'}。"
                     "速度与加速度按均速、峰速和峰加速度校核，五次曲线端点速度与加速度为零。")
        if not passed:
            lines.append("未通过的项目为 " + "、".join(key for key, ok in trajectory_result["checks"].items() if not ok) + "。")
    else:
        lines.append("该会话的目标力覆盖不足，无法核算轨迹。")
    lines.append(f"从 10,500 pulse 到线性接触点的空载趋近余量为 "
                 f"{fmt(trajectory_result['unloaded_approach_to_xc_pulse'])} pulse。")
    if not trajectory_result["all_force_targets_observed"]:
        lines.append("目标表包含外推或无法确定的力点。")

    cur, preview = report["current"], report["quasistatic_KF_preview"]
    lines.extend(["", "## 电流与准静态力预览", "",
                  f"全程绝对峰值（带符号）{cur['absolute_peak_signed_raw']} raw / {cur['absolute_peak_signed_A']:.3f} A，"
                  f"峰值保持中位数 {cur['peak_hold_median_raw']:.1f} raw / {cur['peak_hold_median_A']:.3f} A。"])
    if preview["status"] == "ok":
        lines.append(f"扣除 B 位置基准后的力斜率为 {preview['slope_gf_per_raw']:.6f} gf/raw "
                     f"（{preview['slope_N_per_A']:.6f} N/A），截距 {preview['intercept_gf']:.3f} gf，"
                     f"RMSE {preview['rmse_gf']:.3f} gf。截距包含 0.5 mm/s 正向动摩擦常偏置，"
                     "正式标定由 P4-1 接入 Z-V2-MODEL-01。")
    else:
        lines.append("本次数据不足以拟合宽量程电流斜率。")
    lines.extend(["", "## 输入文件 SHA-256", ""])
    lines.extend(f"- {path} — {digest}" for path, digest in sorted(report["input_sha256"].items()))
    return "\n".join(lines) + "\n"


def write_report(report, prefix):
    prefix.parent.mkdir(parents=True, exist_ok=True)
    output_json = prefix.with_name(prefix.name + ".hard_spring.json")
    output_md = prefix.with_name(prefix.name + ".hard_spring.md")
    output_json.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    output_md.write_text(markdown(report), encoding="utf-8")
    return output_json, output_md


def fixture_capture(root):
    name = "Z-P4-0-HARD_fixture"
    raw = root / "data" / "raw"
    raw.mkdir(parents=True)
    (root / "manifest").mkdir()
    calibration, (knots, baseline), _ = load_models(ROOT)
    n_per_gf = calibration["N_per_gf"]
    shift = calibration["shift_frames"]
    start, stop, xc, k = 15500, 18820, 16300, 1.275
    speed, acceleration = 500, 20000  # pulse/s and pulse/s²
    ramp_time = speed / acceleration
    total_time = (stop - start) / speed + ramp_time
    move_frames = round(total_time * 20_000)
    first_tick = MASK - 70
    press_start = 20_200
    press_stopped = press_start + move_frames + 40
    peak_begin, peak_end = press_stopped + 5, press_stopped + 40_005
    release_start = peak_end + 200
    returned = release_start + move_frames + 40
    post_begin, post_end = returned + 5, returned + 30_005
    count = post_end + shift + 20
    event_frames = (20, 20_020, press_start - 5, press_start, press_start + move_frames - 100,
                    press_stopped, peak_begin, peak_end, release_start - 5, release_start, returned,
                    post_begin, post_end)
    metadata = {"session_id": name, "protocol": PROTOCOL, "entry": "probe", "mode": "full_3p2N",
                "outcome": "complete", "GTN_Close.rc": 0, "core_period_ns": PERIOD_NS, "unloaded_pulse": start,
                "max_command_pulse": 20000, "stop_trigger_v": 3.35, "stop_reason": "force_threshold",
                "force_triggered": 1, "trigger_adc_v": 3.36, "stopped_pulse": stop,
                "watch_interval": 0, "watch_read_capacity": CAPACITY, "watch_discontinuities": 0,
                "watch_frames": count, "watch_span_ns": (count - 1) * PERIOD_NS,
                "watch_before.clock_tick": (first_tick - 3) & MASK,
                "watch_after.clock_tick": (first_tick + count + 2) & MASK}
    for label in ("stopped", "after_read"):
        metadata.update({f"{label}.run": 0, f"{label}.time": count,
                         f"{label}.head": count, f"{label}.var_count": 6})

    def travel(elapsed):
        if elapsed <= 0:
            return 0.0, 0.0
        if elapsed >= total_time:
            return stop - start, 0.0
        if elapsed < ramp_time:
            return 0.5 * acceleration * elapsed ** 2, acceleration * elapsed
        if elapsed > total_time - ramp_time:
            remaining = total_time - elapsed
            return stop - start - 0.5 * acceleration * remaining ** 2, acceleration * remaining
        return speed * (elapsed - ramp_time / 2), speed

    positions, speeds, force_gf = [], [], []
    for i in range(count):
        loaded, load_speed = travel((i - press_start) / 20_000)
        removed, release_speed = travel((i - release_start) / 20_000)
        x = start + loaded - removed
        dx = max(x - xc, 0.0)
        # Unloading is 2 gf higher on the common loaded branch. The
        # measurement lag makes press-minus-release more negative.
        mechanical = 2 * min(dx / 35, 1) if i >= release_start else 0
        positions.append(x)
        speeds.append((load_speed - release_speed) / 20_000)
        force_gf.append(k * dx / (1000 * n_per_gf) + mechanical)

    def watch_rows():
        for i, x in enumerate(positions):
            delayed_gf = force_gf[max(i - shift, 0)]
            noise_gf = (((i * 97) % 251) / 250 - 0.5) * 0.10
            ai_raw = round((delayed_gf + noise_gf - calibration["gf_intercept"]) / calibration["gf_per_sdk"])
            torque = round(interpolate(x, knots, baseline) + 25.0 + force_gf[i] / 0.6)
            tick = (first_tick + i) & MASK
            sdk_tick = tick - (1 << 32) if i % 2 and tick >= 1 << 31 else tick
            yield i, sdk_tick, f"{x:.5f}", torque, f"{x:.5f}", f"{speeds[i]:.8f}", ai_raw

    def write(suffix, header, values):
        path = raw / f"{name}.{suffix}.csv"
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(header)
            writer.writerows(values)
        metadata[f"sha256.{path.name}"] = sha256(path.read_bytes())

    write("watch", WATCH_FIELDS, watch_rows())
    t = count * 50 + 100
    write("batches", BATCH_FIELDS,
          ((i, code, t + i * 100, t + i * 100 + 10, count, 0, "unavailable") for i, code in enumerate(CHANNEL_CODES, 1)))
    event_rows = []
    for name_event, frame in zip(EVENT_ORDER, event_frames):
        clock_ms = (first_tick + frame) // 20
        tick = (first_tick + frame) & MASK
        metadata[f"{name_event}.clock_ms"] = clock_ms
        metadata[f"{name_event}.clock_tick"] = tick
        event_rows.append((name_event, clock_ms, tick, frame * 50))
    write("events", EVENT_FIELDS, event_rows)
    write("monitor", ("phase", "host_us", "encoder_pulse"), (("post_hold", count * 50, start),))
    manifest = root / "manifest" / f"{name}.txt"
    manifest.write_text("".join(f"{key}={value}\n" for key, value in metadata.items()), encoding="utf-8")
    return name, raw / f"{name}.watch.csv", manifest, xc, k


def expect_rejection(root, session, reason):
    try:
        analyze(root, session)
    except ValueError as error:
        require(reason in str(error), f"Unexpected rejection: {error}")
    else:
        raise ValueError(f"Did not reject {reason}")


def run_fixture(root):
    session, watch, manifest, xc, k = fixture_capture(root)
    require(main(["analyze", session], root) == 0, "analyze CLI failed")
    path = root / "results" / f"{session}.hard_spring.json"
    report = json.loads(path.read_bytes())
    require(report["first_tick"] + report["watch_frames"] > MASK and len(report["events"]) == 13
            and len(report["input_sha256"]) == 7 and path.with_suffix(".md").is_file(),
            "Missing wrap, events, hashes or report")
    fit = report["stiffness"]
    require(abs(fit["xc_pulse"] - xc) < 20 and abs(fit["k_N_per_mm"] - k) < 0.02
            and len(report["local_stiffness"]) == 3
            and all(abs(item["k_N_per_mm"] - k) < 0.02 for item in report["local_stiffness"]),
            "Contact-zero or stiffness inversion failed")
    require(xc < report["contact"]["3_gf"]["encoder_pulse"] < report["contact"]["5_gf"]["encoder_pulse"] < xc + 60,
            "Sustained 3/5 gf first touch not resolved")
    loop = report["hysteresis"]
    aligned = loop["aligned"]["mean_gf"]
    raw = loop["unaligned"]["mean_gf"]
    require(abs(aligned + 2.0) < 0.15 and abs(raw) - abs(aligned) > 2.0, "Delay or mechanical hysteresis recovery failed")
    for point in report["force_targets"]:
        expected = xc + 1000 * point["force_N"] / k
        require(point["source"] == "observed" and abs(point["target_pulse"] - expected) < 3,
                f"Wrong target at {point['force_N']} N")
    require(report["phase5_quintic"]["within_v2_domain"] and report["phase5_quintic"]["all_force_targets_observed"],
            "Quintic V2 domain check failed")
    require(abs(report["quasistatic_KF_preview"]["slope_gf_per_raw"] - 0.6) < 0.01,
            "Quasistatic current-force slope not recovered")
    shallow_targets = force_targets([16000, 16500, 17000], [0, 30, 90], range(3), fit, report["force_calibration"]["N_per_gf"])
    require(shallow_targets[0]["source"] == "observed" and shallow_targets[-1]["source"] == "extrapolated",
            "Unobserved force target not identified as extrapolated")

    original = watch.read_bytes()
    watch.write_bytes(original + b"\n")
    expect_rejection(root, session, "SHA-256")
    lines = original.splitlines(keepends=True)
    fields = lines[3].split(b",")
    fields[1] = str(int(fields[1]) + 1).encode("ascii")
    lines[3] = b",".join(fields)
    damaged = b"".join(lines)
    watch.write_bytes(damaged)
    manifest.write_text(manifest.read_text(encoding="utf-8").replace(sha256(original), sha256(damaged)), encoding="utf-8")
    expect_rejection(root, session, "Watch tick discontinuity")
    print(f"Fixture: xc={fit['xc_pulse']:.2f} pulse, k={fit['k_N_per_mm']:.6f} N/mm, "
          f"hysteresis unaligned={raw:+.3f} gf, aligned={aligned:+.3f} gf, seven observed targets, V2 domain PASS.")


def self_test(root):
    test_root = root / "tmp_selftest"
    test_root.mkdir()
    try:
        with tempfile.TemporaryDirectory(dir=test_root) as temp:
            run_fixture(Path(temp))
    finally:
        test_root.rmdir()
    print("P4-0 hard spring offline self-test passed: full replay, force, targets, current, tick gap and SHA-256.")


def main(argv=None, root=ROOT):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    commands = parser.add_subparsers(dest="command")
    analyze_cmd = commands.add_parser("analyze")
    analyze_cmd.add_argument("session")
    analyze_cmd.add_argument("--output-prefix", type=Path)
    args = parser.parse_args(argv)
    if args.self_test == bool(args.command):
        parser.error("use analyze or --self-test")
    try:
        if args.self_test:
            self_test(root)
        else:
            report = analyze(root, args.session)
            prefix = args.output_prefix or root / "results" / args.session
            for path in write_report(report, prefix):
                print(path)
    except (OSError, ValueError, KeyError, TypeError, csv.Error) as error:
        print(f"P4-0 hard spring replay: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
