"""Offline P4-0 replay. This script has no hardware access."""

import argparse
from bisect import bisect_right
import csv
import hashlib
import json
import math
import re
import statistics as stats
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NOMINAL_POINTS = (0.0, 0.2, 0.5, 1.0, 1.5, 2.0, 3.0)
POSITION_MODEL = ROOT.parent / "01_位置相关空载电流辨识/models/position_B_primary_v1.json"
TICK_US = 50
FORCE_N_PER_GF = 0.00980665


def finite(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"Nonfinite value: {value}")
    return number


def static_current_residual(positions, currents):
    model_bytes = POSITION_MODEL.read_bytes()
    model = json.loads(model_bytes)
    lo, hi = model["range_pulse"]
    nodes, baseline = model["node_pulse"], model["current_raw"]
    if min(positions) < lo or max(positions) > hi:
        return {"current_residual_status": "outside_P1_position_domain"}

    residuals = []
    for pos, measured in zip(positions, currents):
        right = min(bisect_right(nodes, pos), len(nodes) - 1)
        left = right - 1
        fraction = (pos - nodes[left]) / (nodes[right] - nodes[left])
        predicted = baseline[left] + fraction * (baseline[right] - baseline[left])
        residuals.append(measured - predicted)
    return {"current_residual_status": "stationary_model_P1",
            "current_residual_mean_raw": stats.mean(residuals),
            "current_residual_sd_raw": stats.stdev(residuals),
            "position_model_sha256": hashlib.sha256(model_bytes).hexdigest()}


def read_capture(session):
    if not re.fullmatch(r"Z-(?:FA0|P4-0)_[0-9_-]+", session):
        raise ValueError(f"Invalid capture session: {session}")
    manifest_path = ROOT / "manifest" / f"{session}.txt"
    adc_path = ROOT / "data/raw" / f"{session}.adc.csv"
    watch_path = ROOT / "data/raw" / f"{session}.watch.csv"
    manifest = dict(line.split("=", 1) for line in
                    manifest_path.read_text(encoding="utf-8-sig").splitlines() if "=" in line)
    if (manifest.get("session") != session
            or manifest.get("protocol") not in ("stage4_A0", "stage4_P4_0")
            or manifest.get("outcome") != "watch_structure_ok_ai_semantics_pending"
            or manifest.get("core_period_ns") != "50000"
            or manifest.get("watch_discontinuities") != "0"
            or manifest.get("watch_clock_bracket_ok") != "1"):
        raise ValueError(f"{session}: incomplete Watch capture or unverified native timebase")

    ai, positions, currents = [], [], []
    previous_tick = None
    with watch_path.open(newline="", encoding="utf-8-sig") as stream:
        for index, row in enumerate(csv.DictReader(stream)):
            signed_tick = int(row["card_tick_sdk"])
            tick = signed_tick & 0xffffffff
            if (not -0x80000000 <= signed_tick <= 0xffffffff or int(row["frame"]) != index
                    or (previous_tick is not None and (tick - previous_tick) & 0xffffffff != 1)):
                raise ValueError(f"{session}: invalid or discontinuous Watch frame {index}")
            previous_tick = tick
            ai.append(finite(row["ai_sdk"]))
            positions.append(finite(row["encoder_position_raw"]))
            current = int(row["current_feedback_raw"])
            if not -32768 <= current <= 32767:
                raise ValueError(f"{session}: invalid signed current at frame {index}")
            currents.append(current)
    span_us = (len(ai) - 1) * TICK_US
    if (len(ai) != int(manifest["watch_frames"]) or span_us * 1000 != int(manifest["watch_span_ns"])
            or span_us < int(manifest["seconds_requested"]) * 1_000_000 - 2 * TICK_US):
        raise ValueError(f"{session}: Watch frame count or duration mismatch")

    adc_raw, volts = [], []
    with adc_path.open(newline="", encoding="utf-8-sig") as stream:
        for index, row in enumerate(csv.DictReader(stream)):
            if int(row["sample"]) != index or row["voltage_rc"] != "0" or row["adc_rc"] != "0":
                raise ValueError(f"{session}: invalid ADC sample {index}")
            if index == 0:
                continue  # First read precedes Watch start and can have a different reference state.
            count = int(row["adc_raw"])
            if not -32768 < count < 32767:
                raise ValueError(f"{session}: ADC rail at sample {index}")
            adc_raw.append(count)
            volts.append(finite(row["voltage_v"]))
    if len(adc_raw) < 2 or len(adc_raw) + 1 != int(manifest["adc_attempted_samples"]):
        raise ValueError(f"{session}: ADC sample count mismatch")
    summary = {
        "session": session,
        "kind": manifest.get("p4_capture_kind", "historical_A0"),
        "watch_frames": len(ai),
        "span_us": span_us,
        "watch_ai_median_sdk": stats.median(ai),
        "watch_ai_sd_sdk": stats.stdev(ai),
        "adc_median_count": stats.median(adc_raw),
        "adc_median_v": stats.median(volts),
        "current_sd_raw": stats.stdev(currents),
        "position_span_pulse": max(positions) - min(positions),
        "input_sha256": {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in (manifest_path, adc_path, watch_path)
        },
    }
    if summary["kind"] == "static":
        summary.update(repeat=int(manifest["p4_repeat"]), direction=manifest["p4_direction"],
                       nominal_n=finite(manifest["p4_nominal_n"]),
                       reference_n=finite(manifest["p4_reference_n"]))
    if summary["kind"] == "noise":
        summary.update(static_current_residual(positions, currents))
    return summary, ai


