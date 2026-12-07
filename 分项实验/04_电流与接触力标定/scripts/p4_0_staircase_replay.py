"""Offline replay for the P4-0 AI staircase protocols. Requires only the Python standard library."""

import argparse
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
LEGACY_PROTOCOL = "Z-P4-0-AI-STAIR-01"
PROTOCOL = "Z-P4-0-AI-STAIR-02"
CONTACT_PULSE = {LEGACY_PROTOCOL: 15670, PROTOCOL: 14600}
FORCE_N_PER_GF = 0.00980665
TICK_NS = 50_000
TICK_MASK = (1 << 32) - 1
READ_CAPACITY = 100_000
ADC_SATURATION_V = 9.90
SOFT_SPRING_SAFETY_V = 2.50
CHANNEL_CODES = (1201, 30000, 61201, 6000, 6001, 33000)
WATCH_FIELDS = ("frame", "card_tick_sdk", "encoder_position_raw", "current_feedback_raw",
                "planner_position_watch", "planner_velocity_watch", "ai_sdk")
ADC_FIELDS = ("sample", "host_voltage_begin_us", "host_voltage_end_us", "host_raw_begin_us",
              "host_raw_end_us", "voltage_v", "adc_raw", "voltage_clock_raw", "adc_clock_raw",
              "voltage_rc", "adc_rc")
BATCH_FIELDS = ("column", "channel_code", "host_read_begin_us", "host_read_end_us", "frames", "rc", "overflow")
METER_FIELDS = ("step_index", "direction", "target_pulse", "nominal_force_g", "watch_frames",
                "watch_ai_median_sdk", "watch_ai_sd_sdk", "adc_count_median", "adc_v_median",
                "current_median_raw", "enc_pos_min_pulse", "enc_pos_max_pulse", "meter_g")
STEP_OFFSETS = (("start", -270, 0), ("ascending", 1000, 24), ("ascending", 2500, 60),
                ("ascending", 4000, 96), ("ascending", 5500, 132), ("descending", 2500, 60),
                ("descending", -270, 0))


def steps_for(protocol):
    contact = CONTACT_PULSE[protocol]
    return tuple((direction, contact + offset, nominal) for direction, offset, nominal in STEP_OFFSETS)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def finite(value, label):
    try:
        number = float(value)
    except (ValueError, TypeError) as error:
        raise ValueError(f"{label}: invalid number {value!r}") from error
    require(math.isfinite(number), f"{label}: nonfinite number")
    return number


def integer(value, label):
    number = finite(value, label)
    require(number.is_integer(), f"{label}: expected integer")
    return int(number)


def summary(values):
    require(bool(values), "Cannot summarize an empty sample")
    return {"median": statistics.median(values), "sd": statistics.pstdev(values),
            "min": min(values), "max": max(values)}


def csv_rows(content, fields, label, *, exact=True):
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
    header = tuple(reader.fieldnames or ())
    require(header == fields if exact else len(set(header)) == len(header) and set(fields) <= set(header),
            f"{label}: invalid CSV header")
    for row in reader:
        require(None not in row and None not in row.values(), f"{label}: malformed row {reader.line_num}")
        yield row


