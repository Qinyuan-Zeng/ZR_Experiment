# Codex 编码方案：P4-0 硬弹簧慢速力保护寻触与全量程特性扫测

- **日期**：2026-12-04
- **状态**：待 Codex 离线实现、编译与离线自检（**严禁本轮执行任何实机读卡、开卡或轴运动**）
- **所属阶段**：第四阶段 `分项实验/04_电流与接触力标定`（承接已固化的 [p4_0_ai_link_v1.json](../../models/p4_0_ai_link_v1.json)）
- **协议 ID**：`Z-P4-0-HARD-01`

---

## 0. 前置依据与硬性红线

### 前置实测依据
1. **AI 测量链已固化**（[p4_0_ai_link_v1.json](../../models/p4_0_ai_link_v1.json)，SHA-256 `decf8526bf0dd3504e95960cdb3e0fdbeb37c98476dc9f94d1a96fb2dee62e4d`）：
   - `Watch AI 33000 == GTN_GetAdcValue`（1:1）；
   - $F\,[\mathrm{gf}] = 0.02975214 \cdot \mathrm{ai\_sdk} + 0.011158$，$F\,[\mathrm{gf}] = 97.486625 \cdot V_{\mathrm{ADC}} + 0.020136$（即 **`0.956017 N/V`**）；
   - 离线动态对齐延时：**`+24.3125 ms`**（`+486` 个 `50 μs` 原生帧）。
2. **新硬弹簧现场初测**：接触点在 **`~16,300 pulse`** 附近，压缩 `1 mm` 约 `130 g`（推定刚度 **`~1.275 N/mm`**，压到 `3.0 N` 预计约 `18,650 pulse`、`3.2 N` 预计约 `18,810 pulse`）。

### 必读文件与硬性红线
编写代码前请先阅读：
1. `AGENTS.md`
2. `经验与规则/编程与运行约定.md`
3. `分项实验/04_电流与接触力标定/ZRForceAcquisition.vcxproj`
4. `分项实验/04_电流与接触力标定/src/p4_0_dynamic_timing.cpp`（复用 6 通道 Watch、DelayLoad、SHA-256、监控复位与双击暂停框架）
5. `分项实验/02_等效惯性电流辨识/include/watch_capture.hpp` 与 `matched_motion.hpp`
6. `分项实验/04_电流与接触力标定/models/p4_0_ai_link_v1.json`
7. `分项实验/01_位置相关空载电流辨识/models/position_B_primary_v1.json`

