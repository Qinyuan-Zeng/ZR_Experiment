"""Zero-refit, offline independent acceptance for Z-P4-3-VAL-01."""

import argparse
import csv
from datetime import datetime
import hashlib
import json
import math
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True

import numpy as np

from p4_1_dev_replay import TRIAL_HEADER, metric, phase_masks, read_capture, records, require, verify_monitor
from p4_2_force_inference import (
    CONTACT_RISK_PULSE, GRID, HISTORY, ROOT, TICK, ZRA_ForceEstimator_V1, checked, checked_bytes, must_reject,
)


PROTOCOL = "Z-P4-3-VAL-01"
CRITERIA = ROOT / "models" / "Z-P4-3-VAL-01_冻结评分标准_20261207.json"
CRITERIA_SHA = "c306e724ae60748f0c4f099ea4906f8cbe48ed4cde6a25618273ebb6f2dc5bf3"
AI_MODEL = ROOT / "models" / "p4_0_ai_link_v1.json"
SESSION_PATTERN = re.compile(r"Z-P4-3-VAL-S([12])_(\d{8}-\d{6})_(\d{3})_[0-9]+")
MOVEMENT_FIELDS = ("target_force_n", "stage1_pulse", "target_pulse", "speed_mm_s", "acc_mm_s2",
                   "pvt_duration_ms", "hold_ms")
GUARDS = {"park_pulse": 10500, "contact_risk_pulse": 16000, "max_position_pulse": 18450,
          "max_speed_mm_s": 12.50, "hard_safety_adc_v": 3.70, "current_warn_raw": 1333,
          "current_abort_raw": 1500, "monitor_gap_ms": 50, "watch_read_capacity": 300000,
          "return_speed_mm_s": 5, "return_acc_mm_s2": 100}
MATRIX = {
    "V0_v6": ("V0", "TRAP", 0, 16000, 16000, 6, 180, 0, 2000),
    "V0_v12": ("V0", "TRAP", 0, 16000, 16000, 12, 250, 0, 2000),
    "V1_0p2N_v6": ("V1", "TRAP", 0.2, 16730, 16730, 6, 180, 0, 2500),
    "V1_1p0N_v6": ("V1", "TRAP", 1, 17179, 17179, 6, 180, 0, 2500),
    "V1_1p5N_v6": ("V1", "TRAP", 1.5, 17494, 17494, 6, 180, 0, 2500),
    "V1_2p5N_v6": ("V1", "TRAP", 2.5, 18032, 18032, 6, 180, 0, 2500),
    "V1_3p0N_v6": ("V1", "TRAP", 3, 18266, 18266, 6, 180, 0, 2500),
    "V1_0p2N_v12": ("V1", "TRAP", 0.2, 16730, 16730, 12, 250, 0, 2500),
    "V1_1p0N_v12": ("V1", "TRAP", 1, 17179, 17179, 12, 250, 0, 2500),
    "V1_1p5N_v12": ("V1", "TRAP", 1.5, 17494, 17494, 12, 250, 0, 2500),
    "V1_2p5N_v12": ("V1", "TRAP", 2.5, 18032, 18032, 12, 250, 0, 2500),
    "V1_3p0N_v12": ("V1", "TRAP", 3, 18266, 18266, 12, 250, 0, 2500),
    "V2_1p5N_pvt": ("V2", "SEG_PVT", 1.5, 16000, 17494, 10, 200, 350, 2500),
    "V2_2p5N_pvt": ("V2", "SEG_PVT", 2.5, 16000, 18032, 10, 200, 400, 2500),
    "V2_3p0N_pvt": ("V2", "SEG_PVT", 3, 16000, 18266, 10, 200, 400, 2500),
    "V3_0p2_3p0N_pvt": ("V3", "PRELOAD_PVT", 3, 16730, 18266, 6, 180, 400, 2500),
}


def load_scoring(estimator):
    criteria = json.loads(checked(CRITERIA, CRITERIA_SHA))
    ai = json.loads(checked(AI_MODEL, estimator.ai_link_sha256))
    conversion = ai["force_calibration_pooled_14pt"]
    require(criteria["protocol_id"] == PROTOCOL and criteria["evaluation_rules"]["refit_prohibited"]
            and ai["dynamic_timing"]["recommended_lag_frames_50us"] == estimator.alignment_frames == 486
            and conversion["force_N_per_gf"] == estimator.n_per_gf, "Frozen scoring references disagree")
    force = conversion["ai_sdk"]["gf"]
    return criteria, (force["slope"], force["intercept"])


def schedule(session_number):
    order = list(MATRIX)
    order.insert(0, order.pop(1))
    state = 20261206 + session_number
    for size in range(len(order), 2, -1):
        state = (state * 1664525 + 1013904223) & 0xffffffff
        index = 1 + state % (size - 1)
        order[size - 1], order[index] = order[index], order[size - 1]
    return order