class Session:
    def __init__(self, root, session, mode):
        require(re.fullmatch(r"[A-Za-z0-9_-]+", session), f"Invalid session ID: {session!r}")
        self.root = root
        self.id = session
        self.mode = mode
        self.hashes = {}
        manifest = root / "manifest" / f"{session}.txt"
        self.meta = {}
        for line in self.read(manifest).decode("utf-8-sig").splitlines():
            key, delimiter, value = line.partition("=")
            if delimiter:
                self.meta[key] = value.strip()
        self.protocol = self.meta.get("protocol")
        require(self.meta.get("session_id") == session and self.protocol in CONTACT_PULSE
                and self.meta.get("mode") == mode, f"{session}: manifest session, protocol or mode mismatch")
        require(self.meta.get("outcome") == "complete" and self.meta.get("GTN_Close.rc") == "0",
                f"{session}: capture or controller cleanup incomplete")
        require(self.meta_int("core_period_ns") == TICK_NS, f"{session}: core period is not 50000 ns")
        if self.protocol == PROTOCOL:
            require(self.meta_int("contact_pulse") == CONTACT_PULSE[self.protocol],
                    f"{session}: unexpected contact point for protocol")
        self.raw = root / "data" / "raw"

    def read(self, path, *, checked=False):
        content = path.read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        if checked:
            expected = self.meta.get(f"sha256.{path.name}", "")
            require(re.fullmatch(r"[0-9a-fA-F]{64}", expected) and digest == expected.lower(),
                    f"{path.name}: SHA-256 missing or mismatched")
        key = path.relative_to(self.root).as_posix() if path.is_relative_to(self.root) else str(path)
        self.hashes[key] = digest
        return content

    def meta_int(self, name):
        return integer(self.meta.get(name), f"{self.id}: {name}")

    def capture(self, step=None):
        step_key = f"step{step:02}" if step is not None else ""
        prefix = step_key + "." if step_key else ""
        artifact = self.id + "_" + step_key if step_key else self.id

        def rows(suffix, fields):
            path = self.raw / f"{artifact}.{suffix}.csv"
            return csv_rows(self.read(path, checked=True), fields, path.name)

        frames = self.meta_int(prefix + "watch_frames")
        before = self.meta_int(prefix + "watch_before.clock_tick")
        after = self.meta_int(prefix + "watch_after.clock_tick")
        require(0 <= before <= TICK_MASK and 0 <= after <= TICK_MASK, f"{artifact}: invalid clock bracket")
        bracket = (after - before) & TICK_MASK
        require(2 <= frames < READ_CAPACITY and bracket < (1 << 31), f"{artifact}: invalid frame count or bracket")
        values = {name: [] for name in WATCH_FIELDS[1:]}
        previous = None
        for index, row in enumerate(rows("watch", WATCH_FIELDS)):
            require(integer(row["frame"], artifact) == index, f"{artifact}: Watch frame index mismatch")
            tick = integer(row["card_tick_sdk"], artifact)
            require(-(1 << 31) <= tick <= TICK_MASK, f"{artifact}: invalid 32-bit Watch tick")
            tick &= TICK_MASK
            require(previous is None or ((tick - previous) & TICK_MASK) == 1,
                    f"{artifact}: Watch tick discontinuity at frame {index}")
            require(((tick - before) & TICK_MASK) <= bracket, f"{artifact}: Watch tick outside clock bracket")
            previous = tick
            for name, column in values.items():
                column.append(finite(row[name], name))
            current = values["current_feedback_raw"][-1]
            require(current.is_integer() and -32768 <= current <= 32767,
                    f"{artifact}: invalid signed current")
        require(len(values["card_tick_sdk"]) == frames and self.meta_int(prefix + "watch_discontinuities") == 0,
                f"{artifact}: Watch frame count or discontinuity disagrees with manifest")
        span_ns = (frames - 1) * TICK_NS
        duration_ms = 2500 if step_key else 2000
        require(self.meta_int("watch_duration_ms") == duration_ms
                and self.meta_int(prefix + "watch_span_ns") == span_ns
                and span_ns >= duration_ms * 1_000_000 - 2 * TICK_NS,
                f"{artifact}: Watch span mismatch")
        for label in ("stopped", "after_read"):
            key = prefix + label + "."
            require(self.meta_int(key + "run") == 0 and self.meta_int(key + "time") == frames
                    and self.meta_int(key + "var_count") == len(CHANNEL_CODES),
                    f"{artifact}: Watch buffer state mismatch ({label})")
        require(self.meta_int(prefix + "stopped.head") == self.meta_int(prefix + "after_read.head"),
                f"{artifact}: Watch buffer head changed during read")

        batch_rows = list(rows("batches", BATCH_FIELDS))
        require(len(batch_rows) == len(CHANNEL_CODES), f"{artifact}: expected six Watch column reads")
        previous_read = 0
        for index, (code, row) in enumerate(zip(CHANNEL_CODES, batch_rows), 1):
            begin = integer(row["host_read_begin_us"], artifact)
            end = integer(row["host_read_end_us"], artifact)
            require(integer(row["column"], artifact) == index and integer(row["channel_code"], artifact) == code
                    and integer(row["frames"], artifact) == frames and integer(row["rc"], artifact) == 0
                    and previous_read <= begin <= end and row["overflow"] == "unavailable",
                    f"{artifact}: invalid batch for channel {code}")
            previous_read = end

        voltages, counts = [], []
        previous_end = 0
        for index, row in enumerate(rows("adc", ADC_FIELDS)):
            require(integer(row["sample"], artifact) == index and integer(row["voltage_rc"], artifact) == 0
                    and integer(row["adc_rc"], artifact) == 0, f"{artifact}: invalid ADC sample or SDK error")
            start_v, end_v, start_raw, end_raw = (integer(row[name], artifact) for name in ADC_FIELDS[1:5])
            require(previous_end <= start_v <= end_v <= start_raw <= end_raw, f"{artifact}: invalid ADC host timestamps")
            previous_end = end_raw
            for clock in ("voltage_clock_raw", "adc_clock_raw"):
                require(0 <= integer(row[clock], clock) <= TICK_MASK, f"{artifact}: invalid ADC card timestamp")
            voltage = finite(row["voltage_v"], artifact)
            count = integer(row["adc_raw"], artifact)
            voltage_limit = SOFT_SPRING_SAFETY_V if step_key else ADC_SATURATION_V
            require(abs(voltage) < voltage_limit and -32768 <= count <= 32767,
                    f"{artifact}: ADC saturated, reached the safety bound or had invalid counts")
            voltages.append(voltage)
            counts.append(count)
        require(bool(voltages) and len(voltages) == self.meta_int(prefix + "adc_samples"),
                f"{artifact}: ADC sample count mismatch")
        watch = {name: summary(column) for name, column in values.items()}
        encoder = watch["encoder_position_raw"]
        return {"watch_frames": frames, "watch_span_ns": span_ns, "watch_discontinuities": 0,
                "watch": watch, "adc": {"samples": len(voltages), "voltage_v": summary(voltages),
                                       "adc_count": summary(counts)},
                "encoder_span_pulse": encoder["max"] - encoder["min"]}


