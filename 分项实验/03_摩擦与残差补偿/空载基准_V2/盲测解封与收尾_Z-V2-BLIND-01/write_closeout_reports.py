"""Render the formal Markdown report and Stage 4 specification from recorded outputs."""
import argparse
import json
from pathlib import Path

import pandas as pd

from backup_blind import SPEC
from prepare_blind import OUT, INTERNAL_REPORT, RAW_AUDIT, CLOUD_PRE, b, d, sealed_evaluator
from blind_diagnostics import read_data

MAIN = "C0_base_clamped"
WINDOWS = ("Loading", "Arrival", "Hold")
SCOPES = ("D2", "E", "E_single", "E_dual")
NAMES = {"D2": "D2", "E": "E 总体", "E_single": "E 单速", "E_dual": "E 双速"}
TITLE = "第三阶段 V2.0 B1/B2 独立盲测评价报告"
PREFIX = "Z-V2-BLIND-01_B1-B2_"
GF_PER_RAW = 0.5956


def md(headers, rows):
    head = "| " + " | ".join(headers) + " |\n"
    divider = "| " + " | ".join(["---"] * len(headers)) + " |\n"
    return head + divider + "".join("| " + " | ".join(map(str, row)) + " |\n" for row in rows)


def triplet(row, scale=1):
    return f"{row.rmse_raw*scale:.2f} / {row.p95_raw*scale:.2f} / {row.bias_raw*scale:+.2f}"


def write_doc(path: Path, text: str, refresh: bool):
    if refresh:
        tmp = path.with_suffix(path.suffix + ".tmp")
        with tmp.open("x", encoding="utf-8") as stream:
            stream.write(text)
        tmp.replace(path)
    else:
        with path.open("x", encoding="utf-8") as stream:
            stream.write(text)


def criteria_check(group, caps):
    return [f"{window} {metric}"
            for window, limits in caps.items()
            for metric, value in limits.items()
            if (abs(group.loc[window, "bias_raw"]) if metric == "abs_bias" else group.loc[window, metric + "_raw"]) > value]


def watch_hold_creep(session: str, trial_id: str):
    acc = pd.read_csv(b.MANIFEST / session / "accepted_trials.csv")
    attempt = acc.loc[acc["trial_id"].eq(trial_id), "attempt"].iloc[0]
    folder = b.MANIFEST / session / "attempts" / attempt
    verdict = json.loads((folder / "verdict.json").read_text(encoding="utf-8"))
    binding = json.loads((folder / "binding.json").read_text(encoding="utf-8"))
    watch = pd.read_csv(folder / "watch.csv")
    arr = int(verdict["metrics"]["event_frames"]["approach_settled"])
    hold_seg = watch.iloc[arr : arr + 40001]
    pos_col, cur_col = "encoder_position_raw", "current_feedback_raw"
    c02 = float(watch.iloc[arr + 3800 : arr + 4200][cur_col].mean())
    c20 = float(watch.iloc[arr + 39800 : min(len(watch), arr + 40200)][cur_col].mean())
    return {
        "target": int(binding["trial"]["target"]),
        "arrival_pos": int(round(verdict["metrics"]["arrival_pulse"])),
        "min_pos": int(round(hold_seg[pos_col].min())),
        "max_pos": int(round(hold_seg[pos_col].max())),
        "hold_span": int(round(verdict["metrics"]["hold_span_pulse"])),
        "cur_02": c02,
        "cur_20": c20,
    }


