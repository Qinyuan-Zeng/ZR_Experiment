# 第四阶段 · 电流与接触力标定

更新于 2026-12-03。P4-0 已取得无接触本底和软弹簧低载对照；第三阶段 V2.0 已于 2026-12-03 完成独立盲测收尾并交付冻结模型 `Z-V2-MODEL-01`（`C0_base_clamped`），后续动态对时、正向弹簧接触力标定与分相位独立验收统一按 **全程位置伺服连续接触力估计** 路线衔接。[第三阶段交接规格书](../03_摩擦与残差补偿/空载基准_V2/第四阶段交接规格书_Z-V2-MODEL-01_20261203.md) · [本底记录](results/Z-P4-0_20261201-164838_466_13248.noise.md) · [软弹簧补采 7.8 g](results/Z-P4-0-SOFT-01_repeat-01.md)

- [实验记录索引](实验记录索引.md)按用途定位原始数据、执行记录、拟合结果与模型。
- [采集与标定说明](采集与标定说明.md)保留信号链、运动参数、保护条件、数据字段和复现步骤。

## 已取得的结果

| 实验 | 当前状态 |
|---|---|
| ADC、Watch 与浅压停轴 | 普通 ADC、静止五列 Watch 和浅压停轴已有新台记录。静止 Watch 通过结构检查，AI 量纲及动态对时仍待验证。 |
| MAP-200 准静态电流—力 | 初标使用 2 条完整带载和 2 条完整空载试次。只覆盖同一弹簧与工装、0.5 mm/s 正向压入后稳态保持、16,670／17,670／18,670 pulse、约 20～68 仪表等效 g。 |
| 15,670 pulse 闭环保持旁录 | 反馈约 +488 raw。该工况的保持 DAC 与非零开环接续待确认。 |
| 0～100 DAC 零端首件 | 已完成 0→100→0 DAC 往返和闭环回切，实测反馈 0～7 raw。该实测区间未覆盖 +488 raw。 |
| 后续验证 | 开环加载与初标迁移、动态力关系、更宽量程计量和独立会话评价待开展。 |

初标为 **F = 0.59558 × ΔI − 5.54971**，F 为仪表等效 g，ΔI 为同位置带载减空载的反馈电流 raw。三点拟合 RMSE 为 1.18 g，整对留出 RMSE 为 3.88 g。 [初标模型](models/current_force_preliminary_v1.json) · [拟合结果](results/MAP-200_20261128_last2_loaded_current_force_fit.json)

## 现行路线与第三阶段 V2.0 接口（2026-12-03 更新）

正式带载接触力估计直接接入第三阶段 V2.0 冻结包 `Z-V2-MODEL-01`（`C0_base_clamped`），采用**全程位置伺服下的连续因果估计** $F_{\mathrm{hat}}(t)=K_F[I_{\mathrm{fb}}(t)-I_{0,\mathrm{hat}}(t)]+b_F$，**在接触加载与保持主线中不再执行位置模式至开环电流模式的在线硬切换**。

- **工艺适用域与基线误差量级：** 限定在正向压缩方向（`+1`）、`10,000～22,000 pulse`、`2～20 mm/s` 域内开展标定与验证。盲测 `E 正向 (+1, 37 条)` 的空载 Loading / Arrival / 核心 Hold RMSE 分别为 `11.28 / 5.75 / 8.02 raw`（按初标约 `6.72 / 3.42 / 4.78 gf`），满足保持阶段目标 RMSE ≤10 gf 的空载本底裕度。
- **四项必选工程护栏：** ① 进入接触风险区前显式置 `contact_risk=True` 锁存偏置；② 起步 `0～50 ms` 接触触发设屏蔽窗或提高滤波门限；③ 多项式或短行程轨迹需 ≥30 ms 空载恒速段更新锚定，否则沿用同启动内已核实偏置；④ **严禁在负向（`-1`）退回刚停稳的保持段截取零力基线或归零**，须先经正向（`+1`）自由行程消除反向微下冲积分残余。详见 [第四阶段交接规格书](../03_摩擦与残差补偿/空载基准_V2/第四阶段交接规格书_Z-V2-MODEL-01_20261203.md) 与 [B1/B2 盲测报告](../03_摩擦与残差补偿/空载基准_V2/results/Z-V2-BLIND-01/Z-V2-BLIND-01_B1-B2_独立盲测评价报告_20261203.md)。
- **历史路线对照：** [2026-12-01 路线索引](路线/2026-12-01/README.md)保留 P4-0 至 P4-4 的测力对时、弹簧分级和历史 B0～B3 / 模式切换原稿背景；正式点表、保护和授权按当轮现场协议确认。[实机运行约定](../../经验与规则/编程与运行约定.md)

## 程序入口

| 用途 | Visual Studio 入口 | x64 Release 产物 |
|---|---|---|
| 普通 ADC／Watch | `a0_force_capture`（项目默认） | [ZRForceAcquisition.exe](bin/x64/Release/ZRForceAcquisition.exe)，打开后选 ADC 或 Watch |
| 浅压停轴／MAP-200 | `a0_force_guard` | [ZRForceGuardPilot.exe](bin/x64/Release/a0_force_guard/ZRForceGuardPilot.exe)，直接打开进入浅压首件；MAP-200 由 Codex 按协议启动或在 VS 中配置运行参数 |
| 开环只读旁录 | `a0_open_loop_observer` | [ZRForceOpenLoopObserver.exe](bin/x64/Release/a0_open_loop_observer/ZRForceOpenLoopObserver.exe)，由 Codex 或 VS 按所选旁录模式启动 |
| 保持切换／DAC 档位 | `a0_open_loop_handover` | [ZRForceOpenLoopHandover.exe](bin/x64/Release/a0_open_loop_handover/ZRForceOpenLoopHandover.exe)，直接打开进入保持切换参数页；DAC 档位由 Codex 或 VS 选择对应模式 |

四个主源文件共用 [ZRForceAcquisition.vcxproj](ZRForceAcquisition.vcxproj)，构建时选择一个 `EntryPoint`。保护上界、现场电流及位移限制用当轮确认值。现有维护启动文件随原路径保留。 [参数与模式说明](采集与标定说明.md)

原始文件放在 `data/raw`，参数及运行记录放在 `manifest`，分析输出放在 `results`，模型放在 `models`，离线处理脚本放在 `scripts`。 [分项实验总览](../README.md)
