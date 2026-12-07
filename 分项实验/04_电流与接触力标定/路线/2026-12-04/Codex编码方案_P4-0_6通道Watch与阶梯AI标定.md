# Codex 编码方案：P4-0 6 通道 Watch 预检与压弹簧阶梯 AI 标定

- **日期**：2026-12-04
- **状态**：待 Codex 离线实现、编译与离线自检（**严禁本轮执行任何实机读卡、开卡或轴运动**）
- **所属阶段**：第四阶段 `分项实验/04_电流与接触力标定`（衔接第三阶段 V2.0 冻结模型 `Z-V2-MODEL-01`）
- **协议 ID**：`Z-P4-0-AI-STAIR-01`

> **2026-12-04 坐标修订（待实机确认）**  
> 当前实现采用协议 Z-P4-0-AI-STAIR-02。按本轮现场提供的接触点 14,600 pulse，将原接触基准 15,670 pulse 下的阶梯整体平移 −1,070 pulse，保留各档相对压入量。新点表为 14,330 → 15,600 → 17,100 → 18,600 → 20,100 → 17,100 → 14,330 pulse，首尾目标距接触点 270 pulse。初始转场、路径校核、最终回程及相关日志均采用新点表，速度、加速度、采录时序及保护阈值沿用原设置。以下正文保留协议 01 的编码与验收基线，回放程序按会话协议区分点表。

---

## 0. 硬性边界与必读文件

在编写任何代码前，请先阅读以下工作区文件：
1. `AGENTS.md`
2. `经验与规则/编程与运行约定.md`
3. `经验与规则/采样与实验数据规则.md`
4. `分项实验/04_电流与接触力标定/ZRForceAcquisition.vcxproj`
5. `分项实验/04_电流与接触力标定/src/p4_0_soft_contact.cpp`
6. `分项实验/04_电流与接触力标定/src/a0_force_capture.cpp`
7. `分项实验/02_等效惯性电流辨识/include/watch_capture.hpp`
8. `分项实验/02_等效惯性电流辨识/include/matched_motion.hpp`

