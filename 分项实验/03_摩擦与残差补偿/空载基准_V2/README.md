# 第三阶段空载基准 V2.0（收尾定型总览）

更新日期：2026-12-03。按用户指定的 [V2.0 方案原稿](方案原文.docx)（SHA-256 `7A7425F25F768322D75D757BCA47A7C382CB237E69E75279E30409CD353FF842`）完成从 `A0` 预检、开发集采集建模、封存前定型到 `B1/B2` 独立盲测解封的全链路闭环，正式收尾第三阶段并向第四阶段交接冻结模型 `Z-V2-MODEL-01`（`C0_base_clamped`）。

## 1. 核心结论与第四阶段交接

- **模型封存与单次盲测：** 正式封条 [freeze_seal.json](freeze/freeze_seal.json)（SHA-256 `0b222aabb847e384e6cb6eb0253cda73889dce1b1e12ec553c3185b6998c8587`）在盲测开采前锁定模型、推理、评分与点表。`Z-V2-BLIND-01` 完成 `B1`（45/46）、`B2`（45/45）共 **90/90** 条验收并单次解封评分；口径 A 正式窗口 5 ms 格点覆盖率均为 **100%**（零 `NaN`），跨到位相邻 5 ms 预测步差中位数 **0.45 raw**。PCIe 控制卡随主板常电运行，两会话独立上电证据按实记为 `not_verified`。
- **正式盲测成绩（口径 A，1 raw = 1.2 mA，初标约 0.5956 gf/raw）：**
  - **D2（40 条）：** Loading `10.79 / 19.54 / +1.07 raw`，Arrival `5.77 / 11.81 / -0.14 raw`，核心 Hold `7.66 / 14.61 / -0.44 raw`（等效 `4.56 gf`），**三个正式窗口全部达到目标值**。
  - **E 总体（50 条）：** Loading `11.57 / 21.31 / -1.23 raw`、Arrival `6.24 / 12.65 / +0.28 raw` **均达到目标值**；核心 Hold RMSE 为 **14.41 raw**，超出 12 raw 极值门槛。
  - **方向拆解与物理根因：** 第四阶段实际使用的**正向压缩方向（`E +1`，37 条）** Loading / Arrival / 核心 Hold RMSE 分别为 **11.28 / 5.75 / 8.02 raw**（核心 Hold 等效约 **4.78 gf**；其中 `E 单速 +1` 27 条为 `7.65 raw`、`E 双速 +1` 10 条为 `8.96 raw`）。超限集中于负向退回（`E -1`，13 条，核心 Hold `24.80 raw`），源于负向到位 2～19 脉冲微下冲诱发位置伺服积分器向上（`+1`）回调、使保持段静摩擦支路翻转（`B2-026` 与 `B2-040` 占 E Hold 均方误差的 69.1%）。
- **收尾与交接入口：** 第三阶段不再补采或重调 V2.1，按全程位置伺服正向（`+1`）工作域与四项必选工程护栏交接第四阶段。[B1/B2 正式评价](results/Z-V2-BLIND-01/Z-V2-BLIND-01_B1-B2_独立盲测评价报告_20261203.md) · [第四阶段交接规格书](第四阶段交接规格书_Z-V2-MODEL-01_20261203.md)。

## 2. V2.0 数据集、模型与阶段报告总表

V2.0 全线共验收 **430 条**新平台 50 μs 原生 Watch 试次（A0 预检 12 条 + 正式矩阵 360 条 + DEV-02 开放核验 58 条），全部完成 F 盘 Google Drive 镜像写入与 SHA-256 逐文件回读校验：