def replay_probe(root, session):
    data = Session(root, session, "probe")
    captured = data.capture()
    require(captured["encoder_span_pulse"] <= 10, f"{session}: probe encoder span exceeds 10 pulse")
    captured.update(session_id=session, protocol=data.protocol, core_period_ns=TICK_NS, structure_ok=True,
                    input_sha256=data.hashes)
    captured["watch_ai_minus_adc_count_median"] = (captured["watch"]["ai_sdk"]["median"]
                                                    - captured["adc"]["adc_count"]["median"])
    return captured


def meter_number(value):
    reading = finite(value, "meter_g")
    require(-50 <= reading <= 2000, "meter_g: expected a reading in [-50, 2000] g")
    return reading


def meter_values(data, readings_csv, readings):
    if readings is not None:
        require(len(readings) == len(STEP_OFFSETS), "--readings requires seven values")
        return [meter_number(value) for value in readings], "command_line"
    if readings_csv:
        path = readings_csv.resolve()
        original = data.raw / f"{data.id}.meter_readings.csv"
        rows = list(csv_rows(data.read(path, checked=path == original), ("step_index", "meter_g"),
                             str(path), exact=False))
        require([integer(row["step_index"], str(path)) for row in rows] == list(range(1, 8)),
                "External readings CSV must have steps 1–7 in order")
        return [meter_number(row["meter_g"]) for row in rows], str(path)
    return None, "session_meter_readings"


def regression(xs, ys):
    require(len(xs) == len(ys) and len(xs) >= 2, "At least two paired observations are required")
    mean_x, mean_y = statistics.fmean(xs), statistics.fmean(ys)
    xx = math.fsum((x - mean_x) ** 2 for x in xs)
    require(xx > 0, "Cannot fit a calibration to a constant predictor")
    slope = math.fsum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / xx
    intercept = mean_y - slope * mean_x
    residuals = [y - (slope * x + intercept) for x, y in zip(xs, ys)]
    return slope, intercept, residuals


def rmse(errors):
    return math.sqrt(statistics.fmean(error ** 2 for error in errors))


def force_fit(xs, ys):
    slope, intercept, residuals = regression(xs, ys)
    leave_one_out = []
    for index, (x, y) in enumerate(zip(xs, ys)):
        k, b, _ = regression(xs[:index] + xs[index + 1:], ys[:index] + ys[index + 1:])
        leave_one_out.append(y - (k * x + b))
    metrics = {"slope": slope, "intercept": intercept, "rmse": rmse(residuals),
               "max_abs_residual": max(map(abs, residuals)), "loso_rmse": rmse(leave_one_out)}
    return {"gf": metrics, "N": {name: value * FORCE_N_PER_GF for name, value in metrics.items()},
            "residuals_gf": residuals, "loso_residuals_gf": leave_one_out}


def semantic_fit(xs, ys):
    slope, intercept, residuals = regression(xs, ys)
    return {"slope": slope, "intercept": intercept, "rmse_sdk": rmse(residuals),
            "max_abs_residual_sdk": max(map(abs, residuals))}