def identity(session):
    match = SESSION_PATTERN.fullmatch(session)
    require(match is not None, f"Invalid P4-3 session ID: {session}")
    return int(match[1]), datetime.strptime(match[2], "%Y%m%d-%H%M%S").date()


def manifest_fields(content):
    result = {}
    for line in content.decode("utf-8-sig").splitlines():
        key, separator, value = line.partition("=")
        if separator:
            # SDK action/result keys repeat. Security-relevant fields must be unique.
            unique = (key in GUARDS or key.startswith("sha256.") or key in {
                "protocol", "session_id", "run_mode", "outcome", "GTN_Close.rc", "core_period_ns",
                "validation_session", "schedule_seed", "axis_startup_evidence", "follow_limit_pulse",
                "first_trial_preceding_direction",
            })
            require(not unique or key not in result, f"Duplicate manifest field: {key}")
            result[key] = value.strip()
    return result


def checked_input(root, relative, expected):
    item = root / relative
    require(item.resolve().is_relative_to(root.resolve()), f"Input path outside stage: {relative}")
    require(re.fullmatch(r"[0-9a-f]{64}", expected or "") is not None, f"Missing SHA-256: {relative}")
    return checked(item, expected)


def read_rows(data, session, session_number, expected_trials):
    rows = list(records(data, TRIAL_HEADER))
    order = schedule(session_number)
    require(len(rows) == len(order) == expected_trials, "Incomplete trial matrix")
    for index, (row, name) in enumerate(zip(rows, order), 1):
        trial_id = f"T{index:02}_{name}"
        group, mode, *movement = MATRIX[name]
        stem = f"{session}/{trial_id}"
        require((int(row["trial_index"]), int(row["block"]), row["trial_id"]) == (index, session_number, trial_id)
                and (row["group"], row["mode"]) == (group, mode)
                and [float(row[key]) for key in MOVEMENT_FIELDS] == movement, f"{trial_id}: frozen point or order mismatch")
        require(row["outcome"] == "complete" and int(row["watch_discontinuities"]) == 0,
                f"{trial_id}: incomplete trial or discontinuity")
        require(row["watch_file"] == stem + ".watch.csv" and row["events_file"] == stem + ".events.csv",
                f"{trial_id}: trial paths disagree")
    return rows


def evaluate_trial(estimator, values, event, row, direction, ai_conversion, session):
    x, current, plan, velocity, ai = values.T
    start, end = event["stage1_after"], event["hold_end"]
    second = event.get("stage2_after")
    first_end = event["stage1_settled"] if second is not None else end
    require(event["pre_hold_begin"] <= start - HISTORY + 1 <= start <= first_end <= end < len(values),
            "Insufficient first-segment causal Watch history")
    segments = [(start, first_end, direction, (event["pre_hold_end"] - event["pre_hold_begin"]) * TICK, False)]
    if second is not None:
        require(first_end <= second - HISTORY + 1 <= second <= end, "Insufficient second-segment Watch history")
        segments.append((second, end, 1, (second - first_end) * TICK, True))
    grid, estimates, strict = [], [], []
    for begin, finish, prior, age, locked in segments:
        estimator.reset(prior, age)
        for frame in range(begin, finish + 1, GRID):
            history = slice(frame + 1 - HISTORY, frame + 1)
            locked |= x[frame] >= CONTACT_RISK_PULSE
            result = estimator.step(x[history], plan[history], velocity[history], current[frame], contact_risk=locked)
            grid.append(frame)
            estimates.append(result["F_hat_gf"])
            strict.append(result["strict_domain"])
    grid, estimates, strict = np.asarray(grid), np.asarray(estimates), np.asarray(strict)
    require(np.isfinite(estimates).all(), "Nonfinite P4-2 estimator output")
    scale, offset = ai_conversion
    raw = ai[grid] * scale + offset
    aligned = np.full(len(grid), np.nan)
    valid = grid + estimator.alignment_frames < len(ai)
    aligned[valid] = ai[grid[valid] + estimator.alignment_frames] * scale + offset
    nominal = float(row["target_force_n"])
    masks = phase_masks(grid, x[grid], aligned, event, nominal > 0)
    for phase, target in (("pre_hold", 10500), ("hold", int(row["target_pulse"])), ("post_hold", 10500)):
        stop = event[phase + "_end"]
        tolerance = 25 if target > CONTACT_RISK_PULSE else 10
        require(stop >= 4000 and abs(float(np.median(x[stop - 4000:stop])) - target) <= tolerance,
                f"{row['trial_id']}: unconfirmed hold or parking position")
    require(event["hold_end"] - event["hold_begin"] >= 10000, "Missing 500 ms hold truth")
    holding_force = float(np.median(ai[end - 10000:end]) * scale + offset)
    index = int(row["trial_index"])
    subgroup = row["group"]
    if subgroup in ("V0", "V1"):
        subgroup += f"_v{int(row['speed_mm_s'])}"
    return {"session": session, "trial_id": row["trial_id"], "index": index, "group": row["group"],
            "subgroup": subgroup, "nominal_N": nominal, "hold_last_500ms_median_gf": holding_force,
            "hold_last_500ms_median_N": holding_force * estimator.n_per_gf,
            "peak_abs_current_raw": float(row["peak_abs_current_raw"]),
            "current_warn_hit": row["current_warn_hit"] == "1", "watch_frames": int(row["watch_frames"]),
            "grid": grid, "position": x[grid], "masks": masks, "prediction": estimates, "strict": strict,
            "raw": raw, "aligned": aligned}