| 阶段 / 协议 ID | 会话与验收规模 | 数据角色与边界 | 本地原始 / 产物路径 | 报告与核验入口 |
|---|---|---|---|---|
| `Z-V2-A0-01` | 12/12 条（2/10/20 mm/s，4/8 mm） | 链路、极性与达速预检（单列） | `data/raw/Z-V2-A0-01/` · `manifest/Z-V2-A0-01/` | [A0 结果报告](results/Z-V2-A0-01/A0_results.md) · [有效试次](results/Z-V2-A0-01/accepted_trials.csv) · [云端回读](results/Z-V2-A0-01/cloud_verification.json) |
| `Z-V2-DEV-01`（S1～S4） | `S1` 58、`S2` 58、`S3` 57、`S4` 57，共 **230/230** 条 | A/B/C1/C2 正式拟合训练集（唯一参与权重拟合的数据） | `manifest/Z-V2-DEV-01/S1..S4/` · `开发集建模_S1_S4/results/` | [开发集采集说明](开发集采集说明.md) · [试训 S1-S2](试训_S1_S2/试训报告.md) · [改进对照 S1-S3](改进对照_S1_S3/改进实验报告.md) · [S1-S4 开发训练报告](开发集建模_S1_S4/开发训练报告.md) |
| `Z-V2-DEV-01`（S5 / D1） | `S5` **40/40** 条 | D1 封存前验证与锚定门控调优集（不参与拟合） | `manifest/Z-V2-DEV-01/S5/` · `S5_D1评价/results/` | [S5/D1 评价报告](S5_D1评价/S5评价报告.md) |
| `Z-V2-DEV-02`（S1） | 第二轮 `S1` **58/58** 条 | 跨日开放复核集（核验锚定参数，不参与拟合） | `manifest/Z-V2-DEV-02/S1/` · `冻结前定型_Z-V2-DEV/results/` | [V2 冻结前定型报告](冻结前定型_Z-V2-DEV/Z-V2-DEV_S1-S5与DEV02S1_冻结前定型报告_20261203.md) |
| `Z-V2-MODEL-01` | 冻结主模型 `C0_base_clamped` | 机理骨架 R0 + 18 特征因果残差岭回归 + 巡航锚定 | `冻结前定型_Z-V2-DEV/release/` · `freeze/freeze_seal.json` | [模型 JSON](冻结前定型_Z-V2-DEV/release/Z-V2-MODEL-01_frozen_model.json) · [因果推理实现](冻结前定型_Z-V2-DEV/release/v2_frozen_inference.py) · [冻结评分标准](冻结前定型_Z-V2-DEV/release/Z-V2-BLIND-01_冻结评分标准_20261203.json) |
| `Z-V2-BLIND-01`（B1 / B2） | `B1` 45/46、`B2` 45/45，共 **90/90** 条（D2 40 + E 50） | 封存后采集、单次解封独立盲测集 | `manifest/Z-V2-BLIND-01/` · `results/Z-V2-BLIND-01/` · `data/figures/Z-V2-BLIND-01/` | [盲测采集说明](盲测采集说明.md) · [B1/B2 独立盲测评价报告](results/Z-V2-BLIND-01/Z-V2-BLIND-01_B1-B2_独立盲测评价报告_20261203.md) · [云端回读](results/Z-V2-BLIND-01/cloud_verification.json) |

## 3. 目录结构与复核脚本

- `freeze/`：盲测前正式封条 `freeze_seal.json`。
- `冻结前定型_Z-V2-DEV/`：封存候选定型分析及 `release/` 冻结发布包（模型 JSON、实时因果推理类 `ZRA_BaseModel_V2`、单次盲测评分器与冻结评分标准）。
- `盲测解封与收尾_Z-V2-BLIND-01/`：B1/B2 原始完整性审计、单次解封入口、扩展消融诊断、图表重绘、云端回读备份与闭环自检脚本（`verify_closeout.py`）。
- `results/Z-V2-BLIND-01/` 与 `data/figures/Z-V2-BLIND-01/`：单次盲测核心输出、双单位对照表、会话/方向拆解表、锚定事件表及三组 SVG/300 dpi PNG 图表。
- `试训_S1_S2/`、`改进对照_S1_S3/`、`开发集建模_S1_S4/`、`S5_D1评价/`：开发集分阶段建模与消融记录。
- `archive/`：`Z-V2-A0-01` 早期诊断记录与 [过程任务单归档](archive/codex_task_specs/README.md)。

## 4. 现场采集入口与安全保护说明（留档备查）

- **可执行入口：** A0 预检 `../bin/x64/Release/v2_a0_menu/ZRFrictionCurrent.exe`；开发集 `../bin/x64/Release/v2_dev_menu/ZRFrictionCurrent.exe`（第二轮 `v2_dev_repeat`）；盲测集 `../bin/x64/Release/v2_blind_menu/ZRFrictionCurrent.exe`。
- **测量与保护边界：** `core 2 / axis 1`，位置伺服空载，工作域 `10,000～22,000 pulse`、速度 `2～20 mm/s`；自动转场 `2 mm/s`、`20 mm/s²`（若轴处于 `0 pulse`，须由现场先移至安全起点如 `5,500 pulse` 停稳后再启动）；软件保护边界 `0～37,000 pulse`、附加余量 `4,000 pulse`、跟随误差上限 `500 pulse`、平滑停减速度下限 `0.99 pulse/ms²`。
- **历史边界：** 旧 `A/B1/C/D`、`D-EXT`、`T1`、`E02`、`APP-01/02` 与 `Z-HOLD-PAIR-02` 保持各自冻结协议身份留档，不混入 V2.0 训练或盲测统计。
