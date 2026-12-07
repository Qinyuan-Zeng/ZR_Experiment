"""Replay Z-P4-0-TIMING-01 Watch captures without the controller SDK."""

import argparse
from collections import Counter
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
PROTOCOL = "Z-P4-0-TIMING-01"
PERIOD_NS = 50_000
DT_MS = PERIOD_NS / 1_000_000
TICK_MASK = (1 << 32) - 1
CAPACITY = 200_000
AI_GF_PER_SDK = 0.0297521
SPEEDS = (10, 10, 10, 5, 5)
ACCELERATION = 400
MIN_LAG, MAX_LAG = -200, 2000
MAX_TAU = 1000  # 50 ms. Report a constrained solution when a search bound is reached.
CHANNEL_CODES = (1201, 30000, 61201, 6000, 6001, 33000)
WATCH_FIELDS = ("frame", "card_tick_sdk", "encoder_position_raw", "current_feedback_raw",
                "planner_position_watch", "planner_velocity_watch", "ai_sdk")
BATCH_FIELDS = ("column", "channel_code", "host_read_begin_us", "host_read_end_us", "frames", "rc", "overflow")
EVENT_FIELDS = ("event", "card_clock_ms", "card_tick", "host_us")
EVENT_ORDER = (
    "pre_hold_begin", "pre_hold_end", "press_before", "press_after", "press_settled",
    "top_hold_begin", "top_hold_end", "release_before", "release_after", "release_settled",
    "bottom_hold_begin", "bottom_hold_end",
)
HOLD_TAILS = (("pre_hold", 300), ("top_hold", 400), ("bottom_hold", 400))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def number(value, label):
    try:
        parsed = float(value)
    except (ValueError, TypeError) as error:
        raise ValueError(f"{label}: invalid number {value!r}") from error
    require(math.isfinite(parsed), f"{label}: nonfinite number")
    return parsed


def integer(value, label):
    parsed = number(value, label)
    require(parsed.is_integer(), f"{label}: expected integer")
    return int(parsed)


def unsigned_tick(value, label):
    parsed = integer(value, label)
    require(0 <= parsed <= TICK_MASK, f"{label}: invalid unsigned 32-bit tick")
    return parsed


def sha256(content):
    return hashlib.sha256(content).hexdigest()


def rows(content, fields, label):
    reader = csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""), strict=True)
    require(tuple(next(reader, ())) == fields, f"{label}: invalid CSV header")
    for row in reader:
        require(len(row) == len(fields), f"{label}: wrong CSV width at line {reader.line_num}")
        yield row