def analyze_session(root, session, criteria, ai_conversion, estimator):
    number, date = identity(session)
    manifest = f"manifest/{session}.txt"
    path = root / manifest
    require(path.resolve().is_relative_to(root.resolve()), "Manifest outside stage")
    content = path.read_bytes()
    meta = manifest_fields(content)
    require(meta.get("protocol") == PROTOCOL and meta.get("session_id") == session
            and meta.get("outcome") == "complete" and meta.get("GTN_Close.rc") == "0"
            and meta.get("core_period_ns") == "50000", "Incomplete session, cleanup or Watch period")
    require(meta.get("run_mode") == f"val_s{number}" and meta.get("validation_session") == f"S{number}"
            and int(meta["schedule_seed"]) == 20261206 + number, "Session mode or seed disagrees")
    for key, expected in GUARDS.items():
        require(float(meta[key]) == expected, f"Frozen guard disagrees: {key}")
    problems = [key for key in meta if key == "error" or key.endswith(".error") or key == "archive_error"]
    require(not problems, f"Manifest contains capture errors: {', '.join(problems)}")
    hashes = {manifest: hashlib.sha256(content).hexdigest()}
    declared = {key.removeprefix("sha256."): value for key, value in meta.items() if key.startswith("sha256.")}

    def read(relative):
        data = checked_input(root, relative, declared.get(relative))
        hashes[relative] = declared[relative]
        return data

    prefix = f"data/raw/{session}"
    rows_path, monitor_path = prefix + ".trials.csv", prefix + ".monitor.csv"
    expected_trials = criteria["data_integrity_gates"]["required_trials_per_session"]
    rows = read_rows(read(rows_path), session, number, expected_trials)
    trial_files = []
    for row in rows:
        stem = f"{prefix}/{row['trial_id']}"
        trial_files.append(tuple(stem + extension for extension in (".watch.csv", ".batches.csv", ".events.csv")))
    require(set(declared) == {rows_path, monitor_path, *(name for files in trial_files for name in files)},
            "Manifest SHA-256 input set disagrees with frozen matrix")
    limit = float(meta["follow_limit_pulse"])
    require(0 < limit <= 500, "Invalid follow protection")
    verify_monitor(read(monitor_path), rows, limit)
    first_direction = int(meta["first_trial_preceding_direction"])
    require(first_direction in (-1, 0, 1), "Invalid prior motion direction")
    trials = []
    for i, (row, files) in enumerate(zip(rows, trial_files)):
        values, events = read_capture(*(read(name) for name in files), row, meta)
        trials.append(evaluate_trial(estimator, values, events, row, first_direction if i == 0 else -1,
                                     ai_conversion, session))
    # Capture has no independent power-cycle evidence. A session ID cannot establish it.
    require(meta.get("axis_startup_evidence") == "not_verified", "Startup evidence lacks a traceable source")
    provenance = {"session_id": session, "date_local": date.isoformat(), "number": number,
                  "first_trial_preceding_direction": first_direction, "axis_startup_evidence": "not_verified",
                  "input_sha256": hashes}
    return trials, provenance


def phase_metrics(trials, factor):
    result = {}
    for phase in trials[0]["masks"]:
        summary = {}
        for truth in ("raw", "aligned"):
            errors = [t["prediction"][t["masks"][phase]] - t[truth][t["masks"][phase]] for t in trials]
            errors = np.concatenate(errors)
            summary[truth] = metric(errors[np.isfinite(errors)], factor)
        result[phase] = summary
    return result


def trigger(grid, values, eligible, threshold, needed):
    last, streak = None, 0
    for frame, value, allowed in zip(grid, values, eligible):
        if not allowed or value < threshold or not math.isfinite(value):
            last, streak = None, 0
            continue
        streak = streak + 1 if last is not None and frame - last == GRID else 1
        if streak == needed:
            return int(frame)
        last = frame
    return None


