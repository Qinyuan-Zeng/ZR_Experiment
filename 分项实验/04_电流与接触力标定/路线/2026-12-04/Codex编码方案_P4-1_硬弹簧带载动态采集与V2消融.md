# Codex 编码方案：P4-1 硬弹簧带载动态采集与 V2 / MLP 消融（`Z-P4-1-DEV-01`）

- **日期**：2026-12-07
- **所属阶段**：第四阶段 · 电流与接触力标定（`分项实验/04_电流与接触力标定/`）
- **协议 ID**：`Z-P4-1-DEV-01`（开发集；与后续独立验收 `Z-P4-3-VAL-01` 严格分离）
- **状态**：已获用户确认（2026-12-07 确认 32 条矩阵、`1,500 raw / 1.80 A` 电流硬保护线、新增冻结带锚定 MLP 对照、`ZRForceAcquisition.vcxproj` 新入口 `p4_1_loaded_dev`）
- **前置冻结输入**：
  - 测量链路参数：[p4_0_ai_link_v1.json](../../models/p4_0_ai_link_v1.json)（SHA-256 `decf8526bf0dd3504e95960cdb3e0fdbeb37c98476dc9f94d1a96fb2dee62e4d`）
  - 硬弹簧档案：[p4_0_hard_spring_v1.json](../../models/p4_0_hard_spring_v1.json)（SHA-256 `8c2279dc5775329cee5789d5583c1603ad0069e84e00e96beb6c55e5b602baf8`）
  - 第三阶段冻结空载主模型：`Z-V2-MODEL-01`（`C0_base_clamped`，封条 SHA-256 `0b222aabb847e384e6cb6eb0253cda73889dce1b1e12ec553c3185b6998c8587`），推理入口 [v2_frozen_inference.py](../../../03_摩擦与残差补偿/空载基准_V2/冻结前定型_Z-V2-DEV/release/v2_frozen_inference.py)
  - 第三阶段冻结 MLP 对照基线：[mlp_frozen_model.npz](../../../03_摩擦与残差补偿/空载基准_V2/方法对比_MLP基线/results/frozen_baseline/mlp_frozen_model.npz)（主表种子 `43`，另含 `42 / 44`），复用 [train_eval_mlp_baseline.py](../../../03_摩擦与残差补偿/空载基准_V2/方法对比_MLP基线/train_eval_mlp_baseline.py) 与 [anchor_ablation.py](../../../03_摩擦与残差补偿/空载基准_V2/方法对比_MLP基线/anchor_ablation.py) 的特征与锚定逻辑

---

## 1. 任务目标与交付清单