def get_step(data, row, index, spec):
    direction, target, nominal = spec
    require(integer(row["step_index"], "meter step index") == index and row["direction"] == direction
            and integer(row["target_pulse"], "meter target") == target
            and finite(row["nominal_force_g"], "nominal force") == nominal,
            f"Step {index}: meter table differs from the protocol")
    capture = data.capture(index)
    require(capture["encoder_span_pulse"] <= 10, f"Step {index}: stationary encoder span exceeds 10 pulse")
    encoder = capture["watch"]["encoder_position_raw"]
    require(target - 10 <= encoder["min"] <= encoder["max"] <= target + 10,
            f"Step {index}: Watch encoder left the target tolerance")
    ai = capture["watch"]["ai_sdk"]
    expected_summary = {
        "watch_frames": capture["watch_frames"], "watch_ai_median_sdk": ai["median"], "watch_ai_sd_sdk": ai["sd"],
        "adc_count_median": capture["adc"]["adc_count"]["median"], "adc_v_median": capture["adc"]["voltage_v"]["median"],
        "current_median_raw": capture["watch"]["current_feedback_raw"]["median"],
        "enc_pos_min_pulse": encoder["min"], "enc_pos_max_pulse": encoder["max"],
    }
    for name, expected in expected_summary.items():
        require(math.isclose(finite(row[name], name), expected, abs_tol=1e-8, rel_tol=1e-9),
                f"Step {index}: meter summary disagrees with raw data ({name})")
    return {"step_index": index, "direction": direction, "target_pulse": target, "nominal_force_g": nominal,
            **expected_summary, **capture}


def replay_calibration(root, session, readings_csv=None, readings=None):
    data = Session(root, session, "staircase")
    path = data.raw / f"{session}.meter_readings.csv"
    rows = list(csv_rows(data.read(path, checked=True), METER_FIELDS, path.name))
    point_table = steps_for(data.protocol)
    require(len(rows) == len(point_table), f"{session}: expected seven meter rows")
    data.read(data.raw / f"{session}.monitor.csv", checked=True)
    values, source = meter_values(data, readings_csv, readings)
    if values is None:
        require(data.meta.get("meter_readings_status") == "recorded",
                "Meter readings pending. Supply --readings or --readings-csv.")
        values = [meter_number(row["meter_g"]) for row in rows]
    steps = [get_step(data, row, index, spec) for index, (row, spec) in enumerate(zip(rows, point_table), 1)]
    for step, value in zip(steps, values):
        step["meter_g"] = value

    ai = [step["watch_ai_median_sdk"] for step in steps]
    adc_count = [step["adc_count_median"] for step in steps]
    adc_v = [step["adc_v_median"] for step in steps]
    identity_deltas = [sdk - count for sdk, count in zip(ai, adc_count)]
    identity_max = max(map(abs, identity_deltas))
    semantics = {
        "watch_ai_vs_adc_count": semantic_fit(adc_count, ai),
        "watch_ai_vs_adc_voltage": semantic_fit(adc_v, ai),
        "identity_delta_sdk_minus_count": identity_deltas, "identity_rmse_sdk": rmse(identity_deltas),
        "identity_max_abs_sdk": identity_max,
        "identity_at_all_seven_medians": identity_max == 0,
        "compatible_with_identity_within_one_count": identity_max <= 1,
        "scope": "Comparison of stationary window medians from the two interfaces.",
    }
    fits = {
        signal: {"all_7": force_fit(xs, values), "ascending_5_including_start": force_fit(xs[:5], values[:5])}
        for signal, xs in (("ai_sdk", ai), ("adc_v", adc_v))
    }
    sdk_fit = fits["ai_sdk"]["all_7"]
    v_fit = fits["adc_v"]["all_7"]
    sdk_residuals = sdk_fit["residuals_gf"]
    v_residuals = v_fit["residuals_gf"]
    hysteresis = {"meter_g": values[5] - values[2], "ai_sdk": ai[5] - ai[2],
                  "residual_ai_gf": sdk_residuals[5] - sdk_residuals[2],
                  "residual_adc_v_gf": v_residuals[5] - v_residuals[2]}
    zero_drift = {"meter_g": values[6] - values[0], "ai_sdk": ai[6] - ai[0], "adc_v": adc_v[6] - adc_v[0]}
    zero_noise = {}
    for index in (0, 6):
        ai_sd = steps[index]["watch_ai_sd_sdk"]
        gf = ai_sd * abs(sdk_fit["gf"]["slope"])
        zero_noise[f"step{index + 1:02}"] = {"ai_sd_sdk": ai_sd, "force_sd_gf": gf,
                                             "force_sd_N": gf * FORCE_N_PER_GF}

    target_gf = 3.0 / FORCE_N_PER_GF
    extrapolation = {"target_N": 3.0, "target_gf": target_gf,
                     "observed_meter_range_g": [min(values), max(values)],
                     "outside_observed_meter_range": not min(values) <= target_gf <= max(values)}
    for label, fit, full_scale in (("ai_sdk", sdk_fit, 32767), ("adc_v", v_fit, 10)):
        k, b = fit["gf"]["slope"], fit["gf"]["intercept"]
        require(k != 0, f"Cannot project 3.0 N from zero force slope ({label})")
        projected = (target_gf - b) / k
        extrapolation[label] = {"value": projected, "full_scale_magnitude": full_scale,
                                "full_scale_fraction": abs(projected) / full_scale}

    return {"session_id": session, "protocol": data.protocol, "contact_pulse": CONTACT_PULSE[data.protocol], "core_period_ns": TICK_NS,
            "structure_ok": True, "meter_readings_source": source, "force_N_per_gf": FORCE_N_PER_GF,
            "steps": steps, "channel_semantics": semantics, "fits": fits, "hysteresis_step06_minus_step03": hysteresis,
            "zero_drift_step07_minus_step01": zero_drift, "zero_force_noise": zero_noise,
            "range_3N": extrapolation, "input_sha256": data.hashes}