class Session:
    def __init__(self, root, name):
        require(re.fullmatch(r"[A-Za-z0-9_-]+", name), f"Invalid session ID: {name!r}")
        self.root, self.name = root, name
        self.raw = root / "data" / "raw"
        self.hashes = {}
        manifest = root / "manifest" / f"{name}.txt"
        self.metadata = {}
        for line in self.read(manifest).decode("utf-8-sig").splitlines():
            key, delimiter, value = line.partition("=")
            if delimiter:
                self.metadata[key] = value.strip()
        require(self.metadata.get("session_id") == name and self.metadata.get("protocol") == PROTOCOL
                and self.metadata.get("mode") == "timing", f"{name}: manifest session, protocol or mode mismatch")
        require(self.metadata.get("outcome") == "complete" and self.metadata.get("GTN_Close.rc") == "0",
                f"{name}: capture or controller cleanup incomplete")
        for key, expected in (("core_period_ns", PERIOD_NS), ("cycle_count", len(SPEEDS)),
                              ("unloaded_pulse", 14330), ("preload_low_pulse", 16000), ("preload_high_pulse", 20000),
                              ("watch_read_capacity", CAPACITY), ("watch_interval", 0)):
            require(self.meta_int(key) == expected, f"{name}: {key} differs from protocol")
        self.read(self.raw / f"{self.name}.monitor.csv", checked=True)

    def read(self, path, *, checked=False):
        content = path.read_bytes()
        digest = sha256(content)
        if checked:
            expected = self.metadata.get(f"sha256.{path.name}", "")
            require(re.fullmatch(r"[0-9a-fA-F]{64}", expected) and digest == expected.lower(),
                    f"{path.name}: SHA-256 missing or mismatched")
        self.hashes[path.relative_to(self.root).as_posix()] = digest
        return content

    def meta_int(self, key):
        return integer(self.metadata.get(key), f"{self.name}: {key}")

    def cycle(self, index, speed):
        key = f"cycle{index:02}"
        artifact = f"{self.name}_{key}"

        def meta(field):
            return self.meta_int(f"{key}.{field}")

        def raw_rows(suffix, fields):
            path = self.raw / f"{artifact}.{suffix}.csv"
            return rows(self.read(path, checked=True), fields, path.name)

        require(meta("speed_mm_s") == speed and meta("acceleration_mm_s2") == ACCELERATION,
                f"{artifact}: cycle motion parameters differ from protocol")
        count = meta("watch_frames")
        before, after = meta("watch_before.clock_tick"), meta("watch_after.clock_tick")
        bracket = (after - before) & TICK_MASK
        require(2 <= count < CAPACITY and 0 <= before <= TICK_MASK and 0 <= after <= TICK_MASK
                and bracket < (1 << 31), f"{artifact}: invalid frame count or clock bracket")
        for stage in ("stopped", "after_read"):
            require(meta(f"{stage}.run") == 0 and meta(f"{stage}.var_count") == 6 and meta(f"{stage}.time") == count,
                    f"{artifact}: invalid Watch buffer state ({stage})")
        require(meta("stopped.head") == meta("after_read.head"), f"{artifact}: Watch buffer head changed")
        require(meta("watch_discontinuities") == 0 and meta("watch_span_ns") == (count - 1) * PERIOD_NS,
                f"{artifact}: nonzero discontinuities or Watch span mismatch in manifest")

        encoder, current, ai = [], [], []
        first, previous = None, None
        for frame, row in enumerate(raw_rows("watch", WATCH_FIELDS)):
            require(integer(row[0], "Watch frame") == frame, f"{artifact}: frame index mismatch at {frame}")
            raw_tick = integer(row[1], "Watch tick")
            require(-(1 << 31) <= raw_tick <= TICK_MASK, f"{artifact}: invalid Watch tick at {frame}")
            tick = raw_tick & TICK_MASK
            if first is None:
                first = tick
            require(previous is None or ((tick - previous) & TICK_MASK) == 1,
                    f"{artifact}: Watch tick discontinuity at frame {frame}")
            require(((tick - before) & TICK_MASK) <= bracket, f"{artifact}: Watch tick outside bracket at {frame}")
            previous = tick
            encoder.append(number(row[2], "ENC_POS"))
            sample_current = integer(row[3], "ATL_TORQUE")
            require(-32768 <= sample_current <= 32767, f"{artifact}: invalid signed current at {frame}")
            current.append(sample_current)
            number(row[4], "PRF_POS")
            number(row[5], "PRF_VEL")
            ai.append(number(row[6], "AI"))
        require(len(encoder) == count, f"{artifact}: frame count disagrees with manifest")

        batches = list(raw_rows("batches", BATCH_FIELDS))
        require(len(batches) == len(CHANNEL_CODES), f"{artifact}: expected six successful batch reads")
        previous_end = 0
        for column, (code, row) in enumerate(zip(CHANNEL_CODES, batches), 1):
            values = [integer(value, "batch column") for value in row[:6]]
            actual_column, actual_code, begin, end, frames, rc = values
            require((actual_column, actual_code, frames, rc) == (column, code, count, 0)
                    and previous_end <= begin <= end and row[6] == "unavailable",
                    f"{artifact}: failed or out-of-order batch for Watch channel {code}")
            previous_end = end

        event_rows = list(raw_rows("events", EVENT_FIELDS))
        require(tuple(row[0] for row in event_rows) == EVENT_ORDER, f"{artifact}: phase events missing or out of order")
        events = {}
        previous_index, previous_host = -1, -1
        for name, ms, raw_tick, host in event_rows:
            tick = unsigned_tick(raw_tick, name)
            card_ms = unsigned_tick(ms, name)
            host_us = integer(host, name)
            frame = (tick - first) & TICK_MASK
            require(previous_index <= frame < count and previous_host <= host_us,
                    f"{artifact}: event {name} absent from Watch or out of order")
            require(tick == meta(f"{name}.clock_tick") and card_ms == meta(f"{name}.clock_ms"),
                    f"{artifact}: event {name} disagrees with manifest")
            previous_index, previous_host = frame, host_us
            events[name] = {"watch_frame": frame, "card_tick": tick, "card_clock_ms": card_ms, "host_us": host_us}
        return {"index": index, "speed_mm_s": speed, "acceleration_mm_s2": ACCELERATION, "frames": count,
                "watch_span_ms": (count - 1) * DT_MS, "first_tick": first, "events": events}, (encoder, current, ai)


def frames(milliseconds):
    return round(milliseconds / DT_MS)


def rmse(observed, predicted):
    return math.sqrt(statistics.fmean((a - b) ** 2 for a, b in zip(observed, predicted)))


def fft(values, inverse=False):
    """In-place radix-2 transform for the exact native-grid lag search."""
    size = len(values)
    position = 0
    for i in range(1, size):
        bit = size >> 1
        while position & bit:
            position ^= bit
            bit >>= 1
        position ^= bit
        if i < position:
            values[i], values[position] = values[position], values[i]
    width = 2
    sign = 1 if inverse else -1
    while width <= size:
        half = width // 2
        angles = (sign * math.tau * i / width for i in range(half))
        factors = [complex(math.cos(a), math.sin(a)) for a in angles]
        for base in range(0, size, width):
            for i, factor in enumerate(factors, base):
                even = values[i]
                odd = values[i + half] * factor
                values[i] = even + odd
                values[i + half] = even - odd
        width *= 2
    if inverse:
        for i in range(size):
            values[i] /= size