def latency_summary(values):
    if not values:
        return {"n": 0, "median_ms": None, "p95_ms": None}
    return {"n": len(values), "median_ms": float(np.median(values)), "p95_ms": float(np.percentile(values, 95))}


def proportion(positive, count):
    return {"positive_trials": positive, "eligible_trials": count, "rate": positive / count if count else None}


def audit_candidates(trials, criteria):
    audits = {}
    force_levels = sorted({t["nominal_N"] for t in trials if t["nominal_N"] > 0})
    for candidate in criteria["f_min_audit"]["candidates"]:
        threshold, streak = candidate["threshold_gf"], candidate["consecutive_5ms_ticks"]
        details, false_positives = [], []
        for t in trials:
            grid, prediction, masks = t["grid"], t["prediction"], t["masks"]
            precontact = masks["PreContact"] & ~masks["Startup"]
            alarm = trigger(grid, prediction, precontact, threshold, streak)
            if np.any(precontact):
                false_positives.append((t["index"], alarm is not None, int(np.count_nonzero(precontact))))
            if t["nominal_N"] == 0:
                continue
            load_side = (t["position"] >= CONTACT_RISK_PULSE) & ~masks["Startup"]
            found = trigger(grid, prediction, load_side, threshold, streak)
            references = {level: trigger(grid, t["aligned"], load_side, level, 1) for level in (5, 15)}
            latency = {f"relative_to_{level}gf_ms": (found - frame) * TICK * 1000
                       if found is not None and frame is not None else None for level, frame in references.items()}
            details.append({"session": t["session"], "trial_id": t["trial_id"], "nominal_N": t["nominal_N"],
                            "eligible": bool(np.any(load_side)), "trigger_frame": found,
                            "aligned_5gf_frame": references[5], "aligned_15gf_frame": references[15], **latency})
        by_force = {}
        for force in force_levels:
            subset = [d for d in details if d["nominal_N"] == force]
            entry = proportion(sum(d["trigger_frame"] is not None for d in subset), sum(d["eligible"] for d in subset))
            entry["nominal_trials"] = len(subset)
            for level in (5, 15):
                key = f"relative_to_{level}gf_ms"
                entry[f"aligned_{level}gf_truth_trials"] = sum(d[f"aligned_{level}gf_frame"] is not None for d in subset)
                entry[key] = latency_summary([d[key] for d in subset if d[key] is not None])
            by_force[f"{force:.1f}"] = entry
        fpr = {}
        for label, subset in (("all", false_positives), ("T02_to_T16", [r for r in false_positives if r[0] > 1])):
            fpr[label] = {**proportion(sum(r[1] for r in subset), len(subset)),
                          "eligible_frames": sum(r[2] for r in subset)}
        audits[candidate["name"]] = {"threshold_gf": threshold, "consecutive_5ms_ticks": streak,
                                     "precontact_false_positive_rate": fpr,
                                     "detection_by_nominal_N": by_force, "loaded_trial_details": details}
    return audits


def summarize(trials, criteria, factor):
    phases = phase_metrics(trials, factor)
    gates = []

    def gate(name, value, limit, relation, role):
        passed = value is not None and (value <= limit if relation == "<=" else value >= limit)
        gates.append({"check": name, "value": value, "limit": limit, "relation": relation,
                      "role": role, "pass": passed})

    for phase, frozen in criteria["phase_thresholds_gf"].items():
        aligned = phases[phase]["aligned"]
        for key, measure, role in (("target_RMSE_gf", "RMSE", "target"), ("target_P95_gf", "P95", "target"),
                                   ("extreme_floor_RMSE_gf", "RMSE", "extreme floor")):
            if key in frozen:
                gate(f"{phase} aligned {measure}", aligned["gf"][measure] if aligned else None,
                     frozen[key], "<=", role)
    frames = sum(len(t["grid"]) for t in trials)
    strict = sum(int(np.count_nonzero(t["strict"])) for t in trials)
    paired = sum(int(np.count_nonzero(np.isfinite(t["raw"]) & np.isfinite(t["aligned"]))) for t in trials)
    integrity = criteria["data_integrity_gates"]
    for session in sorted({t["session"] for t in trials}):
        count = sum(t["session"] == session for t in trials)
        expected = integrity["required_trials_per_session"]
        gate(f"{session} trials", count, expected, ">=", "integrity")
        require(count <= expected, f"{session}: duplicate or excess trials")
    gate("strict V2 grid coverage", strict / frames, integrity["strict_v2_domain_coverage_min_ratio"], ">=", "integrity")
    gate("paired raw/aligned truth coverage", paired / frames, 1., ">=", "integrity")
    # Input validation rejects tick gaps and hard-stop records before metrics are computed.
    gate("Watch discontinuities", 0, integrity["watch_discontinuities_allowed"], "<=", "integrity")
    gate("hard protection triggers", 0, integrity["hard_protection_triggers_allowed"], "<=", "integrity")

    def breakdown(key):
        result = {}
        for value in sorted({t[key] for t in trials}):
            selected = [t for t in trials if t[key] == value]
            hold = [t["hold_last_500ms_median_gf"] for t in selected]
            label = f"{value:.1f}" if key == "nominal_N" else value
            result[label] = {"trials": len(selected), "hold_last_500ms_gf_median": float(np.median(hold)),
                             "hold_last_500ms_gf_min": min(hold), "hold_last_500ms_gf_max": max(hold),
                             "hold_last_500ms_N_median": float(np.median(hold)) * factor,
                             "phase_metrics": phase_metrics(selected, factor)}
        return result

    return {"verdict": "PASS" if all(g["pass"] for g in gates) else "FAIL", "gates": gates, "trials": len(trials),
            "grid_coverage": {"frames": frames, "strict_v2_frames": strict, "paired_truth_frames": paired},
            "phase_metrics": phases, "by_condition": breakdown("subgroup"), "by_nominal_N": breakdown("nominal_N"),
            "f_min_audit_only": audit_candidates(trials, criteria)}