在 **不发起任何实机运动或实机读卡** 的前提下，仅在 `e:\A_ZQY\ZR_Experiment\分项实验\04_电流与接触力标定\` 内完成以下交付，并通过离线编译与自测：

1. **C++ 实机采集入口**：`src/p4_1_loaded_dev.cpp`
   - 接入 [ZRForceAcquisition.vcxproj](../../ZRForceAcquisition.vcxproj) 的 `EntryPoint=p4_1_loaded_dev`，同步更新 `Release|x64` 与 `Debug|x64` 配置（保留 `DelayLoadDLLs=gts.dll`、目标名 `ZRP4LoadedDev`，输出至 `bin/x64/Release/p4_1_loaded_dev/ZRP4LoadedDev.exe`）；
   - 双击 EXE 启动后中文介绍实验目的、点表规模、运动与保护参数，提供交互选择：
     - `1`：**首件安全探针（Pilot，4 条）**（先验证空载、`1.0 N` TRAP、`3.0 N` TRAP、`3.0 N` 五次 PVT 与模式恢复）
     - `2`：**正式 P4-1 开发集（32 条，分 Block 1 / Block 2 各 16 条）**
     - `0` / `q`：退出
   - 支持离线命令 `--plan`（打印全部 Pilot + 32 条开发集的运动学、V2.0 域校核与 PVT 节点摘要，不触碰控制卡）和 `--self-test`（离线验证五次多项式节点生成器、Hermite 段内速度/加速度校验、块内确定性打乱、力/电流/位置硬保护判据、文件名与 manifest 解析，零硬件依赖）；
   - 交互双击启动（`argc == 1`）结束或报错后必须调用 `pauseIfInteractive()` 暂停等待回车，避免窗口闪退。
2. **Python 离线回放与消融分析脚本**：`scripts/p4_1_dev_replay.py`
   - 读取 `Z-P4-1-DEV-01` 会话目录（或 manifest + 逐试次原始文件），严格校验 6 通道 Watch 零断帧、输入 SHA-256、停轴/保持/保护标志与 V2.0 域覆盖；
   - 执行 **五组主对照 + 诊断项** 离线因果回放（`A_static / A0 / A1 / A2 / A_MLP / A_MLP_off / A3`），按 **Block 1 ↔ Block 2 跨块交叉验证** 标定 $(K_F, b_F)$、对比加载段 vs 保持段斜率与线性 vs 二次项，并列输出 **原始未对齐** 与 **`+486` 帧（`24.30 ms`）对齐** 的分相位指标与 $F_{\min}$ 建议；
   - 输出 `results/<session_id>.p4_1_dev.json`、`results/<session_id>.p4_1_dev.md` 及逐试次明细 CSV `results/<session_id>.p4_1_trials.csv`；
   - 支持 `--self-test`（合成无硬件多试次数据集验证 V2 推理调用、冻结 MLP 推理与 `contact_risk` 锁存、对齐偏移、跨块 CV 回归与报告生成）。

> **严禁事项**：
> - 严禁在本轮编码期间调用任何会触发硬件读卡、Watch 或轴运动的实机命令；
> - 严禁向 `C:` 盘写入项目产物、构建临时目录或脚本输出（如需要临时构建目录请放在 `E:` 盘并在完成后清理）；
> - 不修改现有冻结文件（`p4_0_ai_link_v1.json`、`p4_0_hard_spring_v1.json`、`Z-V2-MODEL-01_frozen_model.json`、`mlp_frozen_model.npz`）。

---

## 2. 硬件平台、通道与复用底座

- **平台与通道**（复用 [p4_0_hard_spring_probe.cpp](../../src/p4_0_hard_spring_probe.cpp) 与 `matched_motion.hpp`）：
  - `core = 2`, `axis = 1`, `adcChannel = 1`, `pulsePerMm = 1000`, `corePeriod = 50000 ns (50 μs)`, `ampPerRaw = 0.0012 A/raw`；
  - 6 通道静态 Watch（`WATCH_GROUP_TIMER`, `WATCH_MODE_STATIC`, `interval = 0`）：
    1. `WATCH_VAR_PRF_LOOP (1201, 1, 1)`
    2. `WATCH_VAR_ENC_POS (30000, axis, 1)`
    3. `WATCH_VAR_ATL_TORQUE (61201, axis, 1)`
    4. `WATCH_VAR_PRF_POS (6000, axis, 1)`
    5. `WATCH_VAR_PRF_VEL (6001, axis, 1)`
    6. `WATCH_VAR_AI (33000, adcChannel, 1)`
  - 单试次 Watch 读取容量：`watchReadCapacity = 300000UL`（15 s，单试次实际约 5～8 s 即 `100,000～160,000` 帧）。
- **PVT 执行接口**（严格复用第三阶段已实机验证的 [v2_dev_capture.cpp](../../../03_摩擦与残差补偿/src/v2_dev_capture.cpp#L232-L273) 调用序列）：
  - 固定使用 `pvtTable = 1`；
  - `GTN_PvtTable(core, pvtTable, count, time_ms[], pos_abs_pulse[], vel_pulse_ms[])`：
    - `time_ms` 单位 `ms`，从 `0.0` 严格递增至 `T_ms`；
    - `pos_abs_pulse` 为**绝对脉冲位置**，首节点必须等于当前段起点（实测规划位）、末节点必须等于目标脉冲；
    - `vel_pulse_ms` 单位 `pulse/ms`（即 `mm/s`），首末节点均为 `0.0`；
  - 五次多项式节点公式（$u = t / T \in [0, 1]$，取 `N = 21` 个均匀节点，即 `T=300 ms` 时 `dt=15 ms`、`T=400 ms` 时 `dt=20 ms`，满足已验证的 `4 ≤ N ≤ 48`）：
    $$x(u) = x_0 + \Delta x \,(10u^3 - 15u^4 + 6u^5), \qquad v(u) = \frac{\Delta x}{T_{\mathrm{ms}}}\,(30u^2 - 60u^3 + 30u^4)$$
  - 启动前须复用 `validateSegment` 校验每段三次 Hermite 插值内部速度非负、不超过 `20 pulse/ms`、加速度绝对值不超过 `0.401 pulse/ms²`；
  - 执行序列：`GTN_PrfPvt(core, axis)` → `GTN_PvtTable` → `GTN_PvtTableSelect(core, axis, 1)` → `GTN_SetPvtLoop(core, axis, 1)` → `GTN_GetPvtLoop` 读回校验 `loop == 1` → `GTN_PvtStart(core, axisMask)` → 轮询 `GTN_PvtStatus` 与实时安全监控直到稳定到位 → 完成 `hold` 后调用 **`GTN_PrfTrap(core, axis)`** 恢复 TRAP 模式并校验 `planner == PROFILE_MODE_TRAP`；
  - **重要细节（针对 G3 预压起跑）**：切入 PVT 前的起点到位检查允许编码器容差 `encoderTol = 10 pulse`、规划容差 `plannerTol = 1 pulse`、`|planV| <= velocityTol`；PVT 首节点 `x[0]` 对齐当前读回的 `planner` 脉冲（例如 `16,642.0`），避免切换瞬间阶跃。

---

## 3. 实验矩阵与试次顺序（冻结定义）

### 3.1 统一位置与时间基线
- 空载停泊 / 起步 / 退回位：`parkPulse = 10500`
- 接触风险锁存线：`contactRiskPulse = 16000`
- 统一退回参数：TRAP 回 `10500`，`returnSpeed = 5.0 mm/s`，`returnAcc = 100.0 mm/s²`
- 单试次内部节拍（全程在**单次连续 6 通道 Watch** 内录制，确保回放具备 `>661` 帧因果前史且自带零点回漂检验）：
  - `pre_hold`：`500 ms`（在 `10,500` 静止录制，10,000 帧）
  - **单段试次（G0 / G1）**：TRAP `10500 → targetPulse` → `hold`（G0 为 `2000 ms`，G1 为 `2500 ms`）
  - **两段试次（G2 / G3）**：
    - 段 1：TRAP `10500 → stage1Pulse`（G2 为 `16000`，`10 mm/s, 200 mm/s²`；G3 为 `16642`，`4 mm/s, 150 mm/s²`）
    - `mid_pause`：`500 ms` 静止（在 `stage1Pulse` 停稳后，记录 `mid_pause_begin / end`）
    - 段 2：五次 PVT `stage1Pulse → targetPulse`（`21` 节点）→ `hold`（`2500 ms`）→ 恢复 `GTN_PrfTrap`
  - 退回：`targetPulse → 10500`（TRAP `5 mm/s, 100 mm/s²`）
  - `post_hold`：`500 ms`（在 `10,500` 静止录制，用于检验单试次回零力偏移）
  - 试次间隔：Watch 停采并落盘完成后，再检查静止稳定 ≥ `500 ms`（累计在 `10,500` 静置 ≥ `1.0 s`）进入下一试次。

### 3.2 16 个唯一工况定义（每 Block 各执行 1 次，2 Blocks 共 32 条）

| 工况 ID | 组别 | 模式 | 段 1 参数（`10500 → s1`） | 段 2 参数（`s1 → target`） | 目标力 (N) | 目标脉冲 | 保持 (ms) | V2.0 域核查摘要 |
| :--- | :---: | :---: | :--- | :--- | :---: | :---: | :---: | :--- |
| `G0_v4` | G0 | TRAP | `10500→16000`, `4 mm/s`, `150 mm/s²` | — | `0.0` | `16000` | `2000` | 巡航 `1362 ms`，空载对照 |
| `G0_v10` | G0 | TRAP | `10500→16000`, `10 mm/s`, `200 mm/s²` | — | `0.0` | `16000` | `2000` | 巡航 `525 ms`，空载对照 |
| `G1_0p2N_v4` | G1 | TRAP | `10500→16642`, `4 mm/s`, `150 mm/s²` | — | `0.2` | `16642` | `2500` | `16000` 锁存先于减速 (`16589`) |
| `G1_0p5N_v4` | G1 | TRAP | `10500→16848`, `4 mm/s`, `150 mm/s²` | — | `0.5` | `16848` | `2500` | 同上 |
| `G1_1p0N_v4` | G1 | TRAP | `10500→17179`, `4 mm/s`, `150 mm/s²` | — | `1.0` | `17179` | `2500` | 同上 |
| `G1_2p0N_v4` | G1 | TRAP | `10500→17786`, `4 mm/s`, `150 mm/s²` | — | `2.0` | `17786` | `2500` | 同上 |
| `G1_3p0N_v4` | G1 | TRAP | `10500→18266`, `4 mm/s`, `150 mm/s²` | — | `3.0` | `18266` | `2500` | 同上 |
| `G1_0p2N_v10` | G1 | TRAP | `10500→16642`, `10 mm/s`, `200 mm/s²` | — | `0.2` | `16642` | `2500` | `16000` 锁存先于减速 (`16392`) |
| `G1_0p5N_v10` | G1 | TRAP | `10500→16848`, `10 mm/s`, `200 mm/s²` | — | `0.5` | `16848` | `2500` | 同上 |
| `G1_1p0N_v10` | G1 | TRAP | `10500→17179`, `10 mm/s`, `200 mm/s²` | — | `1.0` | `17179` | `2500` | 同上 |
| `G1_2p0N_v10` | G1 | TRAP | `10500→17786`, `10 mm/s`, `200 mm/s²` | — | `2.0` | `17786` | `2500` | 同上 |
| `G1_3p0N_v10` | G1 | TRAP | `10500→18266`, `10 mm/s`, `200 mm/s²` | — | `3.0` | `18266` | `2500` | 同上 |
| `G2_1p0N_pvt` | G2 | SEG_PVT | `10500→16000`, `10 mm/s`, `200 mm/s²` | Quintic `16000→17179`, `T=300 ms`, `21` 节点 | `1.0` | `17179` | `2500` | 均速 `3.93` / 峰速 `7.37` / 峰加 `75.6` |
| `G2_2p0N_pvt` | G2 | SEG_PVT | `10500→16000`, `10 mm/s`, `200 mm/s²` | Quintic `16000→17786`, `T=400 ms`, `21` 节点 | `2.0` | `17786` | `2500` | 均速 `4.47` / 峰速 `8.37` / 峰加 `64.4` |
| `G2_3p0N_pvt` | G2 | SEG_PVT | `10500→16000`, `10 mm/s`, `200 mm/s²` | Quintic `16000→18266`, `T=400 ms`, `21` 节点 | `3.0` | `18266` | `2500` | 均速 `5.67` / 峰速 `10.62` / 峰加 `81.8` |
| `G3_0p2_3p0N_pvt` | G3 | PRELOAD_PVT | `10500→16642`, `4 mm/s`, `150 mm/s²` | Quintic `16642→18266`, `T=400 ms`, `21` 节点 | `3.0` | `18266` | `2500` | 均速 `4.06` / 峰速 `7.61` / 峰加 `58.6` |

### 3.3 两种运行模式与排程
1. **模式 1 · `pilot_4`（首件安全探针，4 条固定梯度顺序）**：
   - `T01`: `G0_v10`（纯空载验证）
   - `T02`: `G1_1p0N_v4`（中低载低速 TRAP）
   - `T03`: `G1_3p0N_v10`（满载标准速 TRAP，实测动态峰值电流）
   - `T04`: `G2_3p0N_pvt`（满载分段 `0.4 s` 五次 PVT + TRAP 模式恢复验证）
   - 每条跑完即刻在控制台打印：目标/实测保持力（`gf / N`）、全程峰值电流 `max|atl_torque|`（`raw / A`）、最大跟随误差（`pulse`）、Watch 帧数与断帧数；全 4 条结束后输出“是否触及电流预警线”汇总。
2. **模式 2 · `dev_32`（正式开发集，32 条 = Block 1 × 16 + Block 2 × 16）**：
   - 每个 Block 首条固定为 `G0_v10`（用于每 Block 起跑空载基线核查）；
   - 其余 15 个工况在 Block 1 用固定 `std::mt19937(20261207)`、Block 2 用固定 `std::mt19937(20261208)` 确定性打乱（不依赖平台 `std::shuffle` 差异，手写 Fisher-Yates + LCG 或固定显式排表，保证 C++ 与 `--plan` 100% 跨编译器复现）。

---

## 4. 安全保护与异常处理（独立于估力模型）

1. **运行前只读预检**：
   - 校验开卡、使能、无故障、无正负限位、核周期 `50 μs`、`adc_filter_coefficient` 读回、6 通道 Watch 空闲与 `threshold`；
   - 停距包络校验：计算最大速度（`10.62 mm/s` 含裕量）下的 `stoppingReserve`，确认 `[min(x, 10500) - reserve, max(x, 18450) + reserve]` 完全落在现场硬区间 `[0, 25000]`；
   - 转场到 `10,500 pulse` 后检查无接触零载电压 `|adc_v| ≤ 0.20 V`（否则拒绝起跑，防止弹簧偏位或卡滞）。
2. **全程 5 ms 实时监控硬保护**（`monitor.csv` 同步记录 `host_us, trial_index, phase, enc_pos, plan_pos, plan_vel, follow_err, atl_torque_raw, adc_v, status`）：
   - **位置硬上限**：`maxPositionPulse = 18450`（编码器与指令均不得超过）；
   - **力/AI 硬停轴**：`hardSafetyAdcV = 3.70 V`（约 `3.54 N / 361 gf`），连续 2 帧 `adc_v >= 3.70`（或饱和 `|adc_v| >= 9.90 V`）立即停轴；
   - **电流硬停轴与预警**：每次 5 ms 监控同步读 `GTN_GetAtlTorque(core, axis, &current)`：
     - 预警记录：`currentWarnRaw = 1333`（`1.60 A`，仅标记并打印警告不中止）；
     - **硬停轴**：`currentAbortRaw = 1500`（`1.80 A`，连续 2 帧 `|current| >= 1500` 立即 `GTN_Stop` 中止）；
   - **跟随误差硬停轴**：`followLimitMax = 500.0 pulse`；
   - **监控间隔看门狗**：`monitorGap = 50 ms`；**必须在新建试次文件后、`card.configure` 后、以及 Watch 批读落盘后显式重置 `previousMonitor = {}`**（汲取 P4-0 教训，避免磁盘 I/O 触发假超时）。
3. **异常安全恢复与退场**：
   - 支持 `Ctrl+C` 软中止；任何异常先 `GTN_Stop(core, axisMask, 0)`，若当前处于 PVT 模式必须先调用 `GTN_PrfTrap(core, axis)` 恢复 TRAP，再尽力受控退回 `10,500 pulse` 空载停泊（若安全条件允许），并完整落盘已完成试次与异常原因；
   - 退出恢复原始 Watch 组，**严禁改动伺服使能与抱闸状态**。

---

## 5. 数据文件组织与命名规范

会话 ID 格式：`Z-P4-1-DEV_<YYYYMMDD-HHMMSS_mmm_pid>`（Pilot 模式使用 `Z-P4-1-PILOT_<YYYYMMDD-HHMMSS_mmm_pid>`）。

- `manifest/<session_id>.txt`：会话级设备配置、核周期、预检状态、保护阈值、所有文件 SHA-256、总体 `outcome`；
- `data/raw/<session_id>.trials.csv`：逐试次汇总元数据（`trial_index, block, trial_id, group, mode, target_force_n, stage1_pulse, target_pulse, speed_mm_s, acc_mm_s2, pvt_duration_ms, hold_ms, watch_frames, watch_discontinuities, peak_force_gf_unaligned, peak_abs_current_raw, current_warn_hit, max_abs_follow_err_pulse, return_zero_drift_gf, outcome, watch_file, events_file`）；
- `data/raw/<session_id>.monitor.csv`：全程 5 ms 监控日志；
- `data/raw/<session_id>/<trial_id>.watch.csv`：单试次 6 通道 `50 μs` 原始 Watch（表头沿用 `frame,card_tick_sdk,encoder_position_raw,current_feedback_raw,planner_position_watch,planner_velocity_watch,ai_sdk`）；
- `data/raw/<session_id>/<trial_id>.batches.csv`：单试次 Watch 6 列批读校验日志；
- `data/raw/<session_id>/<trial_id>.events.csv`：单试次全事件卡时间戳（`watch_before`, `pre_hold_begin/end`, `stage1_before/after/settled`, `mid_pause_begin/end`, `stage2_before/after/settled`, `hold_begin/end`, `return_before/after/settled`, `post_hold_begin/end`, `watch_after`）及 PVT 实际下发节点表。

---

## 6. Python 离线回放与消融分析规格（`scripts/p4_1_dev_replay.py`）

### 6.1 强制校验与时间轴构造
1. 校验 `p4_0_ai_link_v1.json`、`p4_0_hard_spring_v1.json`、第三阶段封条 `freeze_seal.json`（`0b222aabb847...`）、`mlp_frozen_model.npz` 的 SHA-256，以及每个试次 Watch 的零断帧与单调性；
2. 构造每试次 5 ms 因果评估格点（步长 `100` 原生帧，起始于段 1 起动前确保有 `≥ 661` 个原生前史帧，覆盖 `stage1`、`mid_pause`、`stage2`、`hold` 全段）；
3. **双口径力真值**：
   - `F_true_raw`：由 `p4_0_ai_link_v1.json` 线性公式直接换算本帧 `ai_sdk`；
   - `F_true_aligned`：将 `ai_sdk` 向前平移 **`+486` 个原生帧（`24.30 ms`）** 后换算（尾部不足 486 帧处标记 `aligned_valid = False`，不外插填补）。

### 6.2 因果空载基线模型组（全部按会话时间顺序逐试次推进，保留同启动锚定历史）
- **`A_static`（最简静态参照）**：仅用第一阶段静态位置电流表 `P1(x)`（`position_B_primary_v1.json`），用于衔接 P4-0 预览；
- **`A0`（纯机理 $R_0$）**：调用 `ZRA_BaseModel_V2` 的 `mechanism_raw`；
- **`A1`（V2.0 关锚定）**：`ZRA_BaseModel_V2(model, anchor_enabled=False)`；
- **`A2`（V2.0 冻结主模型 + 四项护栏 — 现行主线）**：`ZRA_BaseModel_V2(model, anchor_enabled=True)`：
  - 单段（G0 / G1）：每试次起跑前 `reset(prev_return_dir=-1, pre_hold_s=actual_pre_hold_s)`，当 `enc_pos >= 16000` 置 `contact_risk=True`；
  - 两段（G2 / G3）：段 1 起点 `reset(prev_return_dir=-1, pre_hold_s=...)`（`enc_pos >= 16000` 置 `contact_risk=True`）；段 2 起步前调用 `reset(prev_return_dir=+1, pre_hold_s=actual_mid_pause_s)`（**自动继承段 1 更新后的 `anchor.value`**）且段 2 全程置 `contact_risk=True`；
- **`A_MLP`（冻结编码器 MLP + V2 锚定 + 同款锁存）** 与 **`A_MLP_off`（无锚定备查）**：
  - 加载 [mlp_frozen_model.npz](../../../03_摩擦与残差补偿/空载基准_V2/方法对比_MLP基线/results/frozen_baseline/mlp_frozen_model.npz) 主表种子 `43`（并额外输出种子 `42 / 44` 的灵敏度审计）；
  - 复用 `train_eval_mlp_baseline.py` 的 8 维因果编码器特征与 `R0_encoder + MLP_residual`；
  - 复用 `anchor_ablation.py` 的 `iv.Anchor(tau=0.25)` 与完全相同的 V2 巡航门控，**并补加 `freeze = braking or contact_risk`**（`G2/G3` 段 2 同样继承段 1 的 `anchor.value` 并全程锁存）；
- **`A3`（可选诊断审计）**：在 `A2` 上叠加单试次 `10,500→16,000` 空载巡航段残差中位数去零 `b_pre`（明确标注为诊断项，仅看跨块 CV 是否有实质收益）。

### 6.3 $(K_F, b_F)$ 标定、交叉验证与分相位统计
- **防泄露标定（Block 1 ↔ Block 2 双向交叉验证）**：
  - 每个模型分别用 Block 1 拟合 $(K_F, b_F)$ 评价 Block 2，再用 Block 2 拟合评价 Block 1，汇总完整开发集样本外（OOF）指标；同时报告全 32 条联合拟合参数作为后续冻结候选。
- **专项一致性审计**：
  1. **加载段 vs 保持段斜率一致性**：对比“仅用核心保持段 `0.2～2.0 s` 拟合”与“加载段 + 保持段联合拟合”的 $K_F$ 差异（`%`）及跨窗互测 RMSE；
  2. **线性 vs 二次项检验**：比较 $F = K_F \Delta I + b_F$ 与 $F = K_F \Delta I + c_2(\Delta I)^2 + b_F$ 的 OOF RMSE，判断是否需非线性修正；
  3. **分相位双口径报表**（全部窗口严格并列输出 **原始未对齐 / `+486` 帧对齐** 的 RMSE、P95、Max、Bias，单位 `gf` 与 `N`）：
     - `Startup`（`0～50 ms` 起步屏蔽窗）
     - `PreContact`（`t > 50 ms` 且 `enc_pos < 16000` 空载趋近段）→ 统计 `P95 / P99 / P99.9 / Max` 虚警力，给出建议接触触发最小门限 $F_{\min}$
     - `Loading`（触碰 `F_true_aligned ≥ 5 gf` 至到位）
     - `Arrival`（到位后 `0～0.2 s`）
     - `Hold_0_0p2`、`Hold_0p2_1p0`、`Hold_1p0_2p0`、`Hold_0p2_2p0`（核心保持窗）
  4. **按工况拆解**：分别给出 `G0 / G1(4 vs 10 mm/s) / G2(分段五次) / G3(预压五次)` 以及 `0.2 / 0.5 / 1.0 / 2.0 / 3.0 N` 各力档的误差与动态峰值电流汇总。

---

## 7. 离线验收标准（Codex 交付前必须全部通过）
1. `MSBuild` 编译 `ZRForceAcquisition.vcxproj` 的 `EntryPoint=p4_1_loaded_dev` 在 **`Release|x64` 与 `Debug|x64` 均 0 Error**（保留 `DelayLoadDLLs=gts.dll`）；
2. `ZRP4LoadedDev.exe --plan` 与 `--self-test` 均以返回码 `0` 通过（输出全 4 条 Pilot + 32 条 Dev 排程、V2.0 域检查与 Hermite PVT 校验全部通过）；
3. `python scripts/p4_1_dev_replay.py --self-test` 返回码 `0` 通过（验证真实加载 `Z-V2-MODEL-01_frozen_model.json`、`mlp_frozen_model.npz`、`p4_0_ai_link_v1.json` 并在合成数据上跑通全部 `A_static / A0 / A1 / A2 / A_MLP / A3` 与跨块 CV 报告生成）；
4. 检查 `git status`（或目录清单），确认零遗留临时构建目录、零未授权硬件操作、零 `C:` 盘产物。
