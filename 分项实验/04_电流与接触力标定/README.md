# 第四阶段 · 电流与接触力标定

更新于 2026-12-07。**P4-0 测量链路/硬弹簧摸底与 P4-1 硬弹簧带载动态开发集（`pilot_4` + `dev_32`）均已完成并经只读复核结项**：32 条带载动态（标称 `0～3.0 N`、`TRAP 4/10 mm/s` + 分段/预压五次 `PVT`）全部零断帧、100% 落入 V2.0 严格域，峰值电流 `1,172～1,183 raw (1.41～1.42 A)` 未触 `1,333 raw` 预警；汇总跨块 OOF 消融支持主线 `A2`（`Z-V2-MODEL-01` + 四项护栏，核心 Hold RMSE **`4.13 gf (0.040 N)`**、对齐 Loading RMSE **`5.88 gf`** / 未对齐 `18.27 gf`，线性候选 $K_F = 0.540774\ \mathrm{gf/raw}$ / `4.419 N/A`、$b_F = -2.2467\ \mathrm{gf}$；注 `G1_10mm_s` 子组 `A_MLP` 种子 43 略优）。接触门限 $F_{\min}$ 仅留空载虚警侧参考（`P99.9 = 13.79 gf`），仍不宜冻结，待结合最低必检力档与 P4-3 独立验收一并核验。[P4-1 开发报告](results/P4-1_硬弹簧带载动态标定与消融开发报告_20261207.md) · [P4-0 汇总报告](results/P4-0_测量链路标定与动态对时汇总报告_20261204.md) · [链路固化参数](models/p4_0_ai_link_v1.json) · [硬弹簧档案](models/p4_0_hard_spring_v1.json) · [2026-12-04 现行路线](路线/2026-12-04/README.md) · [第三阶段交接规格书](../03_摩擦与残差补偿/空载基准_V2/第四阶段交接规格书_Z-V2-MODEL-01_20261203.md)

- [实验记录索引](实验记录索引.md)按用途定位原始数据、执行记录、拟合结果与模型。
- [采集与标定说明](采集与标定说明.md)保留信号链、运动参数、保护条件、数据字段和复现步骤。

## 已取得的结果

