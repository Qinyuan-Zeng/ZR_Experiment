# Codex 编码方案：P4-0 预压软弹簧动态对时（测测力通道物理延时与刷新周期）

- **日期**：2026-12-04
- **状态**：待 Codex 离线实现、编译与离线自检（**严禁本轮执行任何实机读卡、开卡或轴运动**）
- **所属阶段**：第四阶段 `分项实验/04_电流与接触力标定`（衔接 P4-0 已验收的 6 通道 Watch 与 `Z-P4-0-AI-STAIR-02` 标定结果）
- **协议 ID**：`Z-P4-0-TIMING-01`

---

## 0. 背景依据与硬性红线

### 前置实测依据（已完成）
1. **6 通道 Watch 已实机验证通过**（`Z-P4-0-W6_20261204-112005_836_47928`）：`var_count=6`、`50 μs` 零断帧、卡内缓冲阈值 `6,100,805` 帧（≈ `305 s`）。
2. **AI 线性标定已完成**（`Z-P4-0-AI_20261204-145016_466_24068` 与 `Z-P4-0-AI_20261204-145231_986_33064`）：
   - `ai_sdk` 与 `GTN_GetAdcValue` 1:1 等价；联合标定 $F\,[\mathrm{gf}] = 0.0297521 \cdot \mathrm{ai\_sdk} + 0.0112$（RMSE `0.119 g`），$K_V = 97.487\ \mathrm{gf/V}$；
   - 当前软弹簧在 `15,600～20,100 pulse` 线性极好，实测刚度 `k = 24.18 gf/mm`（`0.2371 N/mm`），线性有效接触零点 `x_c ≈ 14,853 pulse`，`14,330 pulse` 彻底无接触（`0 g`）。

### 本实验物理目的
在**始终保持预压接触（无撞击、零间隙、零接触点不确定性）**的软弹簧线性区间 `16,000 ↔ 20,000 pulse`（`~28 g ↔ ~124 g`）内，以**两档速度（`10 mm/s` × 3 趟 + `5 mm/s` × 2 趟，加速度 `400 mm/s²`）**执行快速梯形往返并用 6 通道 `50 μs` Watch 同帧连续记录：
1. 利用编码器 `ENC_POS` 作为无滞后物理力波形模板，分别在**压缩上升段（`+1`）**和**卸载下降段（`-1`）**测出 `AI 33000` 相对 `ENC_POS` 的纯物理延时 $\Delta t_{\mathrm{AI}}$；
2. 利用 `10 mm/s` 与 `5 mm/s` 两档速度对比，从数学上分离**纯时间延时**（两速同值）与**空间滞回**（表观时差随速度减半翻倍）；
3. 同步评估一阶低通平滑时间常数 $\tau_{\mathrm{LPF}}$、`AI 33000` 实际刷新阶梯周期 $T_{\mathrm{refresh}}$，以及 `AI` 与电机反馈电流 `ATL_TORQUE` 之间的相对时差。

### 必读文件与硬性红线
编写代码前请先阅读：
1. `AGENTS.md`
2. `经验与规则/编程与运行约定.md`
3. `经验与规则/采样与实验数据规则.md`
4. `分项实验/04_电流与接触力标定/ZRForceAcquisition.vcxproj`
5. `分项实验/04_电流与接触力标定/src/p4_0_ai_staircase.cpp`（复用其风格、DelayLoad、SHA-256、6 通道 Watch 与双击暂停逻辑）
6. `分项实验/02_等效惯性电流辨识/include/watch_capture.hpp` 与 `matched_motion.hpp`
7. `分项实验/03_摩擦与残差补偿/src/v2_dev_capture.cpp`（参考 `timedHold` 与事件 tick 标记方式）