### 必须严格遵守的红线
1. **严禁实机操作**：本次任务仅完成代码编写、VS 工程接入、编译构建与纯离线自检；**禁止**调用控制卡、执行 `--preflight` / `--probe-watch6` / `--run-staircase` 或任何触发硬件的命令。
2. **严禁向 C 盘写入任何文件或临时目录**：
   - 所有新建源码、脚本、构建输出与自检临时文件必须严格位于 `e:\A_ZQY\ZR_Experiment\分项实验\04_电流与接触力标定\` 下。
   - Python / C++ 离线自检若需临时文件，须使用内存流或在 `e:\A_ZQY\ZR_Experiment\分项实验\04_电流与接触力标定\tmp_selftest` 下显式指定 `dir=...`（禁止使用默认指向 `C:\Users\...\AppData\Local\Temp` 的 `TemporaryDirectory()`），测试结束后彻底清理 `tmp_selftest`。
   - 命令行构建或运行脚本时，不要将日志或临时产物重定向到 C 盘。
3. **不破坏既有入口与数据**：不得修改已有的 `a0_*.cpp`、`p4_0_soft_contact.cpp`、`p4_0_replay.py`、历史原始数据或第三阶段冻结文件；保持 `ZRForceAcquisition.vcxproj` 默认 `EntryPoint` 为 `a0_force_capture`。

---

## 1. 交付文件清单

所有文件均位于 `e:\A_ZQY\ZR_Experiment\分项实验\04_电流与接触力标定\`：

1. **新增 C++ 主入口**：`src/p4_0_ai_staircase.cpp`
2. **更新 VS 工程**：`ZRForceAcquisition.vcxproj`（注册 `EntryPoint=p4_0_ai_staircase`，产物 `bin/x64/Release/p4_0_ai_staircase/ZRP4AiStaircase.exe`）
3. **新增离线回放与标定脚本**：`scripts/p4_0_staircase_replay.py`

---

## 2. C++ 程序详细规格（`src/p4_0_ai_staircase.cpp`）

### 2.1 复用公共头与硬件常量
复用 `matched_motion.hpp`（已包含 `watch_capture.hpp` 和 `gts.h`），核 2、轴 1、AI 通道 1：
- `protocol = "Z-P4-0-AI-STAIR-01"`
- `adcChannel = 1`
- `siteLower = 0L`，`siteUpper = 25000L`（pulse）
- `stepSpeed = 1.0`（mm/s），`stepAcceleration = 20.0`（mm/s²）
- `transferSpeed = 1.0`（mm/s），`transferAcceleration = 20.0`（mm/s²）
- `followLimitMax = 500.0`（pulse，同时取控制器已有更严上限 `Axis::setFollowLimit`）
- `adcSaturationV = 9.90`（V）
- `softSpringSafetyAdcV = 2.50`（V，对应软弹簧约 250 g 安全保护上界，命名常量清晰标注以便后续硬弹簧复用）
- `monitorGap = 50ms`，`sampleWait = 5ms`，`adcPollPeriod = 10ms`
- 每档时序：`settleWait = 1500ms`，`watchCaptureDuration = 2500ms`（约 `50,000` 帧，`watchReadCapacity = 100000UL`），`postCaptureHold = 1000ms`（每档总静止观察时长约 `5.0～5.5 s`）

### 2.2 Watch 6 通道配置（对接第三阶段 V2.0 冻结模型）
```cpp
const std::array<TWatchVar, 6> watchChannels{{
    {WATCH_VAR_PRF_LOOP,   1,    1},  // 1201  卡内中断计数 (tick)
    {WATCH_VAR_ENC_POS,    axis, 1},  // 30000 编码器位置 (pulse)
    {WATCH_VAR_ATL_TORQUE, axis, 1},  // 61201 有符号反馈电流 (raw)
    {WATCH_VAR_PRF_POS,    axis, 1},  // 6000  规划器位置 (pulse)
    {WATCH_VAR_PRF_VEL,    axis, 1},  // 6001  规划器速度 (pulse/50us tick)
    {WATCH_VAR_AI,         adcChannel, 1},  // 33000 力传感器模拟量 AI1 (ai_sdk)
}};
```
Watch CSV 表头固定为：
```text
frame,card_tick_sdk,encoder_position_raw,current_feedback_raw,planner_position_watch,planner_velocity_watch,ai_sdk
```

### 2.3 软弹簧预设阶梯点表（结构体数组化，方便后续扩展硬弹簧预设）
```cpp
struct StepSpec {
    int stepIndex;          // 1..7
    const char* direction;  // "start", "ascending", "descending"
    long targetPulse;
    double nominalForceG;   // 仅用于控制台展示与离线参考，不参与拟合
};