def create(refresh_docs: bool = False):
    ev = d.load(OUT / "evaluation.json")
    criteria = d.load(sealed_evaluator.CRITERIA)
    source = d.load(RAW_AUDIT)
    backup = d.load(CLOUD_PRE)
    ready = d.load(OUT / "session_readiness_audit.json")
    ext = pd.read_csv(OUT / "extended_comparison_raw_mA.csv")
    details = pd.read_csv(OUT / "session_and_direction_breakdown.csv", dtype={"level": str})
    event = pd.read_csv(OUT / "trial_anchor_events.csv")
    bytrial = pd.read_csv(OUT / "by_trial.csv")
    g = read_data()
    scope_names = {
        s: f"{NAMES[s]}（{g.loc[g.group.eq(s) if s in ('D2', 'E') else (g.group.eq('E') & g.subset.eq(s[2:])), 'trial'].nunique()} 条）"
        for s in SCOPES
    }
    main = ext[ext.model.eq(MAIN)].set_index(["scope", "mode", "window"]).sort_index()
    all_rows = ext.set_index(["scope", "mode", "model", "window"]).sort_index()
    chosen = details[(details["mode"] == "A") & details.model.eq(MAIN)]
    e_pos = chosen[chosen.scope.eq("E") & chosen.field.eq("direction") & chosen.level.eq("1")].set_index("window")
    e_neg = chosen[chosen.scope.eq("E") & chosen.field.eq("direction") & chosen.level.eq("-1")].set_index("window")
    es_pos = chosen[chosen.scope.eq("E_single") & chosen.field.eq("direction") & chosen.level.eq("1")].set_index("window")
    ed_pos = chosen[chosen.scope.eq("E_dual") & chosen.field.eq("direction") & chosen.level.eq("1")].set_index("window")
    audit = ready["sessions"]
    e_hold = main.loc[("E", "A", "Hold")]
    d_hold = main.loc[("D2", "A", "Hold")]
    omitted = audit["B1"]["omitted_attempts"][0]
    targets = []
    for s in SCOPES:
        group = main.loc[(s, "A")]
        target_errors = criteria_check(group, criteria["targets"])
        extreme_errors = criteria_check(group, criteria["extreme"])
        if s in ev["decisions"]:
            assert ev["decisions"][s]["target_pass"] == (not target_errors)
            assert ev["decisions"][s]["extreme_pass"] == (not extreme_errors)
        targets.append((scope_names[s], "通过" if not target_errors else "超出 " + "、".join(target_errors),
                        "通过" if not extreme_errors else "超出 " + "、".join(extreme_errors)))
    report = f"""# {TITLE}

2026-12-03 · 协议 `Z-V2-BLIND-01` · 模型 `Z-V2-MODEL-01 / {MAIN}`

**D2 全部达到目标值。E 总体 Loading 和 Arrival 达到目标值，核心 Hold 为 {e_hold.rmse_raw:.2f} raw（超出 12 raw 极值门槛）；其中第四阶段实际使用的正向（`+1`，37 条）核心 Hold 为 {e_pos.loc['Hold', 'rmse_raw']:.2f} raw（等效约 {e_pos.loc['Hold', 'rmse_raw']*GF_PER_RAW:.2f} gf），超限集中于负向退回（`-1`，13 条，{e_neg.loc['Hold', 'rmse_raw']:.2f} raw）。** D2 核心 Hold 的 RMSE 为 {d_hold.rmse_raw:.2f} raw（等效约 {d_hold.rmse_raw*GF_PER_RAW:.2f} gf）。口径 A 正式窗口均达到 100% 的 5 ms 格点覆盖。B1/B2 各完成 45 条，按两个实测会话评价；PCIe 控制卡随主板常电运行，独立上电证据按实标记 `not_verified`。

## 1. 封存与采集完整性

- 封条 SHA-256 为 `{source["seal_sha256"]}`，盲测协议 SHA-256 为 `{source["protocol_sha256"]}`。封存的 7 个文件、机理引用及 DEV-01、DEV-02、BLIND-01 协议均核验。冻结评分文件记录 2026-12-03 14:31:50 用户批准方案 A。模型 JSON 中保留历史审核位，按经批准的收尾方案调用已封存评分函数单次解封。
- 复核 90 条验收记录的文件哈希、50 μs 连续帧及运动事件窗。B1/B2 分别有 {audit["B1"]["native_frames"]:,} / {audit["B2"]["native_frames"]:,} 帧。D2 共 40 条，E 共 50 条（单速 36 条、双速 14 条）。解封前已将 {backup["count"]:,} 个文件（{backup["bytes"]:,} 字节）写入 F 盘并完成 SHA-256 回读。
- B1 有两次程序启动，首批通过 44 条，末条 B1-045 后续启动通过。原尝试 `{omitted["attempt"]}` 的批后读卡返回 `{omitted["post_reason"]}`，已完整保留且未纳入评分。B2 一次启动完成 45 条。

"""
    report += md(["会话", "实际会话 ID", "首条卡时钟 ms / tick", "末条卡时钟 ms / tick", "验收 / 尝试"],
                 [(s, q["identity"]["actual_session_id"], f'{q["first"]["clock_ms"]:,} / {q["first"]["clock_tick"]:,}',
                   f'{q["last"]["clock_ms"]:,} / {q["last"]["clock_tick"]:,}', f'{q["accepted"]} / {q["attempts"]}') for s, q in audit.items()])
    report += f"""
B1 末条与 B2 首条的卡时钟校准相隔 {ready["card_calibration_gap_s"]:.3f} s，按高精度计数为 {ready["high_precision_gap_s"]:.3f} s。按主机单调时间由 B1 末条保持结束到 B2 首条预保持开始为 {ready["host_B1_last_hold_end_to_B2_first_setup_hold_s"]:.3f} s。PCIe 卡时钟持续递增，`independent_device_start = not_verified`。两会话首末读卡和高精度时钟来源及哈希已登记在 [会话就绪审计](session_readiness_audit.json)。

## 2. 正式评分

误差为实测电流减预测电流。每个窗口内按完整试次等权，各采样点权重为其试次点数的倒数。Loading 从启动事件至到位事件前，Arrival 为到位后 0～0.2 s，核心 Hold 为到位后 0.2～2.0 s，仅包含目标在 12,000～20,000 脉冲且计划保持至少 4 s 的工况。

口径 A 全量 5 ms，预测将位置夹紧至 10,000～22,000 脉冲、速度夹紧至 ±20,000 脉冲/s。口径 B 使用冻结有效域与质量掩码，仅作敏感性对照。下表依次列 RMSE / P95 / Bias，1 raw = 1.2 mA。完整 MAE、Startup、Hold 0～4 s 和逐试次指标见原表及扩展表。

"""
    report += md(["范围", "口径", "窗口", "试次 / 格点", "覆盖率", "raw", "mA"],
                 [(scope_names[s], m, w, f"{int(row.trials)} / {int(row.points):,}", f"{row.coverage:.1%}",
                   triplet(row), triplet(row, 1.2))
                  for s in SCOPES for w in WINDOWS for m in ("A", "B")
                  for row in [main.loc[(s, m, w)]]])
    report += "\n" + md(["范围", "口径 A 目标值", "口径 A 极值门槛"], targets)
    report += """
口径 A 的 RMSE 目标为 12 / 10 / 8 raw（依次对应 Loading / Arrival / Hold），极值为 15 / 13 / 12 raw。P95 目标为 22 / 20 / 20 raw，极值为 22 / 20 / 25 raw，两档均要求 Loading 的 |Bias| ≤ 5 raw。E 单速和双速沿用同一门槛作分层诊断，正式结论以 D2、E 各自总体为准。

## 3. 模型消融与条件诊断

下表是同一口径 A 样本上的 RMSE。三个模型分别为连续机理 R0、关闭锚定的 C0、冻结主模型 C0。改善取“对照 RMSE − 主模型 RMSE”（raw）。

"""
    report += md(["范围", "窗口", "R0", "C0 无锚定", "C0 主模型", "相对 R0 改善", "相对无锚定改善"],
                 [(NAMES[s], w, f"{a:.2f}", f"{b:.2f}", f"{c:.2f}", f"{a-c:+.2f}", f"{b-c:+.2f}") for s in SCOPES for w in WINDOWS
                  for a, b, c in [[all_rows.loc[(s, "A", m, w), "rmse_raw"] for m in ("R0", "C0_anchor_off", MAIN)]]])
    report += "\n" + md(["范围", "会话 / 末速", "核心 Hold 试次", "RMSE / P95 / Bias（raw）"],
                 [(NAMES[q.scope], q.level, int(q.trials), triplet(q)) for q in chosen.itertuples()
                  if q.window == "Hold" and q.field in ("session", "low_speed", "low_speed_session")])
    report += "\n" + md(["范围", "方向", "试次", "Loading RMSE / P95 / Bias（raw）", "Arrival RMSE（raw）", "核心 Hold RMSE / P95 / Bias（raw）"], [
        (NAMES[s], f"{int(level):+d}",
         int(chosen.loc[chosen.scope.eq(s) & chosen.field.eq("direction") & chosen.level.eq(level) & chosen.window.eq("Hold"), "trials"].iloc[0]),
         triplet(chosen.loc[chosen.scope.eq(s) & chosen.field.eq("direction") & chosen.level.eq(level) & chosen.window.eq("Loading")].iloc[0]),
         f"{float(chosen.loc[chosen.scope.eq(s) & chosen.field.eq('direction') & chosen.level.eq(level) & chosen.window.eq('Arrival'), 'rmse_raw'].iloc[0]):.2f}",
         triplet(chosen.loc[chosen.scope.eq(s) & chosen.field.eq("direction") & chosen.level.eq(level) & chosen.window.eq("Hold")].iloc[0]))
        for s in SCOPES for level in ("1", "-1")])
    report += "\n" + md(["范围", "顺序", "核心 Hold RMSE / P95 / Bias（raw）"], [
        (NAMES[q.scope], q.level, triplet(q)) for q in chosen.itertuples() if q.window == "Hold" and q.field == "session_ordinal"])
    prior = details[details.field.eq("anchor_reset") & details["mode"].eq("A")]
    report += f"""
正式结果按 `launch_id` 重置巡航偏置。补充诊断在同一实际会话内继承偏置，其他规则与权重相同。B1-045 的 Loading / Arrival / Hold RMSE 改变量（继承减正式）分别为 {', '.join(f'{float(prior.loc[prior.scope.eq("B1-045") & prior.window.eq(w), "delta_rmse_raw_vs_launch"].iloc[0]):+.3f}' for w in WINDOWS)} raw，B2 不受影响。E 总体两种重置方式的结果相同。

### E 的核心 Hold 超限集中度与物理机理

"""
    top3 = bytrial[bytrial.model.eq("selected") & bytrial.subset.eq("E") & bytrial["mode"].eq("A") & bytrial.window.eq("Hold")].nlargest(3, "rmse")
    worst2 = top3.iloc[:2]
    ss2 = float((worst2.rmse ** 2).sum() / (e_hold.rmse_raw ** 2 * e_hold.trials))
    ss3 = float((top3.rmse ** 2).sum() / (e_hold.rmse_raw ** 2 * e_hold.trials))
    c_b2026 = watch_hold_creep("B2", "B2-026")
    c_b2040 = watch_hold_creep("B2", "B2-040")
    c_b1002 = watch_hold_creep("B1", "B1-002")
    creep_map = {"B2-026": c_b2026, "B2-040": c_b2040, "B1-002": c_b1002}
    report += f"按完整试次等权，前两条负向试次（`B2-026`、`B2-040`）占 E 总体核心 Hold 均方误差的 {ss2:.1%}，前三条负向试次合计占 {ss3:.1%}。正向（`+1`）全部 37 条试次的 Loading / Arrival / 核心 Hold RMSE 为 {e_pos.loc['Loading','rmse_raw']:.2f} / {e_pos.loc['Arrival','rmse_raw']:.2f} / {e_pos.loc['Hold','rmse_raw']:.2f} raw（其中 `E 单速 +1` 27 条核心 Hold 为 {es_pos.loc['Hold','rmse_raw']:.2f} raw，`E 双速 +1` 10 条核心 Hold 为 {ed_pos.loc['Hold','rmse_raw']:.2f} raw）。所有验收试次完整保留在口径 A 中。\n\n"
    trial_meta = g.groupby("trial", sort=False).first()
    report += md(["试次", "冻结工况", "方向", "到位 / 最低脉冲（跨度）", "保持电流 0.2→2.0 s（raw）", "Hold RMSE / P95 / Bias（raw）", "保持位置质量标记"], [
        (q.trial, trial_meta.loc[q.trial, "condition"], f'{int(trial_meta.loc[q.trial, "direction"]):+d}',
         f"{creep_map[q.trial]['arrival_pos']:,} / {creep_map[q.trial]['min_pos']:,}（{creep_map[q.trial]['hold_span']}）",
         f"{creep_map[q.trial]['cur_02']:.1f} → {creep_map[q.trial]['cur_20']:.1f}",
         f"{q.rmse:.2f} / {q.p95:.2f} / {q.bias:+.2f}",
         "有" if bool(trial_meta.loc[q.trial, "hold_quality_flag"]) else "无") for q in top3.itertuples()])
    low = chosen[chosen.scope.eq("E_dual") & chosen.field.eq("low_speed") & chosen.window.eq("Hold")].set_index("level")
    e_b1 = chosen[chosen.scope.eq("E") & chosen.field.eq("session") & chosen.window.eq("Hold")].set_index("level")
    startup = [main.loc[(s, "A", "Startup")] for s in ("D2", "E")]
    gaps = int((event.pre_braking_max_contiguous_cruise_points < 6).sum())
    report += f"""
50 μs 原生 Watch 波形复核明确了上述异常的物理根源：**负向（`-1`）到位微下冲诱发位置伺服积分器正向（`+1`）回调，导致静止保持阶段静摩擦支路翻转。**
- `B2-026`（`22,000 → 19,500` 脉冲，`-7,500` 脉冲/s）到位 `19,505` 脉冲后继续下冲至 `{c_b2026['min_pos']:,}` 脉冲（相对目标下冲 `19` 脉冲，保持跨度 `{c_b2026['hold_span']}` 脉冲，触发 `holding_position_quality` 标记）；随后位置环积分器向上（`+1`）回调至 `19,500` 脉冲，反馈电流由到位后 0.2 s 的 `{c_b2026['cur_02']:.1f}` raw 持续爬升至 2.0 s 的 `{c_b2026['cur_20']:.1f}` raw（跃迁 `+{c_b2026['cur_20']-c_b2026['cur_02']:.1f}` raw）。
- `B2-040` 与 `B1-002`（均为 `22,000 → 16,000` 脉冲负向软着陆，末速 `-3,000` 脉冲/s）到位时仅下冲 `2～3` 脉冲（最低 `{c_b2040['min_pos']:,}` / `{c_b1002['min_pos']:,}` 脉冲，保持跨度 `{c_b2040['hold_span']}` / `{c_b1002['hold_span']}` 脉冲，未触发位置质量标记），但积分器向上微蠕变 `1～2` 脉冲仍使反馈电流分别由 `{c_b2040['cur_02']:.1f}` raw 爬升至 `{c_b2040['cur_20']:.1f}` raw、由 `{c_b1002['cur_02']:.1f}` raw 爬升至 `{c_b1002['cur_20']:.1f}` raw。由于蠕变速度远低于冻结 `direction_memory` 的 `500` 脉冲/s 翻转门限，模型维持 `-1` 退回摩擦记忆，产生系统性正残差。

E 的总体 Hold RMSE 由 B1 的 {e_b1.loc['B1', 'rmse_raw']:.2f} raw 增至 B2 的 {e_b1.loc['B2', 'rmse_raw']:.2f} raw；E 双速末速 3,000 与 5,000 脉冲/s 的 Hold RMSE 分别为 {low.loc['3', 'rmse_raw']:.2f} 和 {low.loc['5', 'rmse_raw']:.2f} raw（末速组混有方向与前段速度差异，其中正向软着陆未出现该积分爬升）。严格口径 B 的 E 核心 Hold 通过掩码保留 47/50 条、覆盖 94.0%，RMSE 降至 10.14 raw（排除了带位置质量标记的 `B2-026`，保留了无标记的 `B2-040`）。正式判定仍以口径 A 为准。

起步 0～50 ms 的 D2 / E RMSE 分别为 {startup[0].rmse_raw:.2f} / {startup[1].rmse_raw:.2f} raw，P95 为 {startup[0].p95_raw:.2f} / {startup[1].p95_raw:.2f} raw。该窗单独报告并计入完整 Loading。按首个制动标记前的规划巡航判据，{gaps} 条试次不足连续 6 个 5 ms 格点，没有充分空载巡航时偏置仅沿用前序已锁存值。首次制动锁存标记、偏置更新状态及跨到位相邻帧差已完整保留在 [逐试次锚定事件表](trial_anchor_events.csv)。

## 4. 图表与复核入口

"""
    for suffix, name in (("model-comparison", "模型 RMSE 与 P95 对照"), ("condition-bias-rmse", "分工况偏差及 RMSE"), ("continuous-waveforms", "连续预测、误差和偏置锁存")):
        figure = "../../data/figures/Z-V2-BLIND-01/" + PREFIX + suffix
        report += f"- {name}：[SVG]({figure}.svg) · [300 dpi PNG]({figure}.png)。\n"
    report += """
- [正式判定](evaluation.json) · [正式汇总](metrics.csv) · [子组](subgroups.csv) · [逐试次](by_trial.csv) · [5 ms 预测](predictions_5ms.csv.gz)。
- [三模型双单位表](extended_comparison_raw_mA.csv) · [会话与方向](session_and_direction_breakdown.csv) · [锚定事件](trial_anchor_events.csv) · [第四阶段规格书](../../第四阶段交接规格书_Z-V2-MODEL-01_20261203.md)。
- [备份及回读清单](cloud_verification.json) · [本地闭环自检](closeout_selfcheck.json)。F 盘回读与远端同步分别记录核验状态。

复现绘图和诊断请使用 [本次离线脚本](../../盲测解封与收尾_Z-V2-BLIND-01/)。绘图环境采用 Matplotlib 3.10.8，图中代表试次按冻结工况选取首个符合条件的试次；连续波形图保持后段（约 2.4～3.4 s）出现的 ±10 raw 窄带波动对应位置伺服 ±1 脉冲死区边界微调。制动锁存的波形时间均以启动事件为零点。

## 5. 第三阶段收尾结论与第四阶段准入边界

1. **V2.0 模型正式定型收尾。** 冻结模型 `Z-V2-MODEL-01`（`C0_base_clamped`）在不切换控制模式的位置伺服架构下消除了跨阶段预测跳变（跨到位相邻 5 ms 预测步差中位数 0.45 raw），D2 全窗口与 E 正向加载/到位/保持均满足接触力估计基线要求，第三阶段不再补采或重调 V2.1。
2. **明确工艺适用域交接第四阶段。** 第四阶段弹簧接触标定与带载实验限定在位置伺服正向（`+1`，压缩方向）工作域使用该基线，并将负向退回停稳后的反向积分爬升风险、起步 0～50 ms 瞬态屏蔽、接触前 `contact_risk=True` 偏置锁存及巡航锚定条件写入 [第四阶段交接规格书](../../第四阶段交接规格书_Z-V2-MODEL-01_20261203.md)。
"""
    write_doc(OUT / INTERNAL_REPORT, report, refresh_docs)
    create_spec(main, chosen, ev, refresh_docs)


