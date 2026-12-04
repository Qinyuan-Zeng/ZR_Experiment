"""Update only the five unsealed navigation Markdown files named in the closeout plan."""
import codecs
import os
from pathlib import Path

from backup_blind import SPEC
from prepare_blind import ROOT, RAW_AUDIT, OUT, INTERNAL_REPORT, V2, d

WORKSPACE = ROOT.parent
STAGE = V2.parent
REPORT = OUT / INTERNAL_REPORT
SUMMARY = ("B1/B2 盲测 90/90 条完成。冻结模型 Z-V2-MODEL-01 的口径 A 中，"
           "D2 达到目标值，E 总体加载和到位达标，核心 Hold RMSE 14.41 raw 超出 12 raw 极值门槛。"
           "两会话独立上电未核实。")


def link(path, doc, label):
    return f"[{label}]({Path(os.path.relpath(path, doc.parent)).as_posix().replace(' ', '%20')})"


def source_text(doc):
    data = doc.read_bytes()
    return data.decode("utf-8-sig").replace("\r\n","\n"), data.startswith(codecs.BOM_UTF8), b"\r\n" in data


def only(text, old, new):
    assert text.count(old)==1, old
    return text.replace(old,new)


def sync():
    assert REPORT.is_file() and SPEC.is_file()
    protected = {ROOT / p for p in d.load(RAW_AUDIT)["protected_and_source_sha256"]}
    changes = {}
    paths = [WORKSPACE/"README.md", ROOT/"README.md", STAGE/"README.md", V2/"README.md", STAGE/"方案/README.md"]
    for doc in paths:
        assert doc not in protected and doc.suffix == ".md"
        text,bom,crlf = source_text(doc)
        links = f"{link(REPORT,doc,'B1/B2 正式评价')} · {link(SPEC,doc,'第四阶段交接规格书')}。"
        if doc == WORKSPACE/"README.md":
            text = only(text,"## 当前研究路线（2026-12-02，V2.0）","## 当前研究路线（2026-12-03，V2.0）")
            text = only(text,"V2.0 方案及 A0 程序","V2.0 方案、采集记录与评价")
            text = only(text,"推进，360 条正式试次，A0 单列。","推进，计划 360 条正式试次，A0 单列。\n\n"+SUMMARY+links)
        elif doc == ROOT/"README.md":
            old = next(row for row in text.splitlines() if row.startswith("- [03_摩擦与残差补偿]"))
            text = only(text,old,"- [03_摩擦与残差补偿](03_摩擦与残差补偿/README.md) 已完成 V2.0 B1/B2 独立盲测。"+SUMMARY.replace("B1/B2 盲测 90/90 条完成。","")+links)
        elif doc == STAGE/"README.md":
            old = next(row for row in text.splitlines() if row.startswith("当前采用 [空载基准 V2.0"))
            text = only(text,old,"当前采用 [空载基准 V2.0](空载基准_V2/README.md)。V1.1 的 530 条为历史规划。V2.0 正式矩阵 360 条，A0 预检单列。\n\n"+SUMMARY+links)
        elif doc == V2/"README.md":
            text = only(text,"当前交付为 A0 采集与回放程序，协议候选 Z-V2-A0-01。","首个交付为 A0 采集与回放程序，协议 Z-V2-A0-01。")
            text = only(text,"Z-V2-BLIND-01 待封存，未上机。",f"Z-V2-BLIND-01 已完成采集与一次性解封。\n\n{SUMMARY}{links}")
        else:
            text = only(text,"2026-12-02 用户指定以 Word 原稿重新开展第三阶段，当前进入 [V2.0 A0 预检代码及参数](../空载基准_V2/README.md)。以下关于待接入的描述为此前目录核对记录。",
                        "2026-12-02 用户指定以 Word 原稿重新开展第三阶段。现已完成 [V2.0 B1/B2 盲测](../空载基准_V2/README.md)。\n\n"+SUMMARY+links+"\n\n以下关于待接入的描述为 2026-12-02 的历史目录核对记录。")
            text = only(text,"已按用户提供的 Word 版本接入；A0 代码准备，正式采集待预检","已按用户提供的 Word 版本接入，A0 预检完成")
            text = only(text,"Z-V2-BLIND-01 待封存，未上机。","Z-V2-BLIND-01 已封存并完成 90 条实采和解封评价。"+links)
        assert "14.41 raw" in text
        changes[doc] = text.replace("\n","\r\n" if crlf else "\n").encode("utf-8-sig" if bom else "utf-8")
    for doc,new in changes.items():
        doc.write_bytes(new)
        print(doc.relative_to(WORKSPACE))


if __name__ == "__main__":
    sync()

