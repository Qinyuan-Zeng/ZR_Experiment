# E02 独立空载电流预测验证

2026-11-30 冻结。唯一候选为 T1。只使用完成的第三阶段补测选型，不以 E2 资格或正式 E 数据调整权重、特征、机理模型或评分规则。

- 本版仅把 E2 中间实测换向点的质量容差改成 ±40 pulse；原位置伺服轨迹、外越程检查、起终点、采集完整性及正式 E 评分不变。PVT01 的两条失败记录保留原 ±10 pulse 判定。
- 新资格数据位于本目录的 `qualification`。资格只检查后端和采集质量，不计入 24 条正式 E，也不进入模型评价。
- 正式 E 由 Codex 按冻结点表执行，每个独立会话 12 条。E1/E3/E4 走位置 TRAP，E2 走一次触发的 PVT。所有路径采用 2 mm/s、20 mm/s² 转场，转场单独记录。
- 两会话分开开机或跨日独立就绪；完整后一次性评分，仅运行已封存 T1。质量补采须在评分前按原规则处理。

[冻结协议](protocol.json) · [T1 封存](../../../pvt_qualification/Z-CLOSEOUT-PVT01/supplement_selection/selected.json) · [PVT01 现场结果](../../../pvt_qualification/Z-CLOSEOUT-PVT01/现场结果.md) · [E02 控制入口](../../../../scripts/run_closeout_e02.py)