| 实验 | 当前状态 |
|---|---|
| **P4-0 6 通道 Watch 预检**（2026-12-04） | 已通过（`Z-P4-0-W6_20261204-112005_836_47928`，`40,218` 帧零断帧、缓冲阈值 `6,100,805` 帧），同帧支持 `PRF_LOOP / ENC_POS / ATL_TORQUE / PRF_POS / PRF_VEL / AI`。 |
| **P4-0 压弹簧阶梯 AI 标定**（2026-12-04） | 已完成两轮 7 档（14 点，`-0.4～126.7 g`）标定并跨组盲测通过。确认 `Watch AI 33000` 与 ADC count **1:1 等价**；联合公式 **$F\,[\mathrm{gf}] = 0.0297521 \cdot \mathrm{ai\_sdk} + 0.0112$**（标定集 RMSE `0.119 gf`，跨组 `0.097 / 0.145 gf`），$K_V = 97.487\ \mathrm{gf/V}$（`0.9560 N/V`）；高量程 `3.24 N` 时同一台 L100-B 目视约 `330 g` 支持外推量级。 |
| **P4-0 预压软弹簧动态对时**（2026-12-04） | 已完成 5 趟（`10 mm/s × 3` + `5 mm/s × 2`、`400 mm/s²`）测试并固化。当前仪表设置下的离线有效对齐量为 **`+24.3125 ms`**（实际回放平移 `+486` 原生帧 = `24.30 ms` / 约 `+5` 个 5 ms 格点），保持仪表设定不变，后续动态评价统一做离线真值对齐并并列报告原始与对齐指标。 |
| **P4-0 主战硬弹簧特性摸底**（2026-12-04） | 已完成 `pilot_1N`（`172354`）与 `full_3p2N`（`172459`）两趟 `0.5 mm/s` 力保护慢扫。初触 `16,507～16,546 pulse`，慢扫插值+模型换算得 `0.2～3.0 N` 目标脉冲 **`16,642～18,266`**（两趟在 `0.2/0.5/1.0 N` 三个重叠点重复性 `1～3 μm`），三段渐硬刚度 `1.522 / 1.647 / 2.093 N/mm`，加卸载滞回中位数为原始 `+7.40 gf` / 对齐 `+11.65 gf`；单段 `0.2 → 3.0 N` `0.4 s` 五次轨迹落在 V2.0 域内；`3.24 N` 慢扫峰值电流 `1,237 raw / 1.484 A`；扣 `P1` 后慢扫宽量程预览 RMSE `3.621 gf`（`0.5230 gf/raw`）。 |
| 软弹簧参考边界（2026-12-04） | 实测 `15,600～20,100 pulse` 刚度 `24.18 gf/mm`（`0.2371 N/mm`），已完成链路标定与对时使命。 |
| MAP-200 历史准静态初标（2026-11-28） | 历史参考：2 条带载 + 2 条空载、`0.5 mm/s`、`20～68 gf`，斜率 `0.59558 gf/raw`。 |
| 15,670 闭环旁录 / 0～100 DAC 零端首件 | 历史开环摸底留档；原 `P4-2` 电流模式切换迁移已自 2026-12-04 起后置至第五阶段前置准入。 |
| **P4-1 硬弹簧带载动态开发集与消融**（2026-12-07） | 已完成 `pilot_4`（`102012`）与 `dev_32`（`103323`，同日同一程序会话 Block 1/2 各 16 条，0 断帧、100% V2 域内、峰值电流 `1,172～1,183 raw / 1.41～1.42 A`）并经只读复核结项。汇总跨块 OOF 评价中主线 `A2` 领先 `A_static / A0 / A1 / A_MLP / A3`（注 `G1_10mm_s` 子组 `A_MLP` 种子 43 略优）：核心 Hold RMSE **`4.13 gf`**（全 32 条最差 `6.63 gf`）、对齐 Loading RMSE **`5.88 gf`**（未对齐 `18.27 gf`）、联合线性候选 $K_F = 0.540774\ \mathrm{gf/raw}$（`4.419 N/A`）、$b_F = -2.2467\ \mathrm{gf}$（线性 Max `16.19 gf` 优于二次 `17.64 gf`）。因标称 `0.2 N` 实测仅 `5.66～6.85 gf`，空载 `P99.9 = 13.79 gf` 仅作虚警侧参考，接触门限暂不冻结。详见 [P4-1 开发报告](results/P4-1_硬弹簧带载动态标定与消融开发报告_20261207.md)。 |
| 后续主线（P4-2 冻结 → P4-3 独立验收） | 确认冻结线性估力模型与分相位验收门槛，针对接触门限补做最低必检力档的检出率/虚警率/滞后核验，另启独立会话开展 `Z-P4-3-VAL-01` 独立验收并交付第五阶段。 |

[P4-0 固化链路参数](models/p4_0_ai_link_v1.json) · [主战硬弹簧档案](models/p4_0_hard_spring_v1.json) · [历史初标模型](models/current_force_preliminary_v1.json)

## 现行路线与第三阶段 V2.0 接口（2026-12-04 更新）

正式带载接触力估计直接接入第三阶段 V2.0 冻结包 `Z-V2-MODEL-01`（`C0_base_clamped`），采用**全程位置伺服下的连续因果估计** $F_{\mathrm{hat}}(t)=K_F[I_{\mathrm{fb}}(t)-I_{0,\mathrm{hat}}(t)]+b_F$，**在接触加载与保持主线中不再执行位置模式至开环电流模式的在线硬切换**（原 `P4-2` 模式切换后置至第五阶段前置准入）。