def calibration_markdown(report):
    lines = [f"# {report['session_id']} 阶梯 AI 标定", "",
             f"协议 {report['protocol']}。七档原始数据结构验收通过。仪表读数来源为 {report['meter_readings_source']}。",
             "", "| 档位 | 方向 | 位置 (pulse) | 仪表 (g) | Watch AI (SDK) | ADC (count) | ADC (V) |",
             "|---:|---|---:|---:|---:|---:|---:|"]
    for step in report["steps"]:
        lines.append(f"| {step['step_index']} | {step['direction']} | {step['target_pulse']} | {step['meter_g']:.6g} "
                     f"| {step['watch_ai_median_sdk']:.6g} | {step['adc_count_median']:.6g} | {step['adc_v_median']:.6g} |")

    lines.extend(["", "## 力标定与留一档预测", "",
                  "| 输入 | 拟合档位 | 斜率 (gf/输入) | 截距 (gf) | RMSE (gf / N) | 最大残差 (gf / N) | 留一档 RMSE (gf / N) |",
                  "|---|---|---:|---:|---:|---:|---:|"])
    for signal, fits in report["fits"].items():
        for cohort, fit in fits.items():
            gf, newtons = fit["gf"], fit["N"]
            label = "全部 7 档" if cohort == "all_7" else "上行 5 档（含起点）"
            pair = " | ".join(f"{gf[key]:.6g} / {newtons[key]:.6g}"
                              for key in ("rmse", "max_abs_residual", "loso_rmse"))
            lines.append(f"| {signal} | {label} | {gf['slope']:.6g} | {gf['intercept']:.6g} | {pair} |")

    sem = report["channel_semantics"]
    lines.extend(["", "## Watch AI 量纲", ""])
    for key, label in (("watch_ai_vs_adc_count", "ADC count"), ("watch_ai_vs_adc_voltage", "ADC V")):
        fit = sem[key]
        lines.append(f"- Watch AI = {fit['slope']:.6g} × {label} + ({fit['intercept']:.6g})，"
                     f"RMSE {fit['rmse_sdk']:.6g} SDK。")
    lines.append(f"- 七档中位数与计数的最大绝对差为 {sem['identity_max_abs_sdk']:.6g} SDK。"
                 f"各档中位数均落在 1 count 容差内：{'是' if sem['compatible_with_identity_within_one_count'] else '否'}。")

    hyst = report["hysteresis_step06_minus_step03"]
    zero = report["zero_drift_step07_minus_step01"]
    lines.extend(["", "## 滞回、回零与静止噪声", "",
                  f"- 档 6 减档 3（{report['steps'][2]['target_pulse']:,} pulse）的仪表差为 {hyst['meter_g']:.6g} g，"
                  f"AI 差为 {hyst['ai_sdk']:.6g} SDK，全档力拟合残差差为 {hyst['residual_ai_gf']:.6g} gf（AI）"
                  f"及 {hyst['residual_adc_v_gf']:.6g} gf（电压）。",
                  f"- 档 7 减档 1（{report['steps'][0]['target_pulse']:,} pulse）的仪表差为 {zero['meter_g']:.6g} g，"
                  f"AI 差为 {zero['ai_sdk']:.6g} SDK，电压差为 {zero['adc_v']:.6g} V。"])
    for key, noise in report["zero_force_noise"].items():
        lines.append(f"- 档 {int(key[-2:])} 静止力等效 SD 为 {noise['force_sd_gf']:.6g} gf / "
                     f"{noise['force_sd_N']:.6g} N。")
    headroom = report["range_3N"]
    lines.extend(["", "## 3.0 N 量程估算", "",
                  f"3.0 N 对应 {headroom['target_gf']:.2f} gf。"
                  + ("该估算超出本会话仪表覆盖范围。" if headroom["outside_observed_meter_range"] else "")])
    for label, unit in (("ai_sdk", "SDK"), ("adc_v", "V")):
        result = headroom[label]
        lines.append(f"- {label} 估计为 {result['value']:.6g} {unit}，"
                     f"占 ±{result['full_scale_magnitude']} 满量程的 {result['full_scale_fraction']:.2%}。")
    lines.extend(["", "## 输入文件 SHA-256", ""])
    lines.extend(f"- {path} — {digest}" for path, digest in sorted(report["input_sha256"].items()))
    return "\n".join(lines) + "\n"