def pure_delay(x, y):
    # Use the same encoder indices at every lag and allow both signals to
    # settle within the prescribed window. FFT correlation evaluates every lag.
    start = -MIN_LAG
    reference = x[start:len(x) - MAX_LAG]
    require(len(reference) >= 2, "Analysis window too short for the native lag range")
    count = len(reference)
    size = 1 << (count + len(y) - 2).bit_length()
    a = list(reversed(reference)) + [0.0] * (size - count)
    b = list(y) + [0.0] * (size - len(y))
    fft(a)
    fft(b)
    product = [first * second for first, second in zip(a, b)]
    fft(product, inverse=True)
    cumulative = [0.0]
    for value in y:
        cumulative.append(cumulative[-1] + value * value)

    def score(lag):
        first = start + lag
        end = first + count
        # The encoder sum of squares is identical for every lag.
        return cumulative[end] - cumulative[first] - 2 * product[end - 1].real

    best = min(range(MIN_LAG, MAX_LAG + 1), key=score)
    before = rmse(y[start:start + count], reference)
    after = rmse(y[start + best:start + best + count], reference)
    return {"lag_frames": best, "delay_ms": best * DT_MS, "rmse_before_normalized": before,
            "rmse_after_normalized": after, "search_bound_reached": best in (MIN_LAG, MAX_LAG)}


def half_crossing(signal):
    for i, (before, after) in enumerate(zip(signal, signal[1:])):
        if before < 0.5 <= after:
            return i + (0.5 - before) / (after - before)
    raise ValueError("Normalized ramp has no rising 50% crossing")


def percentile(values, fraction):
    ordered = sorted(values)
    index = (len(ordered) - 1) * fraction
    lower, upper = math.floor(index), math.ceil(index)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (index - lower)


def interval_stats(values):
    if not values:
        return None
    return {"median_frames": statistics.median(values), "p90_frames": percentile(values, 0.9),
            "max_frames": max(values),
            "histogram_frames": {str(key): val for key, val in sorted(Counter(values).items())}}


def refresh_diagnosis(raw_ai, region, frame_offset):
    first, end = region
    changes = [i for i in range(first + 1, end) if raw_ai[i] != raw_ai[i - 1]]
    gaps = [b - a for a, b in zip(changes, changes[1:])]
    # Interior runs are bounded by two observed changes. Keep censored
    # first and last runs out of the cycle-length estimate.
    stats = interval_stats(gaps)
    phase = period = None
    phase_fraction = cadence_fraction = 0.0
    if stats and len(gaps) >= 10:
        candidate, occurrences = Counter(gaps).most_common(1)[0]
        cadence_fraction = occurrences / len(gaps)
        residues = Counter((i + frame_offset) % candidate for i in changes)
        offset, support = residues.most_common(1)[0]
        phase_fraction = support / len(changes)
        if candidate >= 2 and cadence_fraction >= 0.8 and phase_fraction >= 0.8:
            period, phase = candidate, offset
    return {"ramp_frames": end - first, "nonzero_changes": len(changes),
            "identical_value_run_lengths": stats, "nonzero_change_intervals": stats,
            "dominant_interval_fraction": cadence_fraction, "common_phase_fraction": phase_fraction,
            "period_frames": period, "phase_frame_modulo_period": phase,
            "period_ms": period * DT_MS if period else None,
            "status": "regular_step_hold_detected" if period else "no_regular_step_hold_resolved"}


def filtered_template(x, tau_frames, pad):
    baseline = x[0]
    model = [baseline] * pad
    if not tau_frames:
        return model + x
    alpha = 1 / (1 + tau_frames)
    previous = baseline
    for value in x:
        previous += alpha * (value - previous)
        model.append(previous)
    return model


def delay_lpf(x, y, refresh, frame_offset, pure):
    period = refresh["period_frames"] or 1
    phase = refresh["phase_frame_modulo_period"] or 0
    pad = MAX_LAG + period
    # When the cadence is visible, compare against a filtered template passed
    # through the measured sample-and-hold. Keep the pure lag metric on raw AI.
    indices = [pad + i - ((frame_offset + i - phase) % period) for i in range(len(x))]
    # Use the pure-delay comparison support for all models and improvement.
    start, end = -MIN_LAG, len(x) - MAX_LAG

    def grid(taus, lags, stride):
        targets = list(zip(indices[start:end:stride], y[start:end:stride]))
        best = (math.inf, 0, 0)
        for tau in taus:
            template = filtered_template(x, tau, pad)
            for lag in lags:
                sse = sum((template[i - lag] - observed) ** 2 for i, observed in targets)
                best = min(best, (sse, lag, tau))
        return best

    _, center_lag, center_tau = grid(range(0, MAX_TAU + 1, 20), range(0, MAX_LAG + 1, 20), 20)
    fine_lags = range(max(0, center_lag - 20), min(MAX_LAG, center_lag + 20) + 1, 2)
    fine_taus = range(max(0, center_tau - 20), min(MAX_TAU, center_tau + 20) + 1, 2)
    sse, lag, tau = grid(fine_taus, fine_lags, 1)
    error = math.sqrt(sse / (end - start))
    pure_error = pure["rmse_after_normalized"]
    return {"dead_time_ms": lag * DT_MS, "lpf_tau_ms": tau * DT_MS,
            "dead_time_plus_tau_ms": (lag + tau) * DT_MS, "rmse_normalized": error,
            "rmse_improvement_normalized": pure_error - error,
            "rmse_improvement_fraction": (pure_error - error) / pure_error if pure_error else None,
            "modeled_refresh_period_frames": period if period > 1 else None,
            "upper_search_bound_reached": lag == MAX_LAG or tau == MAX_TAU}