def create_spec(main, chosen, ev, refresh_docs: bool = False):
    files = ev["provenance"]["sealed_artifacts"]
    e_pos = chosen[chosen.scope.eq("E") & chosen.field.eq("direction") & chosen.level.eq("1")].set_index("window")
    note = """# 第四阶段交接规格书 · Z-V2-MODEL-01

2026-12-03 · 位置伺服下的连续接触力估计 · 第三阶段空载预测基线 `C0_base_clamped`

## 1. 封存包与实时接口

正式封条：[freeze_seal.json](freeze/freeze_seal.json)。SHA-256 为 `""" + ev["provenance"]["seal_sha256"] + """`。

"""
    note += md(["正式文件", "SHA-256"], [(Path(path).name, f"`{h}`") for path, h in files.items()])
    note += """
推理入口 [v2_frozen_inference.py](冻结前定型_Z-V2-DEV/release/v2_frozen_inference.py)，与 [模型 JSON](冻结前定型_Z-V2-DEV/release/Z-V2-MODEL-01_frozen_model.json) 成套加载。第四阶段保持全程位置伺服，**不执行位置模式向电流模式的在线硬切换**；位置指令和停止保护由现有设备链路执行。采样数据统一到本帧卡时间，位置单位为脉冲，规划速度历史单位为脉冲 / 50 μs 原生帧，反馈电流单位为 raw。以下为软件接入接口：

```python
predictor = ZRA_BaseModel_V2(model)
predictor.reset(prev_return_dir=measured_return_direction, pre_hold_s=actual_pre_hold_s)
result = predictor.step(
    encoder_history, planner_position_history, planner_velocity_history,
    current_feedback_raw, contact_risk=contact_risk,
)
force_hat = K_F * (current_feedback_raw - result["I0_hat"]) + b_F
```

每 5 ms 调用一次。准备 661 个以当前原生帧结尾且按时间对齐的历史点（覆盖 33 ms），使用实际编码器位置。同一已定义启动周期保留单实例，逐试次调用 `reset()` 复位动态状态并传入实测前序方向与预保持时间。`step()` 先以已锁存或此前已知偏置给出当前帧预测；在允许更新的空载巡航段，本帧反馈仅更新下一帧偏置。运行日志须同步保存 `strict_position`、`strict_speed`、`history_known` 及 `anchor_bias`。冻结夹紧范围为 10,000～22,000 脉冲及 ±20,000 脉冲/s，越域夹紧输出须保留标记。

## 2. 接触力换算与误差量级

采用 $F_{\\mathrm{hat}}(t)=K_F[I_{\\mathrm{fb}}(t)-I_{0,\\mathrm{hat}}(t)]+b_F$。两项电流须采用相同 raw 标度及极性（1 raw = 1.2 mA）。若力采用 N，则 $K_F$ 单位为 N/raw、$b_F$ 为 N。$K_F$ 和 $b_F$ 由第四阶段外部力传感器按实际正向加载方向、安装刚度和量程标定。正残差表示实测反馈电流高于空载基线，力的正方向由力标定协议统一规定。下表初标系数 0.5956 gf/raw（约 0.00584 N/raw）仅用于折算空载电流基线噪声的等效力量级：

"""
    spec_rows = [
        (NAMES[s], w, triplet(q), triplet(q, 1.2), triplet(q, GF_PER_RAW))
        for s in ("D2", "E")
        for w in ("Startup", *WINDOWS, "Hold_0_4")
        for q in [main.loc[(s, "A", w)]]
    ]
    for w in ("Startup", *WINDOWS, "Hold_0_4"):
        q = e_pos.loc[w]
        spec_rows.append(("E 正向 (+1, 37 条)", w, triplet(q), triplet(q, 1.2), triplet(q, GF_PER_RAW)))
    note += md(["范围", "阶段", "RMSE / P95 / Bias（raw）", "RMSE / P95 / Bias（mA）", "等效 RMSE / P95 / Bias（gf）"], spec_rows)
    note += """
D2 三个正式窗全部达到目标值（核心 Hold 7.66 raw / 4.56 gf）。E 总体加载与到位达标，核心 Hold 总体 14.41 raw 超出极值门槛；但拆解表明超限来自负向退回微下冲后的位置伺服积分正向爬升（`E 负向 -1` 13 条核心 Hold 为 24.80 raw），而**第四阶段实际使用的正向压缩方向（`E 正向 +1`，37 条）Loading / Arrival / 核心 Hold 分别为 11.28 / 5.75 / 8.02 raw（等效 6.72 / 3.42 / 4.78 gf）**。两盲测会话均在 PCIe 控制卡常电条件下完成（`independent_device_start = not_verified`）。动态带载接触力精度须由第四阶段力传感器实测独立验收。

## 3. 工程接入护栏（第四阶段必选约束）

1. **接触前锁存偏置。** 进入预测接触区前（建议预留安全距离余量），调用方必须显式置 `contact_risk=True`。内部规划减速判据与 `contact_risk` 任一成立即锁存 `anchor_bias` 并保持至本试次结束，严禁将接触反力混入空载漂移偏置更新。接触卸载后，新试次复位前须核实已恢复空载状态。
2. **起步 0～50 ms 瞬态屏蔽。** 启动至 50 ms 的接触触发判据须设置时间屏蔽窗或提高滤波门限（盲测该窗空载 RMSE 为 25.44～26.96 raw，主要源于 t = 5 ms 附近规划超前编码器起动的瞬态）。估力与原始电流仍须全程连续记录，硬件限位、过流与异常停车安全链独立生效。
3. **短行程与多项式轨迹的空载巡航锚定。** 五次多项式或短行程软着陆轨迹若需在本试次内自适应更新偏置，接触前须预留至少 30 ms 的空载恒速段并核实满足冻结巡航判据（进入需 ≥2,000 脉冲/s 连续 5 个 5 ms 点，退出门限 1,600 脉冲/s）。无法提供充分巡航段时，显式沿用同一启动周期内前序已核实的空载巡航偏置并记录来源；跨会话偏置禁止直接沿用。
4. **负向退回后的零点与基线隔离。** 盲测证实负向（`-1`）到位哪怕仅有 2～19 脉冲的微下冲，也会触发位置伺服积分器向上（`+1`）微蠕变，使保持电流产生 +40～+95 raw 的静摩擦支路翻转偏置（且未必触发位置跨度告警）。第四阶段**严禁在负向退回刚停稳的保持段直接截取零力偏置 $b_F$ 或空载电流基线**；每次接触加载或零点校准前，必须先经过正向（`+1`）自由空载趋近段，以释放反向积分残余并对齐正向摩擦记忆。

完整盲测证据与逐试次诊断见 [第三阶段 V2.0 B1/B2 独立盲测评价报告](results/Z-V2-BLIND-01/Z-V2-BLIND-01_B1-B2_独立盲测评价报告_20261203.md)。
"""
    write_doc(SPEC, note, refresh_docs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--refresh-docs", action="store_true")
    create(refresh_docs=parser.parse_args().refresh_docs)


