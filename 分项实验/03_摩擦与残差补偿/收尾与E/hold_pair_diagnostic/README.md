# 16,500 pulse 同位置保持配对诊断

只用于诊断 E 中出现的保持偏差，不进入训练、选型或新的独立验证。冻结的 T1 与 E02 权重、结果和评价保持不变。

## 协议

| 协议 | 状态 | 说明 |
|---|---|---|
| Z-HOLD-PAIR-01 | 未形成验收结论 | 首轮尝试，保留两次尝试的批前后状态、Watch 与转场记录 |
| Z-HOLD-PAIR-02 | 12/12 验收 | 三轮，每轮含正向直接、正向连续、负向直接、负向连续各一条 |

四组共用一次触发的 PVT 后端与 50 µs 同卡 Watch。末腿指令均为 5,000 pulse、12 mm/s、400 mm/s²，终点 16,500 pulse，保持 3 s；连续组首腿 38 mm/s、600 mm/s²，中间无编程停留。分窗 0～0.2、0.2～1、1～2、2～3 s，以同轮同方向的"连续减直接"作配对差。

## 结果

- 连续换向相对直接到位，最终误差差值为正向 +47.9～+62.3 raw、负向 −9.6～−32.6 raw，每窗三对同号
- 真实保持残差依赖此前运动：连续组在两方向的初期残差绝对值都小约 11～12 raw
- 但 T1 对运动历史的响应幅值大于实测，正向连续到位平均误差 0～0.2 s 为 +48.24 raw、2～3 s 仍 +43.48 raw，复现了 E2 正向终端长期低估
- 三对同会话数据可定位该工况，无法分离"此前高速行程、连续换向、末段实际行程差"的贡献

## 入口

[诊断报告](Z-HOLD-PAIR-02/analysis/配对诊断报告.md) · [逐试次分窗](Z-HOLD-PAIR-02/analysis/per_trial_windows.csv) · [各组重复性](Z-HOLD-PAIR-02/analysis/group_repeatability.csv) · [逐对差](Z-HOLD-PAIR-02/analysis/paired_differences.csv) · [配对汇总](Z-HOLD-PAIR-02/analysis/paired_summary.csv) · [运动核对](Z-HOLD-PAIR-02/analysis/motion_match.csv)
