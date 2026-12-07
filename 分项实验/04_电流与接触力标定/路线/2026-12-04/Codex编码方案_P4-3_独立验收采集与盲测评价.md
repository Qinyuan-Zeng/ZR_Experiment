# Codex 编码方案：P4-2 冻结推理接口与 P4-3 跨会话独立验收（`Z-P4-3-VAL-01`）

- **日期**：2026-12-07
- **所属阶段**：第四阶段 · 电流与接触力标定（`分项实验/04_电流与接触力标定/`）
- **协议 ID**：`Z-P4-3-VAL-01`（独立盲测验收，计划分 2 趟独立会话：当日 `val_s1` 16 条 + 次日跨日 `val_s2` 16 条，各自独立分析并支持双会话汇总）
- **状态**：已获用户确认（2026-12-07 确认 P4-2 线性模型冻结、P4-3 分相位门槛、`val_s1 / val_s2` 两趟独立验收、`F_min` 作为非否决审计项）
- **前置冻结输入（严禁修改，运行脚本必须硬校验以下 SHA-256）**：
  - P4-2 冻结估力模型：[p4_2_force_model_v1.json](../../models/p4_2_force_model_v1.json)（SHA-256 `eb0253d417c2773af2f2ae733bf4836c554c70bc6dce2bfd1b7a95c2727f52b7`）
  - P4-3 冻结评分标准：[Z-P4-3-VAL-01_冻结评分标准_20261207.json](../../models/Z-P4-3-VAL-01_冻结评分标准_20261207.json)（SHA-256 `c306e724ae60748f0c4f099ea4906f8cbe48ed4cde6a25618273ebb6f2dc5bf3`）
  - P4-0 测量链路参数：[p4_0_ai_link_v1.json](../../models/p4_0_ai_link_v1.json)（SHA-256 `decf8526bf0dd3504e95960cdb3e0fdbeb37c98476dc9f94d1a96fb2dee62e4d`）
  - 第三阶段 V2.0 封条：[freeze_seal.json](../../../03_摩擦与残差补偿/空载基准_V2/freeze/freeze_seal.json)（SHA-256 `0b222aabb847e384e6cb6eb0253cda73889dce1b1e12ec553c3185b6998c8587`）

---

## 1. 任务目标与交付清单