def verify_weights(root, calibration, sessions, weights):
    require(len(sessions) == len(weights) and len(set(sessions)) == len(sessions),
            "Provide one weight per distinct probe session")
    raw_calibration = calibration.read_bytes()
    model = json.loads(raw_calibration)
    require(model.get("protocol") in CONTACT_PULSE and model.get("structure_ok") is True,
            "Calibration protocol or structure status invalid")
    fit = model["fits"]["ai_sdk"]["all_7"]["gf"]
    slope, intercept = finite(fit["slope"], "calibration slope"), finite(fit["intercept"], "calibration intercept")
    points = []
    for session, weight in zip(sessions, weights):
        reference = finite(weight, "reference weight")
        require(reference >= 0, "Reference weights must be nonnegative")
        probe = replay_probe(root, session)
        ai = probe["watch"]["ai_sdk"]["median"]
        estimate = slope * ai + intercept
        points.append({"session_id": session, "probe_protocol": probe["protocol"], "reference_g": reference, "ai_sdk_median": ai,
                       "estimated_gf": estimate, "error_gf": estimate - reference,
                       "error_N": (estimate - reference) * FORCE_N_PER_GF, "input_sha256": probe["input_sha256"]})
    maximum = max(abs(point["error_gf"]) for point in points)
    return {"protocol": model["protocol"], "calibration_sha256": hashlib.sha256(raw_calibration).hexdigest(),
            "points": points, "max_abs_error_gf": maximum, "max_abs_error_N": maximum * FORCE_N_PER_GF}


def emit_json(report, output):
    content = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if output is None:
        print(content, end="")
    else:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(content, encoding="utf-8")
        print(output)


def fixture_capture(root, session, *, step=None, target=14330, ai=0, inject_gap=False):
    step_key = f"step{step:02}" if step else ""
    prefix = step_key + "." if step else ""
    name = session + "_" + step_key if step else session
    duration_ms = 2500 if step else 2000
    frames = duration_ms * 20
    first = TICK_MASK - 50
    volts = ai * 10 / 32768
    raw = root / "data" / "raw"

    def write(suffix, fields, rows):
        path = raw / f"{name}.{suffix}.csv"
        with path.open("w", encoding="utf-8", newline="") as output:
            writer = csv.writer(output)
            writer.writerow(fields)
            writer.writerows(rows)
        return f"sha256.{path.name}={hashlib.sha256(path.read_bytes()).hexdigest()}"

    def watch_rows():
        for index in range(frames):
            tick = (first + index + int(inject_gap and index >= 2)) & TICK_MASK
            if index % 2 and tick >= 1 << 31:
                tick -= 1 << 32
            yield index, tick, target, -450, target, 0, ai + (0, -1, 1, 0)[index % 4]

    metadata = {
        "watch_frames": frames, "watch_discontinuities": 0, "watch_span_ns": (frames - 1) * TICK_NS,
        "watch_before.clock_tick": first - 1, "watch_after.clock_tick": (first + frames + 1) & TICK_MASK,
        "adc_samples": duration_ms // 10,
    }
    for label in ("stopped", "after_read"):
        metadata.update({label + ".head": frames, label + ".time": frames, label + ".run": 0,
                         label + ".var_count": 6})
    batch_time = duration_ms * 1000 + 5000
    hashes = [
        write("watch", WATCH_FIELDS, watch_rows()),
        write("adc", ADC_FIELDS,
              ((i, t, t + 2, t + 3, t + 5, volts, ai, i * 10, i * 10, 0, 0)
               for i, t in enumerate(range(0, duration_ms * 1000, 10_000)))),
        write("batches", BATCH_FIELDS,
              ((i, code, batch_time + 2 * i, batch_time + 2 * i + 1, frames, 0, "unavailable")
               for i, code in enumerate(CHANNEL_CODES, 1))),
    ]
    return frames, volts, [f"{prefix}{key}={value}" for key, value in metadata.items()] + hashes