constexpr std::array<StepSpec, 7> softSpringSteps{{
    {1, "start",      15400,   0.0},
    {2, "ascending",  16670,  24.0},
    {3, "ascending",  18170,  60.0},
    {4, "ascending",  19670,  96.0},
    {5, "ascending",  21170, 132.0},
    {6, "descending", 18170,  60.0},
    {7, "descending", 15400,   0.0},
}};
```

### 2.4 命令行参数与交互式 EXE 菜单
遵守 `编程与运行约定.md`（零参数默认点表、启动先说明目的/运动/参数/保护、现场一键确认开始或退出，无需手输口令或长协议号）：

1. **离线参数（零 SDK 调用）**：
   - `--plan`：打印实验目的、协议 ID、6 通道 Watch 列表、7 档阶梯点表、速度/加速度/停留时长、保护参数与预计总耗时，退出码 0。
   - `--self-test`：运行全部纯离线单元测试（见第 5 节），退出码 0。
2. **实机只读/执行参数**（供 Codex 授权批处理或 VS 调试）：
   - `--preflight`：独立只读检查轴状态（位置、规划位置、速度、模式、使能、报警、限位、跟随误差、实际 `GTN_GetStopDec`、全路径停车余量、Timer/Background Watch 空闲状态及当前 AI1 电压），不运动、不配置 Watch。
   - `--probe-watch6`：执行 2 秒静止 6 通道 Watch + 普通 ADC 预检（不触发轴运动，用于先验证固件支持 6 通道与无断帧）。
   - `--run-staircase`：进入阶梯标定流程（启动打印方案摘要并要求交互确认 `Y` 后执行；若传入 `--run-staircase --authorized`，供 Codex 在用户明确授权后直接执行采集且跳过末尾交互等待，并将读数状态记为 `pending_offline_entry`，由用户后续通过离线脚本或交互录入补充）。
3. **无参直接打开 EXE（现场默认交互模式）**：
   - 设置控制台 UTF-8（`SetConsoleOutputCP(CP_UTF8)` 和 `SetConsoleCP(CP_UTF8)`）；
   - 打印实验目的、6 通道 Watch 配置、7 档阶梯点表、运动速度与停留时间、保护边界；
   - 显示菜单：`请选择模式：1 6通道Watch静止预检(2s，不动轴) | 2 软弹簧多点阶梯AI标定(7档自动运行，结束后统一录入仪表读数) | Q 退出 > `；
   - 选择后再次简要提示保护条件，请求一键确认：`核对现场安全条件后输入 Y 开始，其他任意输入退出 > `。

### 2.5 模式 1：6 通道 Watch 静止预检（`runWatch6Probe`）
- 会话 ID：`sessionId("Z-P4-0-W6_")`
- 连接控制卡 → 校验核周期为 `50000 ns` → 读取 `GTN_GetAdcFilterPrm` 与轴前后快照（`GTN_GetEncPos`、`GTN_GetEncVel`、`GTN_GetAtlTorque`、`GTN_GetPrfPos`、`GTN_GetPrfVel`）→ 配置 6 通道 Watch（校验 `GTN_AddWatchVar` 和 `GTN_GetWatchVar` 布局回读、`varCount == 6`）→ 开启 Watch 采集 `2 s` 并同步每 `10 ms` 轮询普通 ADC（`GTN_GetAdc` + `GTN_GetAdcValue`）→ 停止 Watch 并批读 6 列 → 校验列等长、未触及读取容量、32 位 tick 回卷安全、零断帧、全帧在 `watch_before/watch_after` 卡时钟区间内、`afterRead.time == stopped.time && afterRead.head == stopped.head`。
- 落盘：
  - `manifest/<session>.txt`
  - `data/raw/<session>.watch.csv`
  - `data/raw/<session>.adc.csv`
  - `data/raw/<session>.batches.csv`
- 打印 6 通道帧数、`ai_sdk` 中位数/标准差、`adc_count`/`adc_v` 中位数、位置跨度与验收结论，安全关闭控制卡。

### 2.6 模式 2：全自动多点阶梯 AI 标定（`runStaircase`）
**关键要求：全过程 7 个阶梯自动连续执行，中途不暂停等待键盘输入；所有阶梯跑完、轴回到未接触零点 `15,400 pulse`、原始数据全部落盘且控制卡完成 `GTN_Close` 安全断开之后，再一次性录入全部 7 个仪表读数。**

详细执行顺序：
1. **初始化与预检**：
   - 生成会话 ID `sessionId("Z-P4-0-AI_")`，创建 `manifest/<session>.txt`、`data/raw/<session>.monitor.csv`。
   - 开卡连接 → 校验核周期 `50000 ns` → 读取 `GTN_GetAdcFilterPrm` → 调用 `motor.setFollowLimit(followLimitMax)` → 读当前轴状态 `initial = motor.read()`（要求停稳、模式 2、TRAP、使能、无报警、无限位、跟随误差正常）→ 读 `GTN_GetStopDec` 计算停车余量 `stopReserve`：
     $$\text{stopReserve} = \text{followLimit} + 10 + v_{\max} \cdot T_{\text{gap}} + \frac{v_{\max}^2}{2 a_{\text{smooth}}}$$
   - **全路径包络校核**：检查 `min(initial.x, 15400) - stopReserve >= siteLower` 且 `max(initial.x, 21170) + stopReserve <= siteUpper`，不满足则立即报错退出、不发起运动。
   - 核查 Watch Timer 组与 Background 组空闲。
2. **初始自动转场至 `15,400 pulse`**：
   - 将实时监控边界设为 `[min(initial.x, 15400) - 10, max(initial.x, 21170) + 10]`。
   - 若 `!initial.at(15400)`，调用 `setTrap(15400, transferSpeed, transferAcceleration, ...)` → `issue()` → `settle(...)` 移至 `15,400 pulse` 停稳。
   - 转场完成后收紧运动包络至 `[15400 - 10, 21170 + 10]`。
3. **循环执行 7 个阶梯（`k = 1..7`，全自动不等待键盘）**：
   - **移动至目标档位**：若 `k > 1`，设置 TRAP（`stepSpeed = 1.0 mm/s`，`stepAcceleration = 20.0 mm/s²`）→ `issue()` → `settle(...)`（超时上限 `abs(delta_mm) / stepSpeed + 4.0` s）。
   - **控制台清晰提示**：
     ```text
     >>> [档位 k/7 · 上行] 已停稳于 18170 pulse — 请观察并记下仪表稳定读数 (停留约 5.5 s)...
     ```
   - **阶段 A（`1.5 s` 稳定等待）**：每 `5 ms` 调用 `motor.read()`，确认 `atTailPosition(target)` 且位置稳定无漂移（使用 `TailWindow` 持续核查）且 AI1 电压安全。
   - **阶段 B（`2.5 s` 6 通道 Watch + 同步普通 ADC 采录）**：
     - 创建本档 3 个文件：
       - `data/raw/<session>_step0k.watch.csv`
       - `data/raw/<session>_step0k.adc.csv`（表头：`sample,host_voltage_begin_us,host_voltage_end_us,host_raw_begin_us,host_raw_end_us,voltage_v,adc_raw,voltage_clock_raw,adc_clock_raw,voltage_rc,adc_rc`）
       - `data/raw/<session>_step0k.batches.csv`
     - `card.configure(watchChannels)` → 记录 `watch_before` 卡时钟 → `card.start()` → 验证 `started.run && started.varCount == 6`；
     - 在 `2.5 s` 窗口内循环（约每 `10 ms` 一次，同时保证 `motor.read()` 监控间隔 `< 50 ms`）：调用 `motor.read()` 校验停稳与安全边界 + 同步调用 `GTN_GetAdc` 和 `GTN_GetAdcValue` 写入 `step0k.adc.csv`；
     - `card.stop()` → 记录 `watch_after` 卡时钟 → 批读 6 列（`readColumns(..., 100000, watchChannels)`）→ 落盘 `step0k.watch.csv` → 校验帧完整性与零断帧；
     - **注意**：Watch 读盘耗时约 `0.1～0.3 s`，落盘完成后须**重置 `previousMonitor = {}`**，避免紧接其后的下一次监控把文件 I/O 耗时误判为 `> 50 ms` 监控超时！
     - 计算并缓存本档统计摘要（`StepSummary`：`watch_frames`、`ai_sdk` 中位数/SD、`adc_count` 中位数/SD、`adc_v` 中位数/SD、`current_raw` 中位数、`enc_pos` 最小/最大），并打印一行即时摘要：
       ```text
         档位 k/7 采录完成: 帧数=50xxx | Watch AI中位数=xxxx.x | ADC=x.xxxx V (xxxx count) | 电流=xxx raw
       ```
   - **阶段 C（`1.0 s` 观察余量保持）**：每 `5 ms` 调用 `motor.read()` 维持监控，确保操作者看清并记下本档读数后自动切入下一档。
4. **安全结束、先落盘并关闭控制卡**：
   - 第 7 档（`15,400 pulse` 未接触位）完成后，先写出初始 `data/raw/<session>.meter_readings.csv`（此时 `meter_g` 列留空，确保哪怕后面终端意外关闭，所有原始数据与每档摘要均已完整保存）；
   - 调用 `card.cleanup()` 恢复原 Watch 组并关闭控制卡（`GTN_Close`）；
   - 确认 `complete && card.cleanupOk` 后，再进入末尾批量录入。
5. **末尾一次性录入 7 档仪表读数（交互模式）**：
   - 在控制台打印完整的 7 档汇总表（`档位 | 方向 | 目标(pulse) | Watch AI中位数(SDK) | ADC电压(V) | ADC计数 | 电流(raw)`）；
   - 提示用户一次性输入全部 7 个仪表读数（单位 `g`）：
     ```text
     全部 7 档采录已完成，轴已安全停稳于 15400 pulse 且控制卡已断开。
     请按 1~7 档顺序一次性输入记录的仪表读数（单位 g，空格或逗号分隔），或输入 S 跳过稍后离线填写 >
     ```
   - 解析输入（实现独立纯函数 `parseMeterReadings(line, expectedCount)`，支持空格/制表符/逗号/中文逗号分隔，校验恰好 7 个有限实数、且在合理范围 `[-50.0, 2000.0]`）；若格式不对，给出具体错误原因并允许重试，不退出丢数据。
   - 回显确认表（`档位 | 方向 | pulse | 仪表读数(g) | Watch AI(SDK) | ADC(V)`），询问 `确认写入以上 7 个读数？[Y 确认 / N 重输 / S 跳过] > `。
   - 确认 `Y` 后，更新写入 `data/raw/<session>.meter_readings.csv`，并在 `manifest/<session>.txt` 末尾追加 `meter_readings_status=recorded`（跳过则记 `pending_offline_entry`）。

### 2.7 实时安全监控（`Monitor` 回调）
在所有运动、转场与保持期间（每 `5 ms` 轮询），`Monitor` 必须检查：
1. `!stopRequested()`（响应 `Q` 或 `Ctrl+C`）；
2. 监控时间间隔 `<= 50 ms`（仅在单段连续监控内生效，每档 Watch 读盘结束后显式复位计时起点）；
3. 实际位置在当前允许包络内，`abs(planV) <= activeSpeedCap + 0.05`；
4. 跟随误差 `abs(error) < followLimit` 且 `abs(x - planX) < followLimit`；
5. 调用 `GTN_GetAdc(core, adcChannel, &volts, 1, &adcClock)`：要求 `rc == 0`、`isfinite(volts)`、`|volts| < adcSaturationV (9.90 V)` 且 `|volts| < softSpringSafetyAdcV (2.50 V)`；
6. 任何异常触发 `catch` 分支 → 立即 `motor.abort(log)` 平滑停车 → 若 Watch 正在运行则停止并尽可能保存已有帧 → 记录 `error=...` 与 `outcome=incomplete` → `card.cleanup()` 安全退出。

### 2.8 `meter_readings.csv` 格式约定
```csv
step_index,direction,target_pulse,nominal_force_g,watch_frames,watch_ai_median_sdk,watch_ai_sd_sdk,adc_count_median,adc_v_median,current_median_raw,enc_pos_min_pulse,enc_pos_max_pulse,meter_g
1,start,15400,0,50012,-2.0,3.41,-2,-0.00061035,455,15399,15400,0.0
...
```

---

## 3. VS 工程修改规格（`ZRForceAcquisition.vcxproj`）

在 `分项实验/04_电流与接触力标定/ZRForceAcquisition.vcxproj` 中：
1. 在 `PropertyGroup` 中补充：
   ```xml
   <OutDir Condition="'$(EntryPoint)'=='p4_0_ai_staircase'">$(OutDir)$(EntryPoint)\</OutDir>
   <TargetName Condition="'$(EntryPoint)'=='p4_0_ai_staircase'">ZRP4AiStaircase</TargetName>
   ```
2. 在 `<ItemGroup>` 的 `<ClCompile>` 中补充：
   ```xml
   <ClCompile Include="src\p4_0_ai_staircase.cpp">
     <ExcludedFromBuild Condition="'$(EntryPoint)'!='p4_0_ai_staircase'">true</ExcludedFromBuild>
   </ClCompile>
   ```
3. 在 `<Target Name="ValidateEntryPoint">` 的 `Condition` 中补充 `And '$(EntryPoint)'!='p4_0_ai_staircase'`。
4. 核对 Debug|x64 与 Release|x64 均符合条件排除规则，构建后 `PostBuildEvent` 自动将 `gts.dll` 复制到 `bin\x64\Release\p4_0_ai_staircase\`。

---

## 4. Python 离线回放与标定脚本规格（`scripts/p4_0_staircase_replay.py`）

纯 Python 3 标准库实现（不引入第三方依赖），严格无硬件调用：

### 子命令
1. `probe <session> [--output <json>]`
   - 核验 `manifest/<session>.txt`、`data/raw/<session>.watch.csv` / `.adc.csv` / `.batches.csv` 的 SHA-256 与完整性；
   - 校验 6 列齐全、帧数与 `watch_frames` 一致、50 μs `card_tick_sdk` 32 位回卷连续且零断帧、`watch_discontinuities == 0`、`core_period_ns == 50000`；
   - 输出 6 通道各列中位数、标准差、极值、普通 ADC 对比统计及结构验收结论 JSON。
2. `calibrate <session> [--readings-csv <path>] [--readings <v1 v2 ... v7>] [--output-prefix <path>]`
   - 读取并逐档校验全部 7 个阶梯的 `.watch.csv`、`.adc.csv`、`.batches.csv` 以及 `.meter_readings.csv`（若提供 `--readings`，优先使用传入的 7 个仪表读数，同时记录来源）；
   - 每档核验：
     - 6 通道 50 μs 零断帧与帧数一致；
     - 编码器停稳跨度 `enc_pos_max - enc_pos_min`（超过 `10 pulse` 标为异常）；
     - 所有 ADC 样本返回码为 0、非饱和；
   - 线性回归与关键指标：
     - **通道语义核验**：拟合 `watch_ai_median_sdk = m * adc_count_median + c` 与 `watch_ai_median_sdk` 对 `adc_v_median`，确认 Watch `AI 33000` 是否直接等于有符号 ADC count；
     - **主标定关系**：拟合
       - `F_g = k_sdk * ai_sdk + b_sdk`（及换算牛顿 `F_N`，`FORCE_N_PER_GF = 0.00980665`）
       - `F_g = k_v * adc_v + b_v`
     - **精度与质量审计**：
       - 全 7 点与仅上行 5 点的拟合 `RMSE (g / N)`、最大绝对残差、留一档交叉验证（leave-one-step-out）RMSE；
       - 下行滞回差：对比档位 6 与档位 3（同在 `18,170 pulse`）在 `meter_g`、`ai_sdk` 和残差上的差值；
       - 回零漂移：对比档位 7 与档位 1（同在 `15,400 pulse`）的 `meter_g`、`ai_sdk` 与 `adc_v` 差值；
       - 静止力等效噪声 $\sigma_F = \text{SD}(\text{ai\_sdk}_{\text{zero}}) \times |k_{\text{sdk}}|$（分别以 `gf` 与 `N` 报告）；
       - **3.0 N（305.91 gf）量程余量外推**：基于拟合斜率估算 3.0 N 对应的 `ai_sdk` 与 `adc_v` 及其占 `±10 V / ±32767` 的比例；
   - 输出 `results/<session>.ai_calibration.json` 与可读总结 `results/<session>.ai_calibration.md`（保留所有输入文件 SHA-256）。
3. `verify-weights --calibration <ai_calibration.json> --sessions <s1 ...> --weights-g <w1 ...> [--output <json>]`
   - 用于后续手放 `20 g / 50 g` 标准砝码采得的静止 Watch/ADC 会话做独立反验，对比 `F_hat(ai_sdk)` 与标准砝码质量，输出逐点误差与最大绝对误差。
4. `--self-test`
   - 在 `e:\A_ZQY\ZR_Experiment\分项实验\04_电流与接触力标定\tmp_selftest`（严禁写 C 盘）构造合成 6 通道 probe 会话与 7 档 staircase 会话（含正常线性数据、已知滞回、断帧故障注入与砝码反验用例），完整测试 `probe`、`calibrate`、`verify-weights` 与异常拦截，并在 `finally` 块彻底删除 `tmp_selftest`。

---

## 5. 离线编译与验收清单（Codex 完成后须逐项报告）

1. **VS 构建通过**：
   - 使用 MSBuild 编译 `ZRForceAcquisition.vcxproj` 的 `Release|x64` 与 `Debug|x64`（`/p:EntryPoint=p4_0_ai_staircase`），要求 `/W4` 下零错误、零警告；
   - 核对 `bin\x64\Release\p4_0_ai_staircase\ZRP4AiStaircase.exe` 与 `gts.dll` 均存在；
   - 确认既有 `EntryPoint=a0_force_capture` 未受影响（可做一次快速回归编译确认）。
2. **C++ 离线自检通过**（零硬件调用）：
   - 运行 `ZRP4AiStaircase.exe --plan`，确认输出完整 7 档点表、6 通道配置与保护参数；
   - 运行 `ZRP4AiStaircase.exe --self-test`，覆盖：
     - 7 档点表顺序与范围校验；
     - 停车余量正常通过与越界拦截（如超 `25,000 pulse` 或低端不足）；
     - 6 通道 Watch 帧校验（含 32 位 tick 回卷、断帧拦截、列长不等拦截）；
     - 末尾批量读数解析（空格分隔、逗号分隔、中文逗号、多余空格、数量不符拦截、非数字拦截、越界值拦截）；
     - 确认退回零点与安全电压上限判定逻辑。
3. **Python 离线自检通过**：
   - 运行 `python scripts/p4_0_staircase_replay.py --self-test`，退出码为 0，且运行结束后 `tmp_selftest` 已被彻底清理。
4. **C 盘零写入核查**：
   - 明确确认本次所有新建/修改文件与临时测试目录均位于 `e:\A_ZQY\ZR_Experiment\` 下，未在 C 盘创建任何文件，未调用任何控制卡硬件接口。