def ramp_fit(signal, start, end):
    # Fit the middle of the constant-speed ramp using independently measured
    # plateaus to fix the normalization and make the relative crossing identifiable.
    mean_i = (start + end - 1) / 2
    values = signal[start:end]
    mean_y = statistics.fmean(values)
    slope = sum((i - mean_i) * (value - mean_y) for i, value in enumerate(values, start))
    slope /= sum((i - mean_i) ** 2 for i in range(start, end))
    crossing = mean_i + (0.5 - mean_y) / slope if slope > 0 else None
    if crossing is not None and not start <= crossing < end:
        crossing = None
    error = rmse(values, (mean_y + slope * (i - mean_i) for i in range(start, end)))
    return {"slope_normalized_per_ms": slope / DT_MS, "rmse_normalized": error,
            "half_crossing_frame": crossing}


def current_comparison(x, y, current, current_ends, region):
    low, high = current_ends
    if low == high:
        return {"status": "stationary_current_levels_equal"}
    start, end = region
    normalized_current = [(value - low) / (high - low) for value in current]
    fits = {name: ramp_fit(values, start, end)
            for name, values in (("encoder", x), ("ai", y), ("current", normalized_current))}
    crossings = {name: fit["half_crossing_frame"] for name, fit in fits.items()}
    if any(crossing is None for crossing in crossings.values()):
        return {"status": "crossing_not_identifiable_in_ramp", "fits": fits}
    return {"status": "estimated_from_stationary_endpoints_and_ramp_lines", "fits": fits,
            "current_minus_encoder_ms": (crossings["current"] - crossings["encoder"]) * DT_MS,
            "ai_minus_current_ms": (crossings["ai"] - crossings["current"]) * DT_MS}


def analyze_cycle(cycle, signals):
    encoder, current, ai = signals
    events = {name: data["watch_frame"] for name, data in cycle["events"].items()}
    platforms = {}
    for (hold, tail_ms), target in zip(HOLD_TAILS, (16000, 20000, 16000)):
        first, end = events[f"{hold}_begin"], events[f"{hold}_end"]
        duration = 500 if hold == "pre_hold" else 1000
        require(end - first >= frames(duration) - 1, f"{hold}: hold shortened")
        start = end - frames(tail_ms)
        position, torque, ai_level = (statistics.median(values[start:end]) for values in signals)
        require(abs(position - target) <= 50, f"{hold}: encoder plateau is outside endpoint tolerance")
        platforms[hold] = {"start_frame": start, "end_frame_exclusive": end,
                           "encoder_pulse": position, "ai_sdk": ai_level, "current_raw": torque}
    phases = {}
    for direction, first, last in (("press", "pre_hold", "top_hold"), ("release", "top_hold", "bottom_hold")):
        start = events[f"{direction}_before"] - frames(20)
        end = events[f"{direction}_settled"] + frames(350) + 1
        require(events[f"{first}_begin"] <= start < events[f"{direction}_after"] < end <= events[f"{last}_end"],
                f"{direction}: capture lacks the full analysis window")
        before, after = platforms[first], platforms[last]
        excursion_x = after["encoder_pulse"] - before["encoder_pulse"]
        excursion_ai = after["ai_sdk"] - before["ai_sdk"]
        require(excursion_x * excursion_ai > 0 and (excursion_x > 0) == (direction == "press"),
                f"{direction}: invalid encoder or AI platform polarity")
        raw_ai = ai[start:end]
        # Endpoints map to 0 and 1 in both directions. Preserve measured
        # noise and overshoot outside the nominal normalized range.
        x = [(value - before["encoder_pulse"]) / excursion_x for value in encoder[start:end]]
        y = [(value - before["ai_sdk"]) / excursion_ai for value in raw_ai]
        central = [i for i, value in enumerate(x) if 0.2 <= value <= 0.8]
        require(len(central) >= 10, f"{direction}: missing middle of constant-speed ramp")
        region = central[0], central[-1] + 1
        refresh = refresh_diagnosis(raw_ai, region, start)
        pure = pure_delay(x, y)
        for stage in ("before", "after"):
            scale = abs(excursion_ai) * pure[f"rmse_{stage}_normalized"]
            pure[f"rmse_{stage}_sdk"] = scale
            pure[f"rmse_{stage}_gf"] = scale * AI_GF_PER_SDK

        enc_half, ai_half = half_crossing(x), half_crossing(y)
        phases[direction] = {
            "window_start_frame": start, "window_end_frame_exclusive": end,
            "central_ramp_watch_frames": [start + region[0], start + region[1]],
            "pure_delay_ms": pure["delay_ms"], "pure_delay": pure,
            "half_crossing_delay_ms": (ai_half - enc_half) * DT_MS,
            "encoder_half_watch_frame": start + enc_half, "ai_half_watch_frame": start + ai_half,
            "delay_lpf_model": delay_lpf(x, y, refresh, start, pure),
            "ai_refresh_diagnosis": refresh,
            "current_ramp_comparison": current_comparison(
                x, y, current[start:end], (before["current_raw"], after["current_raw"]), region),
        }
    cycle.update(platforms=platforms, phases=phases)
    return cycle


def metric_group(indexed_values):
    values = [value for _, value in indexed_values]
    residuals = []
    for i, (cycle, value) in enumerate(indexed_values):
        prediction = statistics.median(values[:i] + values[i + 1:])
        residuals.append({"cycle": cycle, "prediction": prediction, "residual": value - prediction})
    return {"count": len(values), "median": statistics.median(values), "min": min(values), "max": max(values),
            "range": max(values) - min(values), "leave_one_cycle_out_residuals": residuals}