def combine(sessions, criteria, estimator):
    factor = estimator.n_per_gf
    groups = {meta["session_id"]: {**meta, **summarize(trials, criteria, factor)} for trials, meta in sessions}
    report = {"protocol": PROTOCOL, "criteria_id": criteria["criteria_id"], "model_id": estimator.model_id,
              "zero_refit": True, "primary_truth": "aligned_plus_486_frames_24p30ms",
              "frozen_sha256": {**estimator.sha256, "scoring_criteria": CRITERIA_SHA,
                                "ai_link": estimator.ai_link_sha256}, "sessions": groups}
    if len(sessions) == 1:
        report["verdict"] = next(iter(groups.values()))["verdict"]
        return report
    (first, second) = groups.values()
    require((first["number"], second["number"]) == (1, 2), "Combined evaluation expects S1 followed by S2")
    cross_day = first["date_local"] < second["date_local"]
    trials = [t for group, _ in sessions for t in group]
    pooled = summarize(trials, criteria, factor)
    comparison = {}
    for phase in pooled["phase_metrics"]:
        comparison[phase] = {}
        for truth in ("raw", "aligned"):
            a, b = [s["phase_metrics"][phase][truth] for s in (first, second)]
            comparison[phase][truth] = ({"S1_Bias_gf": a["gf"]["Bias"], "S2_Bias_gf": b["gf"]["Bias"],
                                         "S2_minus_S1_Bias_gf": b["gf"]["Bias"] - a["gf"]["Bias"],
                                         "S1_RMSE_gf": a["gf"]["RMSE"], "S2_RMSE_gf": b["gf"]["RMSE"],
                                         "S2_minus_S1_RMSE_gf": b["gf"]["RMSE"] - a["gf"]["RMSE"]}
                                        if a and b else None)
    report.update(pooled=pooled, cross_day=cross_day, cross_session_comparison=comparison)
    report["verdict"] = ("PASS" if cross_day and all(s["verdict"] == "PASS" for s in (first, second, pooled))
                         else "FAIL")
    return report


def display(value):
    return "—" if value is None else f"{value:.3f}"