**硬性红线**：
1. **严禁实机操作**：本轮仅完成代码编写、工程接入、编译与纯离线自检，**禁止**执行任何开卡、读卡、Watch 配置或轴运动命令。
2. **严禁向 C 盘写入任何文件或临时目录**：
   - 所有新建源码、脚本、构建输出、构建临时目录（`tmp_build`）与自检临时目录（`tmp_selftest`）必须严格位于 `e:\A_ZQY\ZR_Experiment\分项实验\04_电流与接触力标定\` 下并在测试后清理，严禁写入 C 盘。
3. **不破坏既有入口与数据**：不得修改已有 `a0_*.cpp`、`p4_0_soft_contact.cpp`、`p4_0_ai_staircase.cpp`、`p4_0_dynamic_timing.cpp`、既有脚本或历史数据；保持 `ZRForceAcquisition.vcxproj` 默认 `EntryPoint` 为 `a0_force_capture`。

---

## 1. 交付文件清单

均位于 `e:\A_ZQY\ZR_Experiment\分项实验\04_电流与接触力标定\`：
1. **新增 C++ 主入口**：`src/p4_0_hard_spring_probe.cpp`
2. **更新 VS 工程**：`ZRForceAcquisition.vcxproj`（注册 `EntryPoint=p4_0_hard_spring_probe`，产物 `bin/x64/Release/p4_0_hard_spring_probe/ZRP4HardSpringProbe.exe`，启用 `DelayLoadDLLs` 为 `gts.dll`）
3. **新增离线特性分析脚本**：`scripts/p4_0_hard_spring_replay.py`

---

## 2. C++ 程序详细规格（`src/p4_0_hard_spring_probe.cpp`）

### 2.1 硬件与保护常量
- `protocol = "Z-P4-0-HARD-01"`
- `adcChannel = 1`，`corePeriod = 50000` ns
- 换算常量（来自固化文件 `p4_0_ai_link_v1.json`，仅用于实时触发提示与保护阈值，离线分析仍以 JSON 原件为准）：
  - `adcGfPerV = 97.48662478`，`adcGfIntercept = 0.020136`，`forceNPerGf = 0.00980665`（约 `0.956017 N/V`）
- 运动与保护常量：
  - `siteLower = 0L`，`siteUpper = 25000L`（pulse）
  - `unloadedPulse = 15500L`（未接触起点与结束停泊位，距目测 `16,300` 提前 `0.80 mm`）
  - `probeSpeed = 0.5` mm/s，`probeAcc = 20.0` mm/s²
  - `transferSpeed = 2.0` mm/s，`transferAcc = 20.0` mm/s²
  - `followLimitMax = 500.0` pulse（并取控制器更严上限）
  - `positionMargin = 20.0` pulse
  - `unloadedCheckMaxV = 0.20` V（起点未接触核查：起压前若 `|AI1| >= 0.20 V` 约 `~20 g`，说明起点已经碰上弹簧，拒绝起压！）
  - `hardSafetyAdcV = 3.90` V（硬安全保护上界，约 `3.73 N / 380 gf`，全程任一时刻 `|V| >= 3.90 V` 立即平滑停轴报错）
  - `adcSaturationV = 9.90` V
  - `triggerConsecutiveSamples = 2`（连续 2 次监控样本达到停轴电压阈值即触发正常力停轴，防单帧毛刺）
  - `monitorGap = 50ms`，`sampleWait = 5ms`
  - `watchReadCapacity = 600000UL`（可录 `30 s`，全量程扫测单趟约 `18 s ≈ 360,000` 帧，预留充分余量）
- **6 通道 Watch**（与前两项实验完全一致）：
  `WATCH_VAR_PRF_LOOP (1201)`, `WATCH_VAR_ENC_POS (30000)`, `WATCH_VAR_ATL_TORQUE (61201)`, `WATCH_VAR_PRF_POS (6000)`, `WATCH_VAR_PRF_VEL (6001)`, `WATCH_VAR_AI (33000)`
- Watch CSV 表头固定为：
  `frame,card_tick_sdk,encoder_position_raw,current_feedback_raw,planner_position_watch,planner_velocity_watch,ai_sdk`

### 2.2 两档力保护扫测模式
```cpp
struct ProbeMode {
    const char* name;        // "pilot_1N" / "full_3p2N"
    double stopForceN;       // 1.0 / 3.2
    double stopTriggerV;     // 1.05 / 3.35
    long maxCommandPulse;    // 18500 / 20000 (位移兜底上限)
    int preHoldMs;           // 1000 / 1000
    int peakHoldMs;          // 1500 / 2000
    int postHoldMs;          // 1000 / 1500
};