def separate_delay(at_10, at_5):
    # t(v) = time_ms + displacement_pulse / velocity_mm_s
    # under the platform conversion of 1000 pulse/mm.
    difference = at_5 - at_10
    displacement = difference / (1 / 5 - 1 / 10)
    return {"delay_at_10_ms": at_10, "delay_at_5_ms": at_5, "5_minus_10_ms": difference,
            "time_component_ms": at_10 - displacement / 10, "spatial_component_pulse": displacement}


def aggregate(cycles):
    metrics = {
        "pure_delay_ms": lambda phase: phase["pure_delay_ms"],
        "half_crossing_delay_ms": lambda phase: phase["half_crossing_delay_ms"],
        "dead_time_ms": lambda phase: phase["delay_lpf_model"]["dead_time_ms"],
        "lpf_tau_ms": lambda phase: phase["delay_lpf_model"]["lpf_tau_ms"],
        "dead_time_plus_tau_ms": lambda phase: phase["delay_lpf_model"]["dead_time_plus_tau_ms"],
    }
    groups = {}
    for speed in (10, 5):
        for direction in ("press", "release"):
            samples = [(cycle["index"], cycle["phases"][direction]) for cycle in cycles if cycle["speed_mm_s"] == speed]
            groups[f"{speed}_{direction}"] = {
                key: metric_group([(index, value(phase)) for index, phase in samples]) for key, value in metrics.items()
            }
    decomposed = {}
    for direction in ("press", "release"):
        decomposed[direction] = {
            key: separate_delay(groups[f"10_{direction}"][key]["median"], groups[f"5_{direction}"][key]["median"])
            for key in ("pure_delay_ms", "half_crossing_delay_ms", "dead_time_ms", "dead_time_plus_tau_ms")
        }
    contrasts = {
        str(speed): {key: groups[f"{speed}_press"][key]["median"] - groups[f"{speed}_release"][key]["median"]
                     for key in metrics}
        for speed in (10, 5)
    }
    effective = {direction: decomposed[direction]["pure_delay_ms"]["time_component_ms"]
                 for direction in ("press", "release")}
    common = statistics.median(effective.values())
    discordant = abs(effective["press"] - effective["release"]) >= 1.0
    needs_compensation = max(map(abs, effective.values())) >= 1.0
    bounded = any(phase["pure_delay"]["search_bound_reached"]
                  for cycle in cycles for phase in cycle["phases"].values())

    def compensation(value):
        return {"delay_ms": value, "lag_frames_50us": round(value / DT_MS), "lag_grid_5ms": round(value / 5.0),
                "fractional_grid_5ms": value / 5.0}

    guidance = {
        "threshold_ms": 1.0, "common_time_ms": common, "by_direction_time_ms": effective,
        "direction_difference_at_least_1ms": discordant,
        "requires_hardware_compensation": needs_compensation if not bounded else None,
        "recommended_common_compensation": compensation(common) if needs_compensation and not discordant and not bounded else None,
        "direction_compensation": {direction: compensation(value) for direction, value in effective.items()
                                   if abs(value) >= 1.0 and not bounded},
        "inspect_instrument_filter": "L100-B F6-1" if needs_compensation or bounded else None,
        "status": ("search_bound_reached" if bounded else "direction_specific" if needs_compensation and discordant
                   else "common_compensation" if needs_compensation else "no_extra_compensation"),
        "basis": "Time intercept of the pure-delay fits across 10 and 5 mm/s, separately for each direction.",
    }
    return groups, decomposed, contrasts, guidance


def analyze(root, session):
    data = Session(root, session)
    cycles = []
    for index, speed in enumerate(SPEEDS, 1):
        cycle, signals = data.cycle(index, speed)
        cycles.append(analyze_cycle(cycle, signals))
    groups, decomposition, direction_deltas, recommendation = aggregate(cycles)
    return {
        "session_id": session, "protocol": PROTOCOL, "core_period_ns": PERIOD_NS, "structure_ok": True,
        "ai_gf_per_sdk": AI_GF_PER_SDK, "cycles": cycles, "groups": groups,
        "time_space_decomposition": decomposition, "press_minus_release_ms": direction_deltas,
        "engineering_recommendation": recommendation, "input_sha256": data.hashes,
    }


def fmt(value, digits=3):
    return "—" if value is None else f"{value:.{digits}f}"