在 **不发起任何实机运动或实机读卡** 的前提下，仅在 `e:\A_ZQY\ZR_Experiment\分项实验\04_电流与接触力标定\` 内完成以下 3 项交付并通过离线编译与自测：

1. **C++ 独立验收采集入口**：`src/p4_3_independent_val.cpp`
   - 接入 [ZRForceAcquisition.vcxproj](../../ZRForceAcquisition.vcxproj) 的 `EntryPoint=p4_3_independent_val`，目标名 `ZRP4IndependentVal`，保留 `DelayLoadDLLs=gts.dll`，同时配置 `Release|x64` 与 `Debug|x64`（输出至 `bin/x64/Release/p4_3_independent_val/ZRP4IndependentVal.exe`）；
   - 直接复用 [p4_1_loaded_dev.cpp](../../src/p4_1_loaded_dev.cpp) 已经实机验证通过的全部底座（6 通道 50 μs Watch、PVT 表 1 与 `GTN_PrfTrap` 恢复、`endpointEncoderTolerance` 10/25 pulse、`holdMargin = 5 ms`、配置后校验 `running.threshold >= watchReadCapacity`、`previousMonitor` 显式重置、`pauseIfInteractive()`）；
   - 双击 EXE 提供交互菜单（零命令行参数）：
     - `1`：**独立验收会话 S1（`val_s1`，16 条，乱序种子 `20261207`）**
     - `2`：**独立验收会话 S2（`val_s2`，16 条，跨日独立乱序种子 `20261208`）**
     - `0` / `q`：退出
   - 支持离线 `--plan` 与 `--self-test`（零 SDK 调用）。
2. **标准因果估力推理接口**：`scripts/p4_2_force_inference.py`
   - 仅依赖 Python 标准库（纯 `json / hashlib / importlib / pathlib`），面向 P4-3 盲评与第五阶段直接复用；
   - 提供 `ZRA_ForceEstimator_V1` 类：初始化时硬校验 `p4_2_force_model_v1.json`、`freeze_seal.json`、`Z-V2-MODEL-01_frozen_model.json`、`v2_frozen_inference.py` 的 SHA-256；提供 `reset(prev_return_dir, pre_hold_s)` 与 `step(encoder_history, planner_position_history, planner_velocity_history, current_feedback_raw, *, contact_risk=False)`，返回 `F_hat_gf`, `F_hat_N`, `I0_hat_raw`, `residual_raw`, `anchor_bias`, `strict_position`, `strict_speed`, `strict_domain`, `strict_reference`, `history_known`；
   - 支持 `--self-test`（验证 SHA-256 硬校验、因果步进、`contact_risk` 锁存与同启动继承）。
3. **P4-3 独立验收零重拟合盲评脚本**：`scripts/p4_3_val_evaluate.py`
   - 严格调用 `p4_2_force_inference.py`（**严禁任何重拟合或调参**），硬校验 `Z-P4-3-VAL-01_冻结评分标准_20261207.json` 与所有原始输入文件 SHA-256；
   - 支持**单会话评价**（`analyze <session_s1>`，供当日 S1 与次日 S2 各自独立出报告）以及**双会话跨日汇总评价**（`analyze <session_s1> <session_s2>`，分别输出每会话达标判定、跨会话偏置/RMSE 对比及两会话合并 32 条总评）；
   - 严格按 `Z-P4-3-VAL-01_冻结评分标准_20261207.json` 输出自动 PASS/FAIL 判定（含目标值 / 极值底线）、原始与 `+486` 帧对齐双口径分相位表、按工况/按标称力档（附实测保持末 500 ms 中位力）拆解，以及非否决的 `$F_{\min}$` 候选审计（`cand_15gf_2ticks` 与 `cand_20gf_1tick` 的全试次与热身后 `T02～T16` 虚警率、各力档检出率及相对对齐 `5 gf / 15 gf` 真值的触发滞后 `ms`）；
   - 输出 `results/<session_or_pool>.p4_3_val.json`、`.p4_3_val.md`、`.p4_3_trials.csv`，并支持 `--self-test`。

> **严禁事项**：严禁触发实机读卡/Watch/轴运动；严禁写 `C:` 盘；严禁修改已有冻结 JSON/NPZ/封条文件。

---

## 2. P4-3 独立验收工况矩阵（每会话 16 条，未见速度 + 未见中间力档）

### 2.1 统一参数与保护边界
- 停泊 / 起步 / 退回位：`parkPulse = 10500`；接触风险锁存线：`contactRiskPulse = 16000`；退回 TRAP：`5 mm/s, 100 mm/s²`；
- 位置硬上限：`maxPositionPulse = 18450`；
- 速度监控上限：**`maxSpeed = 12.50 mm/s`**（`speedMargin = 0.15`，覆盖 `12 mm/s` TRAP 与 `10.62 mm/s` PVT；停距余量约 `1,223 pulse`，`[10500 - 1223, 18450 + 1223] = [9277, 19673] ⊂ [0, 25000]`）；
- 力/AI 硬停轴：`hardAdcV = 3.70 V`（2 帧连续）；电流预警：`1,333 raw (1.60 A)`、硬停轴：`1,500 raw (1.80 A)`（2 帧连续）；跟随误差：`500 pulse`；看门狗：`50 ms`；
- 编码器到位/保持容差：空载（`≤ 16000`）`10 pulse`，带载（`> 16000`）`25 pulse`；规划容差独立严格保持（PVT 切换前 `1 pulse`）；`timedHold` 保底 `+5 ms`。

### 2.2 16 条唯一工况定义（每会话 `val_s1 / val_s2` 各跑 1 遍）

| 工况 ID | 组别 | 模式 | 段 1（`10500 → s1`） | 段 2（`s1 → target`，21 节点五次 PVT） | 标称力 (N) | 目标脉冲 | 保持 (ms) | V2.0 域核查摘要 |
| :--- | :---: | :---: | :--- | :--- | :---: | :---: | :---: | :--- |
| `V0_v6` | V0 | TRAP | `10500→16000`, `6 mm/s`, `180 mm/s²` | — | `0.0` | `16000` | `2000` | 自由巡航 `883 ms` |
| `V0_v12` | V0 | TRAP | `10500→16000`, `12 mm/s`, `250 mm/s²` | — | `0.0` | `16000` | `2000` | **每会话第 1 条（热身锚定）**，巡航 `410 ms` |
| `V1_0p2N_v6` | V1 | TRAP | `10500→16730`, `6 mm/s`, `180 mm/s²` | — | `0.2` | `16730` | `2500` | 真实约 `~20 gf` 校准位，减速 `16630 > 16000` |
| `V1_1p0N_v6` | V1 | TRAP | `10500→17179`, `6 mm/s`, `180 mm/s²` | — | `1.0` | `17179` | `2500` | 巡航 `900 ms` |
| `V1_1p5N_v6` | V1 | TRAP | `10500→17494`, `6 mm/s`, `180 mm/s²` | — | `1.5` | `17494` | `2500` | 未见中间力档 |
| `V1_2p5N_v6` | V1 | TRAP | `10500→18032`, `6 mm/s`, `180 mm/s²` | — | `2.5` | `18032` | `2500` | 未见中间力档 |
| `V1_3p0N_v6` | V1 | TRAP | `10500→18266`, `6 mm/s`, `180 mm/s²` | — | `3.0` | `18266` | `2500` | 满载边界 |
| `V1_0p2N_v12` | V1 | TRAP | `10500→16730`, `12 mm/s`, `250 mm/s²` | — | `0.2` | `16730` | `2500` | 巡航 `434 ms`，减速 `16442 > 16000` |
| `V1_1p0N_v12` | V1 | TRAP | `10500→17179`, `12 mm/s`, `250 mm/s²` | — | `1.0` | `17179` | `2500` | 未见高速 `12 mm/s` |
| `V1_1p5N_v12` | V1 | TRAP | `10500→17494`, `12 mm/s`, `250 mm/s²` | — | `1.5` | `17494` | `2500` | 未见中间力档 + 高速 |
| `V1_2p5N_v12` | V1 | TRAP | `10500→18032`, `12 mm/s`, `250 mm/s²` | — | `2.5` | `18032` | `2500` | 未见中间力档 + 高速 |
| `V1_3p0N_v12` | V1 | TRAP | `10500→18266`, `12 mm/s`, `250 mm/s²` | — | `3.0` | `18266` | `2500` | 满载边界 + 高速 |
| `V2_1p5N_pvt` | V2 | SEG_PVT | `10500→16000`, `10 mm/s`, `200 mm/s²` | `16000→17494`, `T=350 ms` (`dt=17.5 ms`) | `1.5` | `17494` | `2500` | 均速 `4.27` / 峰速 `8.00` / 峰加 `70.4` |
| `V2_2p5N_pvt` | V2 | SEG_PVT | `10500→16000`, `10 mm/s`, `200 mm/s²` | `16000→18032`, `T=400 ms` (`dt=20 ms`) | `2.5` | `18032` | `2500` | 均速 `5.08` / 峰速 `9.53` / 峰加 `73.3` |
| `V2_3p0N_pvt` | V2 | SEG_PVT | `10500→16000`, `10 mm/s`, `200 mm/s²` | `16000→18266`, `T=400 ms` (`dt=20 ms`) | `3.0` | `18266` | `2500` | 均速 `5.67` / 峰速 `10.62` / 峰加 `81.8` |
| `V3_0p2_3p0N_pvt` | V3 | PRELOAD_PVT | `10500→16730`, `6 mm/s`, `180 mm/s²` | `16730→18266`, `T=400 ms` (`dt=20 ms`) | `3.0` | `18266` | `2500` | 均速 `3.84` / 峰速 `7.20` / 峰加 `55.4` |

### 2.3 排程与会话命名
- 会话 ID：`Z-P4-3-VAL-S1_<YYYYMMDD-HHMMSS_mmm_pid>`（菜单 `1`）与 `Z-P4-3-VAL-S2_<YYYYMMDD-HHMMSS_mmm_pid>`（菜单 `2`）；
- 每会话第 1 条固定为 `V0_v12`（空载热身锚定），其余 15 条分别用固定确定性种子 `20261207`（S1）与 `20261208`（S2）+ 手写 Fisher-Yates 打乱，确保两趟顺序不同且跨编译器 100% 复现；
- 文件组织完全沿用 P4-1 规范（`manifest/<sid>.txt`、`data/raw/<sid>.trials.csv`、`.monitor.csv`、`<sid>/<trial_id>.{watch,batches,events}.csv`）。

---

## 3. 离线验收标准（Codex 交付前必须全部通过）

1. `MSBuild` 编译 `ZRForceAcquisition.vcxproj` 的 `EntryPoint=p4_3_independent_val` 在 **`Release|x64` 与 `Debug|x64` 均 0 Error**（保留 `DelayLoadDLLs=gts.dll`）；
2. `ZRP4IndependentVal.exe --plan` 与 `--self-test` 在 Release/Debug 均以返回码 `0` 通过（验证 S1/S2 16 条排程不同、全部 V2.0 域与 21 节点 Hermite 通过、`maxSpeed=12.50` 与保护边界通过）；
3. `python scripts/p4_2_force_inference.py --self-test` 与 `python scripts/p4_3_val_evaluate.py --self-test` 均返回 `0`（验证真实加载 4 份冻结 JSON/封条及 SHA-256 篡改拒绝、单会话评价、双会话合并评价、门槛 PASS/FAIL 判定及 `F_min` 检出率/虚警率/滞后审计）；
4. 确认无遗留临时构建目录、无 `C:` 盘写入、未改动任何既有冻结文件。
