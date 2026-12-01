# 第四阶段 · 电流与接触力标定

更新于 2026-11-29。已有新台准静态初标和零端 DAC 低档对照。开环保持接续、接触动态标定及独立会话验证待开展。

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

## 工艺预校核与正式验证入口

候选工艺为固定正向接近、接触检测及轻触预载、位置／电流模式切换、开环电流加载、力保持和卸载。接近速度待核对弹簧刚度、质量或已确认动力学、预载、响应时间、制动与行程、允许峰值力后冻结。5～15 mm/s 和 5～10 mm/s 属候选接近范围，0～5 N 属待标定的目标力程。必要带载轻触作为本阶段前置验证，单独确认保护和运行授权。[工艺预校核与放行条件](../03_摩擦与残差补偿/方案变更_20261130_工艺域收敛与HOLD补测.md)

数据接口、标定装置与分析可提前准备。正式带载验证以第三阶段完整或限定范围放行为基础，分别检查接触冲击、位置到电流模式切换、电流指令和反馈、开环加载与保持中的估力误差。保留接触后低速、近零速和静止保持测试，以独立测力验证空载基准能否迁移到带载开环模式。等待时间和实际力上限由工艺实测确定。

## 程序入口

| 用途 | Visual Studio 入口 | x64 Release 产物 |
|---|---|---|
| 普通 ADC／Watch | `a0_force_capture`（项目默认） | [ZRForceAcquisition.exe](bin/x64/Release/ZRForceAcquisition.exe)，打开后选 ADC 或 Watch |
| 浅压停轴／MAP-200 | `a0_force_guard` | [ZRForceGuardPilot.exe](bin/x64/Release/a0_force_guard/ZRForceGuardPilot.exe)，直接打开进入浅压首件；MAP-200 由 Codex 按协议启动或在 VS 中配置运行参数 |
| 开环只读旁录 | `a0_open_loop_observer` | [ZRForceOpenLoopObserver.exe](bin/x64/Release/a0_open_loop_observer/ZRForceOpenLoopObserver.exe)，由 Codex 或 VS 按所选旁录模式启动 |
| 保持切换／DAC 档位 | `a0_open_loop_handover` | [ZRForceOpenLoopHandover.exe](bin/x64/Release/a0_open_loop_handover/ZRForceOpenLoopHandover.exe)，直接打开进入保持切换参数页；DAC 档位由 Codex 或 VS 选择对应模式 |

四个主源文件共用 [ZRForceAcquisition.vcxproj](ZRForceAcquisition.vcxproj)，构建时选择一个 `EntryPoint`。保护上界、现场电流及位移限制用当轮确认值。现有维护启动文件随原路径保留。 [参数与模式说明](采集与标定说明.md)

原始文件放在 `data/raw`，参数及运行记录放在 `manifest`，分析输出放在 `results`，模型放在 `models`，离线处理脚本放在 `scripts`。 [分项实验总览](../README.md)