def markdown(report):
    lines = [
        f"# {report['session_id']} 预压软弹簧动态对时", "",
        f"协议 {PROTOCOL}。5 趟连续六通道 Watch 结构验收通过，核周期 50 μs。",
        "正延时表示被比较信号晚于参考信号。AI 以 0.0297521 gf/SDK 换算残差。",
        "", "## 逐趟与方向", "",
        "| 趟次 | 速度 (mm/s) | 方向 | 帧数 | 纯延时 (ms) | 半幅 (ms) | 死区 (ms) | τ (ms) | 归一化 RMSE 原始 → 纯延时 → 低通 |",
        "|---:|---:|---|---:|---:|---:|---:|---:|---:|",
    ]
    diagnostics, current = [], []
    for cycle in report["cycles"]:
        for name, phase in cycle["phases"].items():
            pure = phase["pure_delay"]
            model = phase["delay_lpf_model"]
            direction = "压缩" if name == "press" else "卸载"
            label = f"{cycle['index']} | {cycle['speed_mm_s']} | {direction}"
            lines.append(f"| {label} | {cycle['frames']} | {fmt(phase['pure_delay_ms'])} "
                         f"| {fmt(phase['half_crossing_delay_ms'])} | {fmt(model['dead_time_ms'])} "
                         f"| {fmt(model['lpf_tau_ms'])} | {fmt(pure['rmse_before_normalized'], 6)} → "
                         f"{fmt(pure['rmse_after_normalized'], 6)} → {fmt(model['rmse_normalized'], 6)} |")
            refresh = phase["ai_refresh_diagnosis"]
            runs = refresh["identical_value_run_lengths"] or {}
            diagnostics.append(f"| {label} | {refresh['nonzero_changes']} | "
                               f"{fmt(runs.get('median_frames'), 1)} / {fmt(runs.get('p90_frames'), 1)} "
                               f"/ {fmt(runs.get('max_frames'), 0)} | {fmt(refresh['period_ms'])} |")
            torque = phase["current_ramp_comparison"]
            current.append(f"| {label} | {fmt(torque.get('current_minus_encoder_ms'))} "
                           f"| {fmt(torque.get('ai_minus_current_ms'))} |")

    lines.extend(["", "## 速度与方向汇总", "",
                  "| 速度 (mm/s) | 方向 | 趟数 | 纯延时中位数 / 极差 (ms) | 纯延时留一趟残差 (ms) | 半幅中位数 (ms) | 死区 + τ 中位数 (ms) |",
                  "|---:|---|---:|---:|---|---:|---:|"])
    for group, values in report["groups"].items():
        speed, direction = group.split("_")
        pure = values["pure_delay_ms"]
        residuals = ", ".join(f"{r['cycle']} 趟 {r['residual']:+.3f}" for r in pure["leave_one_cycle_out_residuals"])
        lines.append(f"| {speed} | {'压缩' if direction == 'press' else '卸载'} | {pure['count']} "
                     f"| {fmt(pure['median'])} / {fmt(pure['range'])} | {residuals} "
                     f"| {fmt(values['half_crossing_delay_ms']['median'])} | {fmt(values['dead_time_plus_tau_ms']['median'])} |")
    lines.extend(["", "按方向以两档速度分解，表观延时 = 固定时间项 + 空间偏移 / 速度。"])
    for direction, rows_by_metric in report["time_space_decomposition"].items():
        fit = rows_by_metric["pure_delay_ms"]
        label = "压缩" if direction == "press" else "卸载"
        lines.append(f"- {label}的 5 mm/s 减 10 mm/s 表观延时为 {fit['5_minus_10_ms']:+.3f} ms，"
                     f"固定时间项 {fit['time_component_ms']:+.3f} ms，空间项 {fit['spatial_component_pulse']:+.3f} pulse。")
    for speed, contrasts in report["press_minus_release_ms"].items():
        lines.append(f"- {speed} mm/s 压缩减卸载的纯延时差为 {contrasts['pure_delay_ms']:+.3f} ms。")

    lines.extend(["", "## AI 刷新与电流斜坡", "",
                  "| 趟次 | 速度 (mm/s) | 方向 | AI 非零跳变 | 等值游程中位数 / P90 / 最大值 (帧) | 识别周期 (ms) |",
                  "|---:|---:|---|---:|---:|---:|", *diagnostics, "",
                  "电流斜坡对比以各信号的稳态平台定标，再比较中央匀速段拟合线的半幅时刻。空值表示该窗口未辨识出有效交点。",
                  "", "| 趟次 | 速度 (mm/s) | 方向 | 电流 − 编码器 (ms) | AI − 电流 (ms) |",
                  "|---:|---:|---|---:|---:|", *current, "", "## 工程结论", ""])
    guidance = report["engineering_recommendation"]
    status = guidance["status"]
    if status == "search_bound_reached":
        lines.append("纯延时最优值触及搜索边界，当前结果不足以固化补偿值。")
    elif status == "no_extra_compensation":
        lines.append("两方向固定时间项的绝对值均小于 1.0 ms，无需额外硬件延时补偿。")
    else:
        common = guidance["recommended_common_compensation"]
        if common:
            lines.append(f"建议补偿 {common['delay_ms']:+.3f} ms，"
                         f"对应 {common['lag_frames_50us']:+d} 个 50 μs 帧或 {common['lag_grid_5ms']:+d} 个 5 ms 格点。")
        else:
            lines.append("方向间固定时间项相差至少 1.0 ms，分别保留方向补偿。")
            for direction, item in guidance["direction_compensation"].items():
                label = "压缩" if direction == "press" else "卸载"
                lines.append(f"- {label}补偿 {item['delay_ms']:+.3f} ms，"
                             f"对应 {item['lag_frames_50us']:+d} 个原生帧或 {item['lag_grid_5ms']:+d} 个 5 ms 格点。")
    if guidance["inspect_instrument_filter"]:
        lines.append("如延时偏大，核查 L100-B 仪表滤波参数 F6-1。")
    lines.extend(["", "## 输入文件 SHA-256", ""])
    lines.extend(f"- {path} — {digest}" for path, digest in sorted(report["input_sha256"].items()))
    return "\n".join(lines) + "\n"