def fixture_manifest(root, session, mode, lines):
    duration = 2500 if mode == "staircase" else 2000
    header = (f"session_id={session}", f"protocol={PROTOCOL}", f"contact_pulse={CONTACT_PULSE[PROTOCOL]}", f"mode={mode}", "core_period_ns=50000",
              f"watch_duration_ms={duration}", "GTN_Close.rc=0", "outcome=complete")
    path = root / "manifest" / f"{session}.txt"
    path.write_text("\n".join([*header, *lines]) + "\n", encoding="utf-8")


def self_test(root):
    require(tuple(step[1] for step in steps_for(PROTOCOL)) == (14330, 15600, 17100, 18600, 20100, 17100, 14330),
            "Revised point table does not match the new contact coordinate")
    require(tuple(step[1] for step in steps_for(LEGACY_PROTOCOL)) == (15400, 16670, 18170, 19670, 21170, 18170, 15400),
            "Legacy point table changed")
    test_root = root / "tmp_selftest"
    test_root.mkdir()  # Own this directory exclusively and preserve any existing contents.
    try:
        with tempfile.TemporaryDirectory(dir=test_root) as temporary:
            test = Path(temporary)
            raw = test / "data" / "raw"
            raw.mkdir(parents=True)
            (test / "manifest").mkdir()
            for session, ai, gap in (("weight20", 990, False), ("weight50", 2490, False), ("gap", 0, True)):
                _, _, headers = fixture_capture(test, session, ai=ai, inject_gap=gap)
                fixture_manifest(test, session, "probe", headers)

            session = "staircase"
            headers, meter_rows = [], []
            sdk_medians = (-10, 1190, 2990, 4790, 6590, 2940, -5)
            readings = (0.0, 24.0, 60.0, 96.0, 132.0, 60.5, -0.3)
            for index, ((direction, target, nominal), ai, meter) in enumerate(zip(steps_for(PROTOCOL), sdk_medians, readings), 1):
                frames, volts, metadata = fixture_capture(test, session, step=index, target=target, ai=ai)
                headers.extend(metadata)
                meter_rows.append((index, direction, target, nominal, frames, ai, math.sqrt(0.5), ai,
                                   volts, -450, target, target, meter))
            meter_path = raw / f"{session}.meter_readings.csv"
            with meter_path.open("w", encoding="utf-8", newline="") as output:
                writer = csv.writer(output)
                writer.writerow(METER_FIELDS)
                writer.writerows(meter_rows)
            monitor = raw / f"{session}.monitor.csv"
            monitor.write_text("phase,host_us\nreturned,50000000\n", encoding="utf-8")
            for path in (meter_path, monitor):
                headers.append(f"sha256.{path.name}={hashlib.sha256(path.read_bytes()).hexdigest()}")
            fixture_manifest(test, session, "staircase", [*headers, "meter_readings_status=recorded"])

            probe_path = test / "probe.json"
            require(main(["probe", "weight20", "--output", str(probe_path)], test) == 0, "Probe CLI failed")
            probe = json.loads(probe_path.read_bytes())
            require(probe["watch_frames"] == 40_000 and probe["watch"]["ai_sdk"]["median"] == 990
                    and probe["watch_discontinuities"] == 0 and len(probe["watch"]) == 6
                    and len(probe["input_sha256"]) == 4, "Probe results incorrect")

            require(main(["calibrate", session], test) == 0, "Calibration CLI failed")
            calibration = test / "results" / f"{session}.ai_calibration.json"
            report = json.loads(calibration.read_bytes())
            require(calibration.with_suffix(".md").is_file() and len(report["input_sha256"]) == 24,
                    "Calibration Markdown or input evidence missing")
            ascending = report["fits"]["ai_sdk"]["ascending_5_including_start"]["gf"]
            require(math.isclose(ascending["slope"], 0.02) and math.isclose(ascending["intercept"], 0.2)
                    and ascending["loso_rmse"] < 1e-10, "Known linear regression failed")
            require(report["channel_semantics"]["identity_at_all_seven_medians"]
                    and report["hysteresis_step06_minus_step03"]["meter_g"] == 0.5
                    and report["zero_drift_step07_minus_step01"]["meter_g"] == -0.3
                    and report["zero_force_noise"]["step01"]["force_sd_N"] > 0
                    and report["range_3N"]["outside_observed_meter_range"], "Calibration quality metrics incorrect")

            data = Session(test, session, "staircase")
            external = test / "external_readings.csv"
            external.write_text("step_index,meter_g\n" + "".join(f"{i},{v}\n" for i, v in enumerate(readings, 1)),
                                encoding="utf-8")
            require(meter_values(data, external, None)[0] == list(readings), "External readings CSV failed")
            require(meter_values(data, external, list(range(7))) == (list(range(7)), "command_line"),
                    "Command line must take precedence over the readings CSV")

            weights_path = test / "verify.json"
            args = ["verify-weights", "--calibration", str(calibration), "--sessions", "weight20", "weight50",
                    "--weights-g", "20", "50", "--output", str(weights_path)]
            require(main(args, test) == 0, "Weight verification CLI failed")
            weights = json.loads(weights_path.read_bytes())
            require(len(weights["points"]) == 2 and weights["max_abs_error_gf"] < 0.5, "Weight verification incorrect")

            failed_path = test / "failed.json"
            require(main(["probe", "gap", "--output", str(failed_path)], test) == 1, "Continuity fault was accepted")
            failure = json.loads(failed_path.read_bytes())
            require(not failure["structure_ok"] and "Watch tick discontinuity" in failure["error"],
                    "Continuity fault was not identified")
            batch = raw / "weight20.batches.csv"
            with batch.open("ab") as stream:
                stream.write(b"\n")
            try:
                replay_probe(test, "weight20")
            except ValueError as error:
                require("SHA-256" in str(error), "Modified bytes did not trigger SHA-256 rejection")
            else:
                raise ValueError("Modified raw file was accepted")
    finally:
        test_root.rmdir()
    print("P4-0 offline self-test passed: probe, calibration, weight verification, continuity and SHA-256 rejection.")