**硬性红线**：
1. **严禁实机操作**：本轮仅完成编码、工程接入、编译与纯离线自检，**禁止**执行任何开卡、读卡、Watch 配置或轴运动命令。
2. **严禁向 C 盘写入任何文件或临时目录**：
   - 所有源码、脚本、构建输出与离线自检临时目录严格位于 `e:\A_ZQY\ZR_Experiment\分项实验\04_电流与接触力标定\` 下；
   - 构建及 Python 自检的临时目录须显式指向工作区 E 盘子目录（如 `tmp_selftest` / `tmp_build`），并在 `finally` 中彻底清理；禁止使用默认指向 `C:\Users\...\AppData\Local\Temp` 的临时目录。
3. **不破坏既有入口与数据**：不得改动已有 `a0_*.cpp`、`p4_0_soft_contact.cpp`、`p4_0_ai_staircase.cpp`、`p4_0_staircase_replay.py` 及历史数据；保持 `ZRForceAcquisition.vcxproj` 默认 `EntryPoint` 为 `a0_force_capture`。

---

## 1. 交付文件清单

均位于 `e:\A_ZQY\ZR_Experiment\分项实验\04_电流与接触力标定\`：
1. **新增 C++ 主入口**：`src/p4_0_dynamic_timing.cpp`
2. **更新 VS 工程**：`ZRForceAcquisition.vcxproj`（注册 `EntryPoint=p4_0_dynamic_timing`，产物 `bin/x64/Release/p4_0_dynamic_timing/ZRP4DynamicTiming.exe`，与 `p4_0_ai_staircase` 一样配置 `DelayLoadDLLs` 为 `gts.dll`）
3. **新增离线回放与延时分析脚本**：`scripts/p4_0_timing_replay.py`

---

## 2. C++ 程序详细规格（`src/p4_0_dynamic_timing.cpp`）

### 2.1 常量与 6 通道 Watch 配置
- `protocol = "Z-P4-0-TIMING-01"`
- `adcChannel = 1`，`corePeriod = 50000` ns
- 位置常量：
  - `siteLower = 0L`，`siteUpper = 25000L`（pulse）
  - `unloadedPulse = 14330L`（未接触停泊点，结束后自动退回此处不压着弹簧）
  - `preloadLowPulse = 16000L`（预压下点，约 `28 g`，无间隙）
  - `preloadHighPulse = 20000L`（预压上点，约 `124 g`，低于已测安全上限 `20,100` 及并圈上限 `22,000`）
- 运动与保护常量：
  - `transferSpeed = 2.0` mm/s，`transferAcc = 20.0` mm/s²
  - `maxCycleSpeed = 10.0` mm/s，`cycleAcc = 400.0` mm/s²
  - `followLimitMax = 500.0` pulse（并取控制器更严上限）
  - `positionMargin = 50.0` pulse（高速急停允许瞬时微超调观测而不误中止；停稳判据仍要求最终进入 `±10 pulse`）
  - `adcSaturationV = 9.90` V，`softSpringSafetyAdcV = 2.50` V
  - `monitorGap = 50ms`，`sampleWait = 5ms`
  - `watchReadCapacity = 200000UL`（可录 `10 s`，单趟实录约 `3.4～4.2 s` ≈ `68,000～84,000` 帧，余量超过 2 倍）
- **6 通道 Watch**（与 `p4_0_ai_staircase.cpp` 完全一致）：
  `WATCH_VAR_PRF_LOOP (1201)`, `WATCH_VAR_ENC_POS (30000)`, `WATCH_VAR_ATL_TORQUE (61201)`, `WATCH_VAR_PRF_POS (6000)`, `WATCH_VAR_PRF_VEL (6001)`, `WATCH_VAR_AI (33000)`
- Watch CSV 表头固定为：
  `frame,card_tick_sdk,encoder_position_raw,current_feedback_raw,planner_position_watch,planner_velocity_watch,ai_sdk`

### 2.2 5 趟往返周期点表（零参数默认执行）
```cpp
struct CycleSpec {
    int cycleIndex;     // 1..5
    double speedMmS;    // 10.0 或 5.0
    double accMmS2;     // 400.0
};