def line_fit(x, y):
    linear = stats.linear_regression(x, y)
    if linear.slope == 0:
        raise ValueError("Reference load response is flat")
    return {"slope": linear.slope, "intercept": linear.intercept}


def static_model(points, x, y):
    return line_fit([p[x] for p in points], [p[y] for p in points])


def predict(model, value):
    return model["slope"] * value + model["intercept"]


def calibrate(points, noise, position_span):
    expected = {(repeat, direction, nominal)
                for repeat in (1, 2, 3)
                for direction in ("ascending", "descending") for nominal in NOMINAL_POINTS}
    by_slot = {(p["repeat"], p["direction"], p["nominal_n"]): p for p in points}
    if len(by_slot) != len(points) or by_slot.keys() != expected:
        missing = sorted(expected - by_slot.keys())
        raise ValueError(f"Need each of 42 unique static slots; missing {missing}")
    if len({p["session"] for p in points}) != len(points):
        raise ValueError("Duplicate capture session")
    if position_span < 0 or any(p["position_span_pulse"] > position_span for p in [*points, noise]):
        raise ValueError("At least one capture exceeded the declared stationary position span")
    if any((p["reference_n"] == 0) != (p["nominal_n"] == 0) or p["reference_n"] < 0 for p in points):
        raise ValueError("Invalid measured reference load")
    for repeat in (1, 2, 3):
        for direction in ("ascending", "descending"):
            group = [by_slot[repeat, direction, p] for p in NOMINAL_POINTS]
            if any(left["reference_n"] >= right["reference_n"] for left, right in zip(group, group[1:])):
                raise ValueError(f"Reference loads are not strictly ordered for repeat {repeat} {direction}")
            chronological = group if direction == "ascending" else list(reversed(group))
            sessions = [p["session"] for p in chronological]
            if sessions != sorted(sessions):
                raise ValueError(f"Capture times do not follow the stated direction for repeat {repeat} {direction}")
        if by_slot[repeat, "ascending", 3.0]["session"] >= by_slot[repeat, "descending", 3.0]["session"]:
            raise ValueError(f"Ascending must finish before descending in repeat {repeat}")

    ai = "watch_ai_median_sdk"
    model = static_model(points, ai, "reference_n")
    trial_errors = {}
    for point in points:
        error = predict(model, point[ai]) - point["reference_n"]
        trial_errors[point["repeat"], point["direction"], point["nominal_n"]] = error
        point["fit_residual_n"] = error
    hysteresis = [abs(trial_errors[r, "ascending", n] - trial_errors[r, "descending", n])
                  for r in (1, 2, 3) for n in NOMINAL_POINTS]
    held_out = []
    for repeat in (1, 2, 3):
        model_without_repeat = static_model([p for p in points if p["repeat"] != repeat], ai, "reference_n")
        errors = [predict(model_without_repeat, p[ai]) - p["reference_n"]
                  for p in points if p["repeat"] == repeat]
        held_out.append({"repeat": repeat, "rmse_n": math.sqrt(stats.mean(e * e for e in errors)),
                         "max_abs_n": max(map(abs, errors))})
    return {
        "status": "pending_metrology_acceptance",
        "force_n_from_watch_ai_sdk": model,
        "watch_ai_sdk_from_adc_count": static_model(points, "adc_median_count", ai),
        "watch_ai_sdk_from_adc_v": static_model(points, "adc_median_v", ai),
        "max_abs_fit_residual_n": max(map(abs, trial_errors.values())),
        "max_paired_hysteresis_n": max(hysteresis),
        "leave_complete_repeat_out": held_out,
        "stationary_position_span_limit_pulse": position_span,
        "force_noise_sd_n": noise["watch_ai_sd_sdk"] * abs(model["slope"]),
        "force_noise_sd_gf": noise["watch_ai_sd_sdk"] * abs(model["slope"]) / FORCE_N_PER_GF,
        "noise": noise,
        "static_points": points,
    }