constexpr ProbeMode pilotMode{"pilot_1N",  1.0, 1.05, 18500, 1000, 1500, 1000};
constexpr ProbeMode fullMode {"full_3p2N", 3.2, 3.35, 20000, 1000, 2000, 1500};
```

### 2.3 命令行参数与双击 EXE 交互
- `--plan`：离线打印两档模式参数、6 通道配置与保护包络（零 SDK 调用，退出码 0）。
- `--self-test`：离线自检（零 SDK 调用，退出码 0）。
- `--preflight`：独立只读预检（检查轴状态、模式 2、TRAP、使能、无报警/限位、跟随误差、停车余量、Watch 空闲与当前 AI1 电压）。
- `--pilot` / `--full`（可附加 `--authorized`）：供 VS / Codex 调用。
- **无参双击 EXE（`argc == 1`）**：
  - UTF-8 控制台，打印实验目的、两档模式与保护条件；
  - 菜单：`请选择模式：1 首件浅压试探 (1.0 N 停轴，约 10 s) | 2 全量程特性扫测 (3.2 N 停轴，约 18 s) | Q 退出 > `；
  - 一键确认：`核对硬弹簧对中、Z/R 轴、限位、急停及抱闸后输入 Y 开始，其他任意输入退出 > `；
  - 实际运行结束或异常退出前暂停提示 `按回车键关闭窗口...`（取消或命令行调用不暂停）。

### 2.4 单趟采集流程（`runProbe(const ProbeMode& mode, bool authorized)`）
1. **初始化与预检**：
   - 生成会话 ID `sessionId("Z-P4-0-HARD_")`，创建 `manifest/<session>.txt`、`data/raw/<session>.monitor.csv`、`data/raw/<session>.watch.csv`、`data/raw/<session>.batches.csv`、`data/raw/<session>.events.csv`（表头：`event,card_clock_ms,card_tick,host_us`）。
   - 开卡 → 校核核周期 `50000 ns` → 读 `GTN_GetAdcFilterPrm` → `configureFollowLimit` → 读 `initial` 状态 → 按 `max(transferSpeed, probeSpeed) = 2.0 mm/s` 与实读 `smoothStopDec` 校核全路径停车余量（覆盖 `min(initial.x, unloadedPulse)` 至 `max(initial.x, mode.maxCommandPulse)` 严格位于 `[0, 25000]`）→ 核查 Watch 空闲。
2. **转场至未接触起点 `15,500 pulse`**：
   - 若不在 `15,500 ± 10 pulse`，以 `2.0 mm/s`、`20 mm/s²` 平稳移至 `15,500 pulse` 停稳；
   - **起点未接触核验**：读取 `AI1` 电压，要求 `|adc.volts| < unloadedCheckMaxV (0.20 V)`，否则立即报错退出（防止弹簧触点误判导致带预压起跑）。
3. **配置并开启 6 通道 Watch**：
   - 收紧监控包络至 `[unloadedPulse - 20, mode.maxCommandPulse + 20]`；
   - 配置 6 通道 Watch（`card.configure(watchChannels)`）→ **显式复位 `previousMonitor = {}`** → 记录 `watch_before` 卡时钟 → `card.start()` 并确认 `started.run && started.varCount == 6`（如 `started.time == 0` 稍等 `5 ms` 确认首帧入列）。
4. **顺序执行 5 段并记录卡时钟事件（单次连续 Watch 录制全过程）**：
   - **段 1：`pre_hold`**（`15,500 pulse`，`mode.preHoldMs`）：记录 `pre_hold_begin` / `pre_hold_end`。
   - **段 2：`press`**（`15,500 → mode.maxCommandPulse`，`0.5 mm/s`，`20 mm/s²`，**力保护软停**）：
     - `setTrap(mode.maxCommandPulse, probeSpeed, probeAcc, ...)` → 记录 `press_before` → `issue()` → 记录 `press_after`。
     - 循环监控（`5 ms`，超时 `abs(mm(mode.maxCommandPulse - unloadedPulse)) / probeSpeed + 5.0` s）：
       - `state = motor.read()`（`Monitor` 内部同步校验跟随误差、位置速度包络及硬安全上限 `|V| < 3.90 V` 并保存最新 `adc.volts`）；
       - 连续 `triggerConsecutiveSamples (2)` 次满足 `adc.volts >= mode.stopTriggerV`：
         - 记录 `force_trigger` 事件与 `trigger_encoder_pulse`、`trigger_adc_v`、`trigger_est_gf`、`trigger_est_n`；
         - 调用 `const bool stopped = motor.abort(log);` 执行 `GTN_Stop(core, axisMask, 0)` 平滑停车并等待停稳；`require(stopped, "Force-trigger smooth stop unconfirmed");`；
         - **显式复位 `previousMonitor = {}`**（因为 `motor.abort` 内部最多轮询 2 s 期间不回调 `Monitor`），随即调用 `motor.read()` 确认停稳且 `|V| < hardSafetyAdcV`，记录 `press_stopped` 与 `stop_reason=force_threshold`；退出循环。
       - 若未触发力阈值而先自然到达 `mode.maxCommandPulse`（连续 3 次 `atEndpoint`）：
         - 完成 `motor.settle(...)`，记录 `force_trigger`（与 `press_stopped` 同刻或单独标记 `force_triggered=0`）与 `press_stopped`、`stop_reason=reached_max_command_pulse`，退出循环。
   - **段 3：`peak_hold`**（停稳位置 `stoppedPulse = lround(state.x)`，时长 `mode.peakHoldMs`）：
     - 控制台立即提示：
       `>>> 已停稳于 XXXXX pulse（AI1≈X.XXX V / 约 XXX.X g），保持 X.X s — 可顺眼核对仪表显示克数`
     - 记录 `peak_hold_begin` → 持续 `5 ms` 监控保持（要求 `!(status & movingMask) && abs(planV) <= velocityTol && abs(x - stoppedPulse) <= 20` 且 `|V| < 3.90 V`）→ 记录 `peak_hold_end`。
   - **段 4：`return`**（`stoppedPulse → 15,500 pulse`，`0.5 mm/s`，`20 mm/s²`）：
     - 读取当前停稳位置 `actualStart = motor.read()`，校验 `abs(actualStart.x - actualStart.planX) <= 10`；
     - 若 `stoppedPulse > unloadedPulse`，设置 TRAP 退回 `15,500 pulse` → 记录 `return_before` → `issue()` → 记录 `return_after` → `settle` 至 `15,500 ± 10 pulse` → 记录 `return_settled`。
   - **段 5：`post_hold`**（`15,500 pulse`，`mode.postHoldMs`）：
     - 记录 `post_hold_begin` → 保持监控 → 记录 `post_hold_end`。
5. **停 Watch、落盘、关卡与摘要**：
   - `card.stop()` → 记录 `watch_after` → 批读 6 列（`watchReadCapacity = 600000`）→ 写 `.watch.csv` / `.batches.csv` / `.events.csv` → 校验零断帧、tick 区间及事件有序 → 关闭 `monitor.csv` → `card.cleanup()`；
   - 计算并写入全部原始文件的 SHA-256 至 `manifest/<session>.txt`，写入 `outcome=complete`；
   - 控制台打印即时摘要（停轴原因、停稳位置 `pulse`、峰值保持 `AI` 中位数换算 `gf / N`、峰值电流 `raw / A`、回零 `AI` 偏移 `gf`、总帧数与会话 ID）。

### 2.5 事件表约定（`events.csv`）
按固定顺序写入以下事件（如未触力而到达 `maxCommandPulse`，`force_trigger` 仍按约定记为与 `press_stopped` 同 tick，并在 manifest 中以 `stop_reason=force_threshold` / `reached_max_command_pulse` 明确区分）：
`pre_hold_begin`, `pre_hold_end`, `press_before`, `press_after`, `force_trigger`, `press_stopped`, `peak_hold_begin`, `peak_hold_end`, `return_before`, `return_after`, `return_settled`, `post_hold_begin`, `post_hold_end`（共 13 个事件）。

---

## 3. VS 工程修改规格（`ZRForceAcquisition.vcxproj`）

在 `分项实验/04_电流与接触力标定/ZRForceAcquisition.vcxproj` 中：
1. `PropertyGroup` 增加：
   ```xml
   <OutDir Condition="'$(EntryPoint)'=='p4_0_hard_spring_probe'">$(OutDir)$(EntryPoint)\</OutDir>
   <TargetName Condition="'$(EntryPoint)'=='p4_0_hard_spring_probe'">ZRP4HardSpringProbe</TargetName>
   ```
2. `Link` 的 `DelayLoadDLLs` 增加 `Condition="'$(EntryPoint)'=='p4_0_hard_spring_probe'"` 的 `gts.dll`。
3. `ItemGroup` 增加 `src\p4_0_hard_spring_probe.cpp` 并按条件设置 `ExcludedFromBuild`。
4. `ValidateEntryPoint` 的 `Condition` 增加 `And '$(EntryPoint)'!='p4_0_hard_spring_probe'`。

---

## 4. Python 离线硬弹簧特性分析脚本（`scripts/p4_0_hard_spring_replay.py`）

纯 Python 3 标准库实现（零第三方依赖，零硬件调用），加载并记录 [models/p4_0_ai_link_v1.json](../../models/p4_0_ai_link_v1.json) 与 [position_B_primary_v1.json](../../../01_位置相关空载电流辨识/models/position_B_primary_v1.json) 的 SHA-256：

### 4.1 `analyze <session> [--output-prefix <path>]`
1. **完整性校验**：核验 manifest 与全部 4 个原始 CSV（`.watch.csv` / `.batches.csv` / `.events.csv` / `.monitor.csv`）的 SHA-256、6 通道 50 μs 零断帧、13 个事件帧有序且在 Watch 内、`outcome == complete`、`GTN_Close.rc == 0`。
2. **双口径力换算**：
   - 使用 `p4_0_ai_link_v1.json` 固化参数将 `ai_sdk` 转为 `F_gf` / `F_N`；
   - 同时构建 **原始未对齐** $F_{\mathrm{raw}}[i]$ 与 **离线延时对齐** $F_{\mathrm{aligned}}[i] = F_{\mathrm{raw}}[i + 486]$（`+24.3125 ms`，仅作离线真值对齐，超尾端处截断）；
   - 计算 `pre_hold` 末 500 ms、`peak_hold` 末 500 ms、`post_hold` 末 500 ms 的稳态中位数，报告零点回零漂移（`post - pre`）。
3. **硬弹簧物理特性提取（基于延时对齐的慢压段 `press_after..press_stopped` 与慢退段 `return_after..return_settled`）**：
   - **初触与接触零点**：
     - 初触位置：慢压段对齐力首次持续 `≥ 10 ms` 超过 `3 gf` 与 `5 gf` 的编码器位置；
     - 线性有效接触零点 $x_c$ 与刚度 $k$：在稳定受压区（若 `F_peak >= 2.5 N` 取 `[0.2 N, 3.0 N]`，若模式 1 浅压取 `[0.2 N, 0.9 * F_peak]`）拟合 $F = k(x - x_c)$，输出 `k (gf/mm & N/mm)`、`x_c (pulse)`、拟合 `RMSE (gf & N)`、最大残差；
     - **分段刚度检查**（模式 2）：分别在 `[0.2, 1.0] N`、`[1.0, 2.0] N`、`[2.0, 3.0] N` 三段独立拟合斜率 $k_1, k_2, k_3$，用于识别端面贴合软化或临近并圈硬化。
   - **加/卸载滞回环**：
     - 将慢压段与慢退段均按 `50 pulse`（`0.05 mm`）分箱重采样到公共位置网格（覆盖重叠区间 `[0.2 N, min(3.0 N, F_peak - 0.1 N)]`），计算每格 `F_press - F_release` 的均值、中位数与最大绝对值（**同时报告未对齐与 `+24.31 ms` 对齐两种口径**，直观展示延时补偿去掉的假滞回）。
   - **目标力精确脉冲查表 & 第五阶段 `0.4 s` 轨迹核算**：
     - 在慢压对齐曲线上按单调插值（或线性模型辅助标注）输出 **`0.2 / 0.5 / 1.0 / 1.5 / 2.0 / 2.5 / 3.0 N`** 对应的精确目标脉冲，标明 `observed` / `extrapolated`；
     - 自动核算从 `0.2 N` 到 `3.0 N` 执行 `0.4 s` 五次多项式加载的净行程 $\Delta x$、均速 $v_{\mathrm{avg}}$、峰速 $v_{\mathrm{peak}} = 1.875\,v_{\mathrm{avg}}$、峰加 $a_{\mathrm{peak}} = (10/\sqrt{3})\,\Delta x / 0.4^2$，并核验是否全部落入 V2.0 冻结域（`10,000～22,000 pulse`、`2～20 mm/s`、`50～600 mm/s²`）及接触前空载趋近余量（相对 `10,500 pulse` 起点的长度）。
   - **高载荷电流与宽量程准静态 $K_F$ 预览**：
     - 报告全行程峰值 `ATL_TORQUE`（`raw` 与 `A` @ `1.2 mA/raw`）及 `peak_hold` 稳态电流；
     - 在慢压线性段上用 `position_B_primary_v1.json` 扣除静态位置基准 `I_p(x)`，拟合 $F_{\mathrm{aligned}} = K_{F,\mathrm{preview}} \cdot (I_{\mathrm{fb}} - I_p(x)) + b_{\mathrm{preview}}$（标明该项含 `0.5 mm/s` 低速正向动摩擦常偏置，仅作宽量程线性度与斜率预览，正式标定以 P4-1 接入 `Z-V2-MODEL-01` 为准）。
4. **输出产物**：
   - `results/<session>.hard_spring.json`
   - `results/<session>.hard_spring.md`

### 4.2 `--self-test`
- 在 `e:\A_ZQY\ZR_Experiment\分项实验\04_电流与接触力标定\tmp_selftest`（严禁写 C 盘，`finally` 中彻底删除）构造完整模式 2（`3.2 N`）合成数据：
  - 含真实 32 位 tick 回卷、`x_c = 16,300 pulse`、`k = 1.275 N/mm`、`+24.3 ms` AI 延时、`2.0 gf` 真实机械滞回与 `ATL_TORQUE` 线性响应；
  - 验证准确反演 `x_c`（误差 `< 20 pulse`）、`k`（误差 `< 0.02 N/mm`）、对齐后滞回接近 `2.0 gf`（且显著小于未对齐滞回）、`0.2～3.0 N` 查表与 V2 域校核全部通过，以及断帧和 SHA-256 篡改被严格拦截。

---

## 5. 离线编译与验收清单（Codex 完成后须逐项汇报）

1. **VS 构建通过**：
   - 编译 `ZRForceAcquisition.vcxproj` 的 `Release|x64` 与 `Debug|x64`（`/p:EntryPoint=p4_0_hard_spring_probe`），`/W4` 零错误、零警告，产物 `ZRP4HardSpringProbe.exe` 与 `gts.dll` 就位；
   - 构建临时目录限定在 E 盘并在结束后清理；确认既有入口未受影响。
2. **C++ 离线自检通过**（零 SDK 调用）：
   - `Release` 与 `Debug` 均运行 `--self-test` 返回 `0`，覆盖：两档模式参数、停车余量、起点未接触门槛（`0.20 V`）、力停触发（连续 2 次样本判定）、硬安全上限（`3.90 V` / `9.90 V`）、6 通道 Watch tick 回卷与断帧拦截；
   - `Release` 运行 `--plan` 返回 `0`。
3. **Python 离线自检通过**：
   - 使用工作区 Python 运行 `scripts/p4_0_hard_spring_replay.py --self-test` 返回 `0`，验证接触点/刚度/滞回/查表反演精度、断帧与 SHA-256 拦截，以及 `tmp_selftest` 已彻底删除。
4. **红线确认**：确认未在 C 盘创建任何文件，未执行任何实机读卡或运动操作。