- **工艺适用域与基线误差量级：** 限定在正向压缩方向（`+1`）、`10,000～22,000 pulse`、`2～20 mm/s` 域内开展标定与验证。盲测 `E 正向 (+1, 37 条)` 的空载 Loading / Arrival / 核心 Hold RMSE 分别为 `11.28 / 5.75 / 8.02 raw`（按初标约 `6.72 / 3.42 / 4.78 gf`），满足保持阶段目标 RMSE ≤10 gf 的空载本底裕度。
- **四项必选工程护栏：** ① 进入接触风险区前显式置 `contact_risk=True` 锁存偏置；② 起步 `0～50 ms` 接触触发设屏蔽窗或提高滤波门限；③ 多项式或短行程轨迹需 ≥30 ms 空载恒速段更新锚定，否则沿用同启动内已核实偏置；④ **严禁在负向（`-1`）退回刚停稳的保持段截取零力基线或归零**，须先经正向（`+1`）自由行程消除反向微下冲积分残余。详见 [第四阶段交接规格书](../03_摩擦与残差补偿/空载基准_V2/第四阶段交接规格书_Z-V2-MODEL-01_20261203.md) 与 [B1/B2 盲测报告](../03_摩擦与残差补偿/空载基准_V2/results/Z-V2-BLIND-01/Z-V2-BLIND-01_B1-B2_独立盲测评价报告_20261203.md)。
- **路线版本入口：** 现行方案见 [2026-12-04 V2.0 衔接路线](路线/2026-12-04/README.md)；[2026-12-01 路线索引](路线/2026-12-01/README.md) 留存原稿背景备查。正式点表、保护和授权按当轮现场协议确认。[实机运行约定](../../经验与规则/编程与运行约定.md)

## 程序入口

| 用途 | Visual Studio 入口 | x64 Release 产物 |
|---|---|---|
| **6 通道 Watch 预检 / 阶梯 AI 标定** | `p4_0_ai_staircase` | [ZRP4AiStaircase.exe](bin/x64/Release/p4_0_ai_staircase/ZRP4AiStaircase.exe)，双击选 1（2 s 静止预检）或 2（7 档阶梯标定） |
| **预压软弹簧动态对时** | `p4_0_dynamic_timing` | [ZRP4DynamicTiming.exe](bin/x64/Release/p4_0_dynamic_timing/ZRP4DynamicTiming.exe)，双击确认后自动完成 5 趟往返并退回停泊位 |
| **硬弹簧带载动态开发集（TRAP + 五次 PVT）** | `p4_1_loaded_dev` | [ZRP4LoadedDev.exe](bin/x64/Release/p4_1_loaded_dev/ZRP4LoadedDev.exe)，双击选 1（`pilot_4` 首件 4 条）或 2（`dev_32` 正式 32 条） |
| **硬弹簧力保护特性扫测** | `p4_0_hard_spring_probe` | [ZRP4HardSpringProbe.exe](bin/x64/Release/p4_0_hard_spring_probe/ZRP4HardSpringProbe.exe)，双击选 1（`1.0 N` 试探）或 2（`3.2 N` 全量程扫测） |
| 普通 ADC／Watch | `a0_force_capture`（项目默认） | [ZRForceAcquisition.exe](bin/x64/Release/ZRForceAcquisition.exe)，打开后选 ADC 或 Watch |
| 浅压停轴／MAP-200 | `a0_force_guard` | [ZRForceGuardPilot.exe](bin/x64/Release/a0_force_guard/ZRForceGuardPilot.exe)，直接打开进入浅压首件；MAP-200 由 Codex 按协议启动或在 VS 中配置运行参数 |
| 开环只读旁录 | `a0_open_loop_observer` | [ZRForceOpenLoopObserver.exe](bin/x64/Release/a0_open_loop_observer/ZRForceOpenLoopObserver.exe)，由 Codex 或 VS 按所选旁录模式启动 |
| 保持切换／DAC 档位 | `a0_open_loop_handover` | [ZRForceOpenLoopHandover.exe](bin/x64/Release/a0_open_loop_handover/ZRForceOpenLoopHandover.exe)，直接打开进入保持切换参数页；DAC 档位由 Codex 或 VS 选择对应模式 |

各主源文件共用 [ZRForceAcquisition.vcxproj](ZRForceAcquisition.vcxproj)，构建时选择一个 `EntryPoint`。保护上界、现场电流及位移限制用当轮确认值。现有维护启动文件随原路径保留。 [参数与模式说明](采集与标定说明.md)

原始文件放在 `data/raw`，参数及运行记录放在 `manifest`，分析输出放在 `results`，模型放在 `models`，离线处理脚本放在 `scripts`。 [分项实验总览](../README.md)