def main(argv=None, root=ROOT):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true", help="run synthetic offline replay tests")
    commands = parser.add_subparsers(dest="command")
    probe = commands.add_parser("probe")
    probe.add_argument("session")
    probe.add_argument("--output", type=Path)
    calibrate = commands.add_parser("calibrate")
    calibrate.add_argument("session")
    calibrate.add_argument("--readings-csv", type=Path)
    calibrate.add_argument("--readings", nargs=7, type=float)
    calibrate.add_argument("--output-prefix", type=Path)
    weights = commands.add_parser("verify-weights")
    weights.add_argument("--calibration", type=Path, required=True)
    weights.add_argument("--sessions", nargs="+", required=True)
    weights.add_argument("--weights-g", nargs="+", type=float, required=True)
    weights.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if args.self_test and args.command:
        parser.error("--self-test must be used on its own")
    if not args.self_test and not args.command:
        parser.error("choose an offline command or --self-test")

    try:
        if args.self_test:
            self_test(root)
        elif args.command == "probe":
            try:
                report = replay_probe(root, args.session)
            except (OSError, ValueError, csv.Error) as error:
                emit_json({"session_id": args.session, "structure_ok": False, "error": str(error)}, args.output)
                return 1
            emit_json(report, args.output)
        elif args.command == "calibrate":
            report = replay_calibration(root, args.session, args.readings_csv, args.readings)
            prefix = args.output_prefix or root / "results" / args.session
            json_path = Path(f"{prefix}.ai_calibration.json")
            md_path = Path(f"{prefix}.ai_calibration.md")
            emit_json(report, json_path)
            md_path.write_text(calibration_markdown(report), encoding="utf-8")
            print(md_path)
        elif args.command == "verify-weights":
            emit_json(verify_weights(root, args.calibration, args.sessions, args.weights_g), args.output)
    except (OSError, ValueError, KeyError, TypeError, csv.Error) as error:
        print(f"P4-0 replay: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
