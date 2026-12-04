# 临时文件与本地依赖导航

核对日期为 2026-12-02。tmp 同时包含报告生成脚本、图表预览和本地 Python 依赖。

| 内容 | 用途与整理条件 |
|---|---|
| zr3_python | 当前 13,804 个文件、1,259,581,588 字节。V3 的 run.ps1 通过相对路径使用此依赖；迁移时先改并验证入口 |
| build_position_report.py、finalize_position_docs.py、update_position_figures.py | 第一阶段报告生成与图表维护脚本，按实际文档复现需求保留 |
| figure_notes、network_doc、software_install | 报告或说明材料的编辑脚本、图片及预览，清理前查具体来源与最终交付 |
| position_report_qa、position_final_qa、预览 PNG | 排版检查与预览产物，可在确认源文件和最终报告后按批次清理 |
| loop_tuning | 保留的调试资料，需按具体用途核查 |

本次未迁移本地依赖。维护入口为 [V3 回放 run.ps1](../分项实验/03_摩擦与残差补偿/联合建模_v3_状态与时序/run.ps1)，原说明见 [V3 README](../分项实验/03_摩擦与残差补偿/联合建模_v3_状态与时序/README.md)。

日常源码搜索可将 tmp/zr3_python 排除出搜索路径。新的依赖缓存优先使用工作区外目录，现有依赖待入口验证后再迁移。Git 的忽略规则不改变 Google Drive 同步范围。