def render_report(report):
    lines = [f"# {PROTOCOL} {report['verdict']}", "",
             "冻结模型零重拟合。通过条件为全部主目标及完整性门槛达标。保持 RMSE 极值底线单列。",
             "原始与对齐口径共用相位格点。对齐真值取原生 Watch 后移 486 帧（24.30 ms）。", ""]
    if "cross_day" in report:
        lines += [f"按采集本地日期核实跨日 {'通过' if report['cross_day'] else '失败'}。", ""]
    views = list(report["sessions"].items())
    if "pooled" in report:
        views.append(("跨会话合并", report["pooled"]))
    for key, view in views:
        lines += [f"## {key}  {view['verdict']}", ""]
        if "axis_startup_evidence" in view:
            lines += [f"独立上电证据 {view['axis_startup_evidence']}。", ""]
        lines += ["| 判据 | 实测 | 界限 | 角色 | 结论 |", "|---|---:|---:|---|---|"]
        for gate in view["gates"]:
            lines.append(f"| {gate['check']} | {display(gate['value'])} | {gate['relation']} {gate['limit']} | "
                         f"{gate['role']} | {'PASS' if gate['pass'] else 'FAIL'} |")

        def phase_table(phases):
            lines.extend(["", "| 相位 | 真值口径 | 格点数 | RMSE (gf) | P95 (gf) | Max (gf) | Bias (gf) |",
                          "|---|---|---:|---:|---:|---:|---:|"])
            for phase, pair in phases.items():
                for truth, score in pair.items():
                    n = score["n"] if score else 0
                    values = " | ".join(display(score["gf"][name] if score else None)
                                        for name in ("RMSE", "P95", "Max", "Bias"))
                    lines.append(f"| {phase} | {truth} | {n} | {values} |")

        phase_table(view["phase_metrics"])
        for family, title in (("by_condition", "工况"), ("by_nominal_N", "标称力档 (N)")):
            lines += ["", f"### 按{title}拆解"]
            for label, group in view[family].items():
                lo, mid, hi = (group[f"hold_last_500ms_gf_{name}"] for name in ("min", "median", "max"))
                lines += ["", f"**{label}** · {group['trials']} 条。保持末 500 ms 各条实测中位力范围 "
                          f"{lo:.2f}～{hi:.2f} gf，组内中位 {mid:.2f} gf。"]
                phase_table(group["phase_metrics"])
        lines += ["", "### F_min 非否决审计", "",
                  "每段起步屏蔽 50 ms。虚警按有空载审计窗的试次计，检出按有接触侧审计窗的标称带载试次计。"
                  "首次连续越阈的确认帧计触发，滞后为确认时刻减去对齐真值首次越阈时刻。"]
        for candidate, audit in view["f_min_audit_only"].items():
            lines += ["", f"**{candidate}**", ""]
            for window, result in audit["precontact_false_positive_rate"].items():
                lines.append(f"- {window} 虚警 {result['positive_trials']}/{result['eligible_trials']} 条，"
                             f"共 {result['eligible_frames']} 个空载格点。")
            lines += ["", "| 标称 N | 检出试次 | 有 5/15 gf 真值试次 | 5 gf 滞后中位/P95 (ms) | 15 gf 滞后中位/P95 (ms) |",
                      "|---:|---:|---:|---:|---:|"]
            for force, result in audit["detection_by_nominal_N"].items():
                refs = " / ".join(str(result[f"aligned_{v}gf_truth_trials"]) for v in (5, 15))
                latency = [" / ".join(display(result[f"relative_to_{v}gf_ms"][field])
                                      for field in ("median_ms", "p95_ms")) for v in (5, 15)]
                lines.append(f"| {force} | {result['positive_trials']}/{result['eligible_trials']} | "
                             f"{refs} | {latency[0]} | {latency[1]} |")
        lines.append("")
    if "cross_session_comparison" in report:
        lines += ["## S2 与 S1 跨会话差值", "",
                  "| 相位 | 真值口径 | S2−S1 Bias (gf) | S2−S1 RMSE (gf) |", "|---|---|---:|---:|"]
        for phase, pair in report["cross_session_comparison"].items():
            for truth, result in pair.items():
                values = [display(result[f"S2_minus_S1_{key}_gf"] if result else None) for key in ("Bias", "RMSE")]
                lines.append(f"| {phase} | {truth} | {values[0]} | {values[1]} |")
    return "\n".join(lines) + "\n"