def measure_latency(event, summary, values):
    if summary["kind"] != "timing" or not event["source"].strip():
        raise ValueError("Timing requires a marked P4-0 capture and traceable reference source")
    a, b, stamp, c, d = (finite(event[name]) for name in
                         ("pre_start_us", "pre_end_us", "reference_us", "post_start_us", "post_end_us"))
    uncertainty = finite(event["reference_uncertainty_us"])
    if not 0 <= a < b < stamp < c < d <= summary["span_us"] or uncertainty < 0:
        raise ValueError(f"{summary['session']}: invalid reference time, windows or uncertainty")
    a_idx, b_idx, c_idx, d_idx = (math.ceil(t / TICK_US) for t in (a, b, c, d))
    pre, post = values[a_idx:b_idx], values[c_idx:d_idx]
    if min(len(pre), len(post)) < 2:
        raise ValueError(f"{summary['session']}: timing windows must contain at least two native frames")
    before, after = stats.median(pre), stats.median(post)
    step = after - before
    if abs(step) <= 5 * max(stats.stdev(pre), stats.stdev(post)):
        raise ValueError(f"{summary['session']}: force step is not distinct from baseline noise")
    threshold = (before + after) / 2
    crossings = [i for i in range(b_idx, c_idx + 1)
                 if (values[i - 1] - threshold) * step < 0 <= (values[i] - threshold) * step]
    if len(crossings) != 1:
        raise ValueError(f"{summary['session']}: expected a unique half-amplitude crossing")
    return {"capture": summary, "reference": event, "ai_edge_us": crossings[0] * TICK_US,
            "delay_us": crossings[0] * TICK_US - stamp,
            "uncertainty_budget_us": uncertainty + TICK_US}


def timing(events):
    if len(events) < 3 or len({row["session"] for row in events}) != len(events):
        raise ValueError("Need at least three distinct timing captures")
    captures = [measure_latency(event, *read_capture(event["session"])) for event in events]
    delays = [capture["delay_us"] for capture in captures]
    for index, capture in enumerate(captures):
        other_delays = delays[:index] + delays[index + 1:]
        capture["leave_one_event_out_residual_us"] = capture["delay_us"] - stats.median(other_delays)
    return {"status": "pending_timebase_and_causality_acceptance",
            "median_delay_us": stats.median(delays), "events": captures}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    inspect = modes.add_parser("inspect")
    inspect.add_argument("session")
    calibration = modes.add_parser("calibrate")
    calibration.add_argument("--static", nargs="+", metavar="SESSION", required=True)
    calibration.add_argument("--noise", required=True)
    calibration.add_argument("--position-span-pulse", type=finite, required=True)
    delay = modes.add_parser("timing")
    delay.add_argument("events_csv", type=Path)
    for mode in (inspect, calibration, delay):
        mode.add_argument("--output", type=Path)
    args = parser.parse_args()

    if args.mode == "inspect":
        report, _ = read_capture(args.session)
    elif args.mode == "calibrate":
        points = [read_capture(session)[0] for session in args.static]
        noise, _ = read_capture(args.noise)
        if any(p["kind"] != "static" or p["span_us"] < 1_999_900 for p in points):
            raise ValueError("Expected P4-0 static captures of 2 s")
        if noise["kind"] != "noise" or noise["span_us"] < 9_999_900:
            raise ValueError("Expected P4-0 no-contact noise capture of 10 s")
        if noise["current_residual_status"] != "stationary_model_P1":
            raise ValueError("No-contact hold must lie in the frozen P1 position domain to estimate sigma_0")
        report = calibrate(points, noise, args.position_span_pulse)
    else:
        with args.events_csv.open(newline="", encoding="utf-8-sig") as stream:
            report = timing(list(csv.DictReader(stream)))
        report["event_index_sha256"] = hashlib.sha256(args.events_csv.read_bytes()).hexdigest()

    payload = json.dumps(report, indent=2, allow_nan=False) + "\n"
    if args.output is None:
        print(payload, end="")
    else:
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(payload)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError) as error:
        raise SystemExit(str(error))