def write_report(report, prefix):
    prefix.parent.mkdir(parents=True, exist_ok=True)
    json_path = prefix.with_name(prefix.name + ".dynamic_timing.json")
    md_path = prefix.with_name(prefix.name + ".dynamic_timing.md")
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    md_path.write_text(markdown(report), encoding="utf-8")
    return json_path, md_path


def fixture_travel(elapsed_s, speed):
    acceleration_time = speed / ACCELERATION
    total = 4 / speed + acceleration_time
    if elapsed_s <= 0:
        return 0.0, 0.0
    if elapsed_s >= total:
        return 4000.0, 0.0
    if elapsed_s < acceleration_time:
        return 500 * ACCELERATION * elapsed_s ** 2, ACCELERATION * elapsed_s
    if elapsed_s > total - acceleration_time:
        remaining = total - elapsed_s
        return 4000 - 500 * ACCELERATION * remaining ** 2, ACCELERATION * remaining
    return 1000 * speed * (elapsed_s - acceleration_time / 2), speed


def fixture_capture(raw, session, index, speed):
    key = f"cycle{index:02}"
    artifact = f"{session}_{key}"
    travel = frames(1000 * (4 / speed + speed / ACCELERATION))
    press_start = 11000
    press_settled = press_start + travel + frames(25)
    top_begin = press_settled + 5
    top_end = top_begin + frames(1000)
    release_start = 20 * math.ceil((top_end + 20) / 20)
    release_settled = release_start + travel + frames(25)
    bottom_begin = release_settled + 5
    bottom_end = bottom_begin + frames(1000)
    event_frames = (20, 20 + frames(500), press_start - 5, press_start, press_settled,
                    top_begin, top_end, release_start - 5, release_start, release_settled, bottom_begin, bottom_end)
    count = bottom_end + 21
    first_tick = TICK_MASK - 75 if index == 1 else 120_000 * index
    refresh_phase = 15 if speed == 10 else 10
    positions, velocities = [], []
    for frame in range(count):
        press, press_speed = fixture_travel((frame - press_start) * DT_MS / 1000, speed)
        release, release_speed = fixture_travel((frame - release_start) * DT_MS / 1000, speed)
        positions.append(16000 + press - release)
        velocities.append((press_speed - release_speed) / 20)

    metadata = {"speed_mm_s": speed, "acceleration_mm_s2": ACCELERATION,
                "watch_frames": count, "watch_span_ns": (count - 1) * PERIOD_NS, "watch_discontinuities": 0,
                "watch_before.clock_tick": (first_tick - 3) & TICK_MASK,
                "watch_after.clock_tick": (first_tick + count + 3) & TICK_MASK}
    for stage in ("stopped", "after_read"):
        metadata.update({f"{stage}.run": 0, f"{stage}.head": count,
                         f"{stage}.time": count, f"{stage}.var_count": 6})

    def write(suffix, header, data):
        path = raw / f"{artifact}.{suffix}.csv"
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(header)
            writer.writerows(data)
        return f"sha256.{path.name}={sha256(path.read_bytes())}"

    def watch_rows():
        state, held = 16000.0, 1000
        for i, position in enumerate(positions):
            state = (4.0 * state + DT_MS * positions[max(i - 160, 0)]) / (4.0 + DT_MS)
            if i % 20 == refresh_phase:
                noise = (((i // 20 + index) * 437) % 997 / 996 - 0.5) * 1.8
                held = round(1000 + 0.8 * (state - 16000) + noise)
            current = round(-455 + 0.1 * (positions[max(i - 60, 0)] - 16000))
            tick = (first_tick + i) & TICK_MASK
            signed_tick = tick - (1 << 32) if i % 2 and tick >= 1 << 31 else tick
            yield i, signed_tick, f"{position:.4f}", current, f"{position:.4f}", f"{velocities[i]:.6f}", held

    def event_rows():
        for name, frame in zip(EVENT_ORDER, event_frames):
            tick = (first_tick + frame) & TICK_MASK
            clock_ms = (first_tick + frame) // 20
            metadata[f"{name}.clock_ms"] = clock_ms
            metadata[f"{name}.clock_tick"] = tick
            yield name, clock_ms, tick, frame * 50 + 10

    start_read = count * 50 + 3000
    hashes = [write("watch", WATCH_FIELDS, watch_rows()),
              write("batches", BATCH_FIELDS, ((i, code, start_read + 20 * i, start_read + 20 * i + 10,
                                               count, 0, "unavailable") for i, code in enumerate(CHANNEL_CODES, 1))),
              write("events", EVENT_FIELDS, event_rows())]
    return [f"{key}.{field}={value}" for field, value in metadata.items()] + hashes


def run_fixture(root):
    session = "Z-P4-0-TIM_fixture"
    raw = root / "data" / "raw"
    raw.mkdir(parents=True)
    (root / "manifest").mkdir()
    monitor = raw / f"{session}.monitor.csv"
    monitor.write_text("phase,host_us,encoder_pulse\nreturn_to_unloaded,25000000,14330\n", encoding="utf-8")
    manifest = root / "manifest" / f"{session}.txt"
    metadata = [f"session_id={session}", f"protocol={PROTOCOL}", "mode=timing", "outcome=complete", "GTN_Close.rc=0",
                f"core_period_ns={PERIOD_NS}", f"cycle_count={len(SPEEDS)}", "unloaded_pulse=14330",
                "preload_low_pulse=16000", "preload_high_pulse=20000", f"watch_read_capacity={CAPACITY}", "watch_interval=0",
                f"sha256.{monitor.name}={sha256(monitor.read_bytes())}"]
    for index, speed in enumerate(SPEEDS, 1):
        metadata.extend(fixture_capture(raw, session, index, speed))
    manifest.write_text("\n".join(metadata) + "\n", encoding="utf-8")
    require(main(["analyze", session], root) == 0, "analyze CLI failed")
    report_path = root / "results" / f"{session}.dynamic_timing.json"
    report = json.loads(report_path.read_bytes())
    require(len(report["input_sha256"]) == 17 and report_path.with_suffix(".md").is_file(),
            "Missing report or SHA-256 evidence")
    require(report["cycles"][0]["first_tick"] + report["cycles"][0]["frames"] > TICK_MASK,
            "Fixture did not actually cross a 32-bit tick wrap")
    pure_values, half_values, dead_values, tau_values = [], [], [], []
    for cycle in report["cycles"]:
        for direction, phase in cycle["phases"].items():
            label = f"cycle {cycle['index']} {direction}"
            pure = phase["pure_delay_ms"]
            half = phase["half_crossing_delay_ms"]
            model = phase["delay_lpf_model"]
            dead, tau = model["dead_time_ms"], model["lpf_tau_ms"]
            pure_values.append(pure)
            half_values.append(half)
            dead_values.append(dead)
            tau_values.append(tau)
            # The native ZOH adds roughly half a refresh to the pure lag.
            require(abs(pure - 12.475) < 0.5 and abs(half - 12.0) < 0.5,
                    f"{label}: pure/half delay outside tolerance ({pure:.3f}, {half:.3f} ms)")
            require(abs(dead - 8.0) < 0.5 and abs(tau - 4.0) < 0.5
                    and abs(dead + tau - 12.0) < 0.5 and model["rmse_improvement_normalized"] > 0,
                    f"{label}: dead time or LPF recovery failed ({dead:.3f}, {tau:.3f} ms)")
            require(phase["ai_refresh_diagnosis"]["period_frames"] == 20, f"{label}: wrong AI refresh")
            torque = phase["current_ramp_comparison"]
            require(abs(torque["current_minus_encoder_ms"] - 3) < 0.15
                    and abs(torque["ai_minus_current_ms"] - 9.475) < 0.35, f"{label}: wrong current timing")

    for direction, metrics in report["time_space_decomposition"].items():
        pure = metrics["pure_delay_ms"]
        require(abs(pure["5_minus_10_ms"]) < 0.5 and abs(pure["spatial_component_pulse"]) < 5,
                f"{direction}: false speed/space effect")
    require(all(abs(diff["pure_delay_ms"]) < 0.5 for diff in report["press_minus_release_ms"].values()),
            "False press/release effect")
    require([report["groups"][group]["pure_delay_ms"]["count"] for group in ("10_press", "10_release", "5_press", "5_release")]
            == [3, 3, 2, 2], "Incorrect cycle grouping")
    require(report["engineering_recommendation"]["status"] == "common_compensation", "No common recommendation")
    for displacement in (25, -30):
        fit = separate_delay(8 + displacement / 10, 8 + displacement / 5)
        require(math.isclose(fit["time_component_ms"], 8) and math.isclose(fit["spatial_component_pulse"], displacement),
                "Failed to recover known signed displacement and fixed delay")

    watch = raw / f"{session}_cycle01.watch.csv"
    original = watch.read_bytes()
    watch.write_bytes(original + b"\n")
    expect_rejection(root, session, "SHA-256")
    contents = original.splitlines(keepends=True)
    fields = contents[3].split(b",")
    fields[1] = str(int(fields[1]) + 1).encode("ascii")
    contents[3] = b",".join(fields)
    damaged = b"".join(contents)
    watch.write_bytes(damaged)
    manifest.write_text(manifest.read_text(encoding="utf-8").replace(sha256(original), sha256(damaged)), encoding="utf-8")
    expect_rejection(root, session, "Watch tick discontinuity")
    print(f"Synthetic delays (ms): pure {min(pure_values):.3f}..{max(pure_values):.3f}, "
          f"half {min(half_values):.3f}..{max(half_values):.3f}, dead {min(dead_values):.3f}..{max(dead_values):.3f}, "
          f"tau {min(tau_values):.3f}..{max(tau_values):.3f}; AI refresh 1.000 ms.")


def expect_rejection(root, session, reason):
    try:
        analyze(root, session)
    except ValueError as error:
        require(reason in str(error), f"Unexpected rejection: {error}")
    else:
        raise ValueError(f"Did not reject {reason}")


def self_test(root):
    test_root = root / "tmp_selftest"
    test_root.mkdir()
    try:
        with tempfile.TemporaryDirectory(dir=test_root) as path:
            run_fixture(Path(path))
    finally:
        test_root.rmdir()
    print("P4-0 timing offline self-test passed: full replay, fits, speed/direction, refresh, current, tick gap and SHA-256.")


def main(argv=None, root=ROOT):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    commands = parser.add_subparsers(dest="command")
    analysis = commands.add_parser("analyze", help="analyze a completed five-cycle capture")
    analysis.add_argument("session")
    analysis.add_argument("--output-prefix", type=Path)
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
    except (OSError, ValueError, KeyError, csv.Error) as error:
        print(f"P4-0 timing replay: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