def write_reports(root, ids, report, trials):
    folder = root / "results"
    folder.mkdir(exist_ok=True)
    prefix = folder / ("__".join(ids))
    report_path = prefix.with_suffix(".p4_3_val.json")
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    prefix.with_suffix(".p4_3_val.md").write_text(render_report(report), encoding="utf-8")
    names = ("session", "trial_id", "index", "group", "subgroup", "nominal_N", "hold_last_500ms_median_gf",
             "hold_last_500ms_median_N", "peak_abs_current_raw", "current_warn_hit", "watch_frames")
    with prefix.with_suffix(".p4_3_trials.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, names, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(trials)
    return report_path


def self_test(estimator, criteria, conversion):
    from tempfile import TemporaryDirectory

    from p4_1_dev_replay import csv_bytes, fixture_capture, synthetic_trial

    original = checked(CRITERIA, CRITERIA_SHA)
    must_reject(lambda: checked_bytes(original + b" ", CRITERIA_SHA, CRITERIA), "SHA-256 mismatch")
    ids = ("Z-P4-3-VAL-S1_20261207-120000_000_1", "Z-P4-3-VAL-S2_20261208-120000_000_1")
    require(schedule(1) != schedule(2), "Validation schedules must differ")
    for number, session in enumerate(ids, 1):
        raw_rows = []
        for index, name in enumerate(schedule(number), 1):
            trial = f"T{index:02}_{name}"
            raw_rows.append((index, number, trial, *MATRIX[name], 120000, 0, 0, 0, 0, 0, 0, "complete",
                             f"{session}/{trial}.watch.csv", f"{session}/{trial}.events.csv"))
        table = csv_bytes(TRIAL_HEADER, raw_rows)
        assert read_rows(table, session, number, 16)[0]["trial_id"] == "T01_V0_v12"
        must_reject(lambda: read_rows(csv_bytes(TRIAL_HEADER, raw_rows[:-1]), session, number, 16),
                    "Incomplete trial matrix")
    print("Frozen criteria/AI hashes, S1/S2 matrix and truncated trial list passed.")

    on_disk_shape = (None, None, None, (*conversion, estimator.n_per_gf), ([10000, 20000], [0, 0]))
    for pvt in (False, True):
        watch, events, row = synthetic_trial(on_disk_shape, 2, 3, 1, pvt)
        row.update(trial_index="2", speed_mm_s="10", current_warn_hit="0")
        fixture_capture(watch, events, row)
        live = evaluate_trial(ZRA_ForceEstimator_V1(), watch, events, row, -1, conversion, ids[0])
        shifted_watch = watch.copy()
        shifted_watch[:, 4] += 10
        shifted = evaluate_trial(ZRA_ForceEstimator_V1(), shifted_watch, events, row, -1, conversion, ids[0])
        np.testing.assert_array_equal(live["prediction"], shifted["prediction"])
        np.testing.assert_allclose(shifted["aligned"] - live["aligned"], 10 * conversion[0])
        grid = live["grid"]
        assert grid[0] == events["stage1_after"] and grid[-1] <= events["hold_end"]
        if pvt:
            assert events["stage2_after"] in grid
            assert not np.any((grid > events["stage1_settled"]) & (grid < events["stage2_after"]))
        np.testing.assert_allclose(live["aligned"], watch[grid + 486, 4] * conversion[0] + conversion[1])
    print("Native tick wrap, inserted gap rejection, causal single/PVT grids and +486 truth-only shift passed.")

    grid = np.asarray([0, 1000, 1100, 1200, 2000, 2100, 2200, 2300, 2400, 2500])
    row = {"grid": grid, "position": np.where(grid < 2000, 15000, 17000), "strict": np.ones(len(grid), bool),
           "aligned": np.asarray([0, 0, 0, 0, 5, 15, 20, 21, 21, 21], dtype=float)}
    row["prediction"] = row["aligned"].copy()
    row["prediction"][0] = 500  # Startup is audit only.
    row["raw"] = row["aligned"] + 40
    row["masks"] = {"Startup": grid == 0, "PreContact": (grid >= 1000) & (grid <= 1200),
                    "Loading": (grid >= 2000) & (grid < 2300), "Arrival": grid == 2300,
                    "Hold_0p2_2p0": grid >= 2400}
    groups = []
    for number, session in enumerate(ids, 1):
        trials = []
        for index, name in enumerate(schedule(number), 1):
            group, _, nominal, *_ = MATRIX[name]
            trial = dict(row, session=session, index=index, trial_id=f"T{index:02}_{name}", nominal_N=nominal,
                         group=group, subgroup=group, hold_last_500ms_median_gf=21.0,
                         hold_last_500ms_median_N=21 * estimator.n_per_gf, watch_frames=120000,
                         current_warn_hit=False, peak_abs_current_raw=800)
            if index == 1:
                trial["prediction"] = row["prediction"].copy()
                trial["prediction"][1:3] = 20
            trials.append(trial)
        # Only the first trial gets the F_min false alarm; the acceptance fixture
        # gives it enough synthetic precontact exposure to keep RMSE below 6 gf.
        for trial in trials:
            trial["prediction"] = np.insert(trial["prediction"], 1, [0.] * 12)
            for key in ("strict", "raw", "aligned", "position"):
                fill = {"strict": True, "raw": 40, "aligned": 0, "position": 15000}[key]
                trial[key] = np.insert(trial[key], 1, [fill] * 12)
            trial["grid"] = np.insert(trial["grid"] + 1200, 1, np.arange(100, 1300, 100))
            trial["grid"][0] = 0
            trial["masks"] = {key: np.insert(mask, 1, [key == "PreContact"] * 12)
                              for key, mask in row["masks"].items()}
        _, date = identity(session)
        groups.append((trials, {"session_id": session, "number": number, "date_local": date.isoformat(),
                                "axis_startup_evidence": "not_verified", "input_sha256": {}}))
    single = combine(groups[:1], criteria, estimator)
    assert single["verdict"] == "PASS" and "pooled" not in single
    report = combine(groups, criteria, estimator)
    assert report["verdict"] == "PASS" and report["pooled"]["trials"] == 32
    audit = report["pooled"]["f_min_audit_only"]["cand_15gf_2ticks"]
    assert audit["precontact_false_positive_rate"]["all"]["positive_trials"] == 2
    assert audit["precontact_false_positive_rate"]["T02_to_T16"]["positive_trials"] == 0
    assert audit["detection_by_nominal_N"]["0.2"]["rate"] == 1
    assert audit["detection_by_nominal_N"]["0.2"]["relative_to_5gf_ms"]["median_ms"] == 10
    assert audit["detection_by_nominal_N"]["0.2"]["relative_to_15gf_ms"]["median_ms"] == 5
    assert trigger(np.asarray([0, 200]), np.asarray([20, 20]), [True, True], 15, 2) is None
    same_day = (groups[1][0], {**groups[1][1], "date_local": groups[0][1]["date_local"]})
    assert combine([groups[0], same_day], criteria, estimator)["verdict"] == "FAIL"
    failed = [dict(t, prediction=np.where(t["masks"]["Hold_0p2_2p0"], t["prediction"] + 9, t["prediction"]))
              for t in groups[1][0]]
    mixed = combine([groups[0], (failed, groups[1][1])], criteria, estimator)
    assert mixed["verdict"] == "FAIL" and mixed["pooled"]["verdict"] == "PASS"
    gates = mixed["sessions"][ids[1]]["gates"]
    assert any(g["role"] == "extreme floor" and g["pass"] for g in gates)
    assert any(g["check"] == "Hold_0p2_2p0 aligned RMSE" and g["role"] == "target" and not g["pass"] for g in gates)
    bad = dict(groups[0][0][0], strict=np.zeros_like(groups[0][0][0]["strict"]))
    assert summarize([bad, *groups[0][0][1:]], criteria, estimator.n_per_gf)["verdict"] == "FAIL"
    print("Single PASS, cross-day 32-trial PASS, same-day FAIL, target/floor and session FAIL preservation passed.")
    print("F_min all/warm false positives, by-force detection, 5/15 gf latency and gap reset passed.")

    with TemporaryDirectory(prefix=".p43_selftest_", dir=ROOT) as directory:
        scratch = Path(directory)
        fixture = scratch / "watch.csv"
        fixture.write_bytes(b"native capture")
        sha = hashlib.sha256(fixture.read_bytes()).hexdigest()
        assert checked_input(scratch, fixture.name, sha) == b"native capture"
        fixture.write_bytes(b"tampered capture")
        must_reject(lambda: checked_input(scratch, fixture.name, sha), "SHA-256 mismatch")
        must_reject(lambda: checked_input(scratch, fixture.name, ""), "Missing SHA-256")
        must_reject(lambda: manifest_fields(b"sha256.watch.csv=a\nsha256.watch.csv=b\n"), "Duplicate manifest field")
        report_path = write_reports(scratch, ids, report, [t for trials, _ in groups for t in trials])
        assert json.loads(report_path.read_text(encoding="utf-8"))["verdict"] == "PASS"
        assert len(report_path.with_name(report_path.name.replace(".p4_3_val.json", ".p4_3_trials.csv"))
                   .read_text(encoding="utf-8-sig").splitlines()) == 33
    print("Raw input SHA-256, manifest duplication and JSON/Markdown/CSV output passed.")
    print("P4-3 offline self-test passed.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command")
    analyze = commands.add_parser("analyze", help="evaluate one session ID or cross-day S1 and S2 IDs")
    analyze.add_argument("session", nargs="+")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test and args.command:
        parser.error("--self-test is a standalone operation")
    if not args.self_test and (args.command != "analyze" or len(args.session) not in (1, 2)):
        parser.error("use --self-test or analyze with one or two session IDs")
    try:
        estimator = ZRA_ForceEstimator_V1()
        criteria, conversion = load_scoring(estimator)
        if args.self_test:
            self_test(estimator, criteria, conversion)
            return 0
        ids = args.session
        if len(ids) == 2:
            require(tuple(identity(s)[0] for s in ids) == (1, 2), "Use S1 followed by S2")
        # New estimator per session. Within a session, trial and segment resets retain the bias.
        sessions = [analyze_session(ROOT, session, criteria, conversion,
                                    estimator if i == 0 else ZRA_ForceEstimator_V1())
                    for i, session in enumerate(ids)]
        report = combine(sessions, criteria, estimator)
        path = write_reports(ROOT, ids, report, [trial for group, _ in sessions for trial in group])
        print(f"{report['verdict']} {path}")
        return 0 if report["verdict"] == "PASS" else 2
    except (OSError, ValueError, KeyError, csv.Error) as exc:
        print(f"FAIL [integrity] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