constexpr std::array<CycleSpec, 5> timingCycles{{
    {1, 10.0, 400.0},
    {2, 10.0, 400.0},
    {3, 10.0, 400.0},
    {4,  5.0, 400.0},
    {5,  5.0, 400.0},
}};
```
每趟内部保持时长：
- `preHold = 500ms`（起步前在 `16,000 pulse` 的稳态基线）
- `topHold = 1000ms`（压到 `20,000 pulse` 骤停后的完整滤波收尾保持）
- `bottomHold = 1000ms`（退回 `16,000 pulse` 骤停后的完整滤波收尾保持）

### 2.3 命令行参数与双击 EXE 交互
- `--plan`：离线打印协议、6 通道配置、5 趟点表、预计总耗时（约 `25～30 s`）与保护包络（零 SDK 调用，退出码 0）。
- `--self-test`：离线单元测试（零 SDK 调用，退出码 0）。
- `--preflight`：独立只读预检（检查轴状态、模式 2、TRAP、使能、无报警/限位、跟随误差、实际 `GTN_GetStopDec` 按 `10 mm/s` 计算全路径停车余量、Watch 空闲状态与当前 AI1 电压）。
- `--run` / `--run --authorized`：供 VS / Codex 调用；无 `--authorized` 时须确认 `Y`。
- **无参双击 EXE（`argc == 1`）**：设置控制台 UTF-8，打印方案摘要与保护条件，请求一键确认 `输入 Y 开始，其他任意输入退出 > `；实际运行完成或异常退出前暂停提示 `按回车键关闭窗口...`（取消或命令行调用不暂停）。

### 2.4 全自动采集流程（`runTiming`）
全程无需键盘输入，自动完成全部 5 趟并退回未接触停泊位 `14,330 pulse`：
1. 生成会话 ID `sessionId("Z-P4-0-TIM_")`，创建 `manifest/<session>.txt`、`data/raw/<session>.monitor.csv`。
2. 开卡连接 → 校验核周期 `50000 ns` → 读 `GTN_GetAdcFilterPrm` → `configureFollowLimit` → 读初始状态 `initial` → 按 `maxCycleSpeed = 10.0 mm/s` 与实读 `smoothStopDec` 校核停车余量：
   $$\text{stopReserve} = \text{followLimit} + 50 + v_{\max}\cdot T_{\text{gap}} + \frac{v_{\max}^2}{2 a_{\text{smooth}}}$$
   校验 `min(initial.x, unloadedPulse) - stopReserve >= siteLower` 且 `max(initial.x, preloadHighPulse) + stopReserve <= siteUpper`；检查 Watch Timer/Background 空闲。
3. **初始转场至预压下点 `16,000 pulse`**（`transferSpeed = 2.0 mm/s`, `transferAcc = 20.0 mm/s²`）：
   - 先设置包络 `[min(initial.x, unloadedPulse) - 50, max(initial.x, preloadHighPulse) + 50]`，将轴平稳移至 `16,000 pulse` 停稳并静置 `500 ms`。
   - 随后收紧采集包络为 `[preloadLowPulse - 50, preloadHighPulse + 50]`。
4. **循环执行 5 趟（`c = 1..5`）**：
   - 每趟新建 3 个原始文件（前缀 `cycle0c`）：
     - `data/raw/<session>_cycle0c.watch.csv`
     - `data/raw/<session>_cycle0c.batches.csv`
     - `data/raw/<session>_cycle0c.events.csv`（表头：`event,card_clock_ms,card_tick,host_us`）
   - 确认轴停稳在 `16,000 pulse`；配置 6 通道 Watch（`card.configure(watchChannels)`）→ **显式复位 `previousMonitor = {}`**（吸取实验 1 经验，避免建文件与 `configure` 耗时误触发 50 ms 监控超时！）→ 记录 `watch_before` 卡时钟 → `card.start()` 并校验 `started.run && started.varCount == 6`。
   - 在单次连续 Watch 开启期间顺序执行 5 段并向 `events.csv` 与 `manifest` 记录卡时钟 tick：
     1. `pre_hold`（`16,000 pulse`，`500 ms`）：记录 `pre_hold_begin` / `pre_hold_end`；
     2. `press`（`16,000 → 20,000 pulse`，`cycle.speedMmS`, `cycle.accMmS2`）：`setTrap` → 记录 `press_before` → `issue()` → 记录 `press_after` → `settle`（允许中途位置落在 `[15950, 20050]`，停稳判据进入 `20,000 ± 10 pulse` 连续 3 帧）→ 记录 `press_settled`；
     3. `top_hold`（`20,000 pulse`，`1000 ms`）：记录 `top_hold_begin` / `top_hold_end`（保持期间检查 `!(status & movingMask) && abs(planV) <= velocityTol && abs(x - 20000) <= 50`）；
     4. `release`（`20,000 → 16,000 pulse`，`cycle.speedMmS`, `cycle.accMmS2`）：`setTrap` → 记录 `release_before` → `issue()` → 记录 `release_after` → `settle` → 记录 `release_settled`；
     5. `bottom_hold`（`16,000 pulse`，`1000 ms`）：记录 `bottom_hold_begin` / `bottom_hold_end`。
   - `card.stop()` → 记录 `watch_after` 卡时钟 → 批读 6 列并写盘 `cycle0c.watch.csv` / `cycle0c.batches.csv` → 校验帧等长、零断帧、32 位 tick 在 `[watch_before, watch_after]` 内、`after_read == stopped` → **显式复位 `previousMonitor = {}`** → 控制台打印本趟帧数、耗时及预估上/下平台 AI 中位数。
5. **安全退回未接触位 `14,330 pulse`**：
   - 放宽包络至 `[unloadedPulse - 50, preloadHighPulse + 50]`，以 `transferSpeed = 2.0 mm/s` 平稳退回 `14,330 pulse` 停稳并校验回零；
   - 关闭 `monitor.csv`，调用 `card.cleanup()` 断开控制卡；
   - 计算并写入全部原始文件（5 趟 `.watch.csv` / `.batches.csv` / `.events.csv` + `.monitor.csv`）的 SHA-256 至 `manifest/<session>.txt`，写入 `outcome=complete` 并打印会话 ID。

### 2.5 实时安全监控（`Monitor` 回调）
- 响应 `Q` / `Ctrl+C`；
- `monitorGap <= 50 ms`（仅在建文件/`configure` 后与每趟 Watch 读盘写盘后复位计时起点，运动与保持期间严格执行）；
- 位置在当前允许包络内、`abs(planV) <= activeSpeedCap + 0.15`；
- 跟随误差 `abs(error) < followLimit && abs(x - planX) < followLimit`；
- `GTN_GetAdc` 返回 `0`、有限、`|V| < 2.50 V` 且 `|V| < 9.90 V`；
- 异常时 `motor.abort(log)` 平滑停车、尽量保存当前 Watch 帧、清理并记 `outcome=incomplete`。

---

## 3. VS 工程修改规格（`ZRForceAcquisition.vcxproj`）

在 `分项实验/04_电流与接触力标定/ZRForceAcquisition.vcxproj` 中：
1. `PropertyGroup` 增加：
   ```xml
   <OutDir Condition="'$(EntryPoint)'=='p4_0_dynamic_timing'">$(OutDir)$(EntryPoint)\</OutDir>
   <TargetName Condition="'$(EntryPoint)'=='p4_0_dynamic_timing'">ZRP4DynamicTiming</TargetName>
   ```
2. `Link` 的 `DelayLoadDLLs` 对 `p4_0_dynamic_timing` 也启用 `gts.dll`（与 `p4_0_ai_staircase` 相同）。
3. `ItemGroup` 增加 `src\p4_0_dynamic_timing.cpp` 并在 `EntryPoint != p4_0_dynamic_timing` 时设 `ExcludedFromBuild=true`。
4. `ValidateEntryPoint` 的 `Condition` 增加 `And '$(EntryPoint)'!='p4_0_dynamic_timing'`。

---

## 4. Python 离线延时分析脚本规格（`scripts/p4_0_timing_replay.py`）

纯 Python 3 标准库实现（零第三方依赖，零硬件调用），支持以下子命令：

### 4.1 `analyze <session> [--output-prefix <path>]`
1. **完整性与 SHA-256 校验**：
   - 核验 `manifest/<session>.txt`、`.monitor.csv` 及 5 趟的 `.watch.csv` / `.batches.csv` / `.events.csv` 的全部 SHA-256；
   - 校验每趟 6 列齐全、50 μs `card_tick_sdk` 32 位回卷连续且零断帧、`watch_discontinuities == 0`、`core_period_ns == 50000`、`outcome == complete`、`GTN_Close.rc == 0`。
2. **相位切分与归一化**：
   - 将 `events.csv` 中的 `card_tick` 映射到各趟 `watch.csv` 的精确帧索引；
   - 取 `pre_hold` 末 300 ms、`top_hold` 末 400 ms、`bottom_hold` 末 400 ms 计算三段稳态平台中位数 $(x_0, y_0)$、$(x_1, y_1)$、$(x_2, y_2)$；
   - 定义两个分析窗：
     - **压缩窗（`press`）**：从 `press_before` 前 `20 ms` 至 `press_settled` 后 `350 ms`（完整包含加速拐点、匀速斜坡、刹车拐点及滤波收尾）；
     - **卸载窗（`release`）**：从 `release_before` 前 `20 ms` 至 `release_settled` 后 `350 ms`。
   - 将窗内 `ENC_POS` 与 `AI` 按各自首尾稳态平台归一化至 `[0, 1]`（卸载窗翻转使二者均为 `0 → 1` 方便统一比较）。
3. **四项核心时序辨识算法**（每趟的 `press` 与 `release` 均分别计算）：
   - **① 纯延时最小二乘互相关（`pure_delay_ms`）**：在滞后范围 `[-10.0 ms, +100.0 ms]` 内以 `50 μs` 原生步长（1 帧）搜索使 $\mathrm{MSE}(\tilde{y}_{\mathrm{AI}}[i + L] - \tilde{x}_{\mathrm{ENC}}[i])$ 最小的 $L^*$，同时输出对齐前/后的归一化 RMSE（并折算等效 `gf` 与 `SDK` 残差）；
   - **② 50% 半幅过阈时差（`half_crossing_delay_ms`）**：分别求归一化 `ENC_POS` 与 `AI` 穿过 `0.5` 的精确时刻（线性插值至亚帧），报告 $t_{\mathrm{AI},50\%} - t_{\mathrm{ENC},50\%}$ 作为交叉核验；
   - **③ 纯延时 + 一阶低通滤波联合辨识（`dead_time_ms` + `lpf_tau_ms`）**：对 $\tilde{x}_{\mathrm{ENC}}[k - L_0]$ 施加因果一阶低通滤波器（$\alpha = \Delta T / (\tau + \Delta T)$，粗搜步长 `1 ms` + 精搜步长 `0.1 ms`），报告 $(\Delta t_0, \tau)$、拟合 RMSE 及相对纯延时模型的改善幅度；
   - **④ AI 阶梯刷新周期诊断（`ai_refresh_diagnosis`）**：在 `10 mm/s` 匀速斜坡中段统计连续相同 `ai_sdk` 值的游程长度（run-length）分位数（中位数/P90/最大值）及相邻帧非零跳变间隔分布，判断模拟输出是否存在明显阶梯保持（如 `1 ms`、`5 ms`、`10 ms` 刷新率）。
   - **⑤ 附加参考：`ATL_TORQUE` 相对 `ENC_POS` 与 `AI` 的斜坡时差**：在 `press` 与 `release` 匀速段线性区间评估反馈电流与位置/AI 的相对滞后，供第四阶段动态估力对照。
4. **跨趟、跨速与跨向聚合判定**：
   - 分组汇总 `10 mm/s press (3 趟)`、`10 mm/s release (3 趟)`、`5 mm/s press (2 趟)`、`5 mm/s release (2 趟)` 的中位数、极差及留一趟残差（leave-one-cycle-out）；
   - **纯延时 vs 空间滞回判定**：比较 `10 mm/s` 与 `5 mm/s` 的延时差及 `press` 与 `release` 的延时差，并给出明确工程结论：
     - $|\Delta t| < 1.0\text{ ms}$：无需额外硬件延时补偿；
     - $|\Delta t| \ge 1.0\text{ ms}$：输出建议固化的延时补偿值（原生 `50 μs` 帧数与 `5 ms` 格点数），并注明如延时偏大建议排查 L100-B 仪表滤波参数 `F6-1`。
5. **输出产物**：
   - `results/<session>.dynamic_timing.json`
   - `results/<session>.dynamic_timing.md`（逐趟表、分组汇总表、纯延时 vs 一阶滤波对照、刷新率诊断、工程建议及全部输入 SHA-256）。

### 4.2 `--self-test`
- 在 `e:\A_ZQY\ZR_Experiment\分项实验\04_电流与接触力标定\tmp_selftest`（严禁写 C 盘，`finally` 中彻底删除）构造完整 5 趟合成数据：
  - 含真实 32 位 tick 回卷、3 趟 `10 mm/s` + 2 趟 `5 mm/s` 梯形轨迹；
  - 注入已知纯延时 **`8.0 ms`** + 一阶低通 **`4.0 ms`**（等效群延时约 `12.0 ms`）以及 20 帧（`1.0 ms`）阶梯刷新与合理底噪；
  - 验证 `analyze` 能准确反推出纯延时、半幅延时、`dead_time + tau`（误差 `< 0.5 ms`）、`10 mm/s` 与 `5 mm/s` 一致性，并验证断帧和 SHA-256 篡改会被严格拦截。

---

## 5. 离线编译与验收清单（Codex 完成后须逐项汇报）

1. **VS 构建通过**：
   - 编译 `ZRForceAcquisition.vcxproj` 的 `Release|x64` 与 `Debug|x64`（`/p:EntryPoint=p4_0_dynamic_timing`），`/W4` 下零错误、零警告，产物 `ZRP4DynamicTiming.exe` 与 `gts.dll` 就位；
   - 构建临时目录（如设置 `TMP`/`TEMP`）限定在 E 盘并在结束后清理；
   - 确认既有 `p4_0_ai_staircase` 与 `a0_force_capture` 未受影响。
2. **C++ 离线自检通过**（零 SDK 调用）：
   - `Release` 与 `Debug` 均运行 `--self-test` 返回 `0`，覆盖：5 趟点表校验、`10 mm/s` 停车余量与越界拦截、6 通道 Watch 帧回卷与断帧检测、ADC 安全电压上限（`2.50 V` / `9.90 V`）与速度保护判据；
   - `Release` 运行 `--plan` 返回 `0` 并清晰打印 5 趟方案。
3. **Python 离线自检通过**：
   - 使用工作区 Python 运行 `scripts/p4_0_timing_replay.py --self-test` 返回 `0`，验证已知延时反演精度、断帧/哈希拦截以及 `tmp_selftest` 已彻底删除。
4. **红线确认**：确认未在 C 盘创建任何文件，未执行任何实机读卡或运动操作。
