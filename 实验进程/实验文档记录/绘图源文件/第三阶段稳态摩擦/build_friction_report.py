from copy import deepcopy
from pathlib import Path
import csv
import json
import shutil
import sys

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

root = Path.cwd()
report = root / "实验进程/实验文档记录/ZR实验_第一阶段.docx"
backup = report.with_name("ZR实验_第一阶段_第三阶段增补前.docx")
figures = Path(__file__).resolve().parent
experiment = root / "分项实验/03_摩擦与残差补偿"
final = experiment / "results/formal_a/Z-AF-20261126-03"
a0 = experiment / "results/20261126T072144345Z_18692.stage3_A0"

def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))

def milli(value):
    return f"{1.2 * float(value):.2f}"

source = backup if backup.exists() else report
doc = Document(source)
original_body = [node.xml for node in doc._element.body if node.tag != qn("w:sectPr")]
def para(text, style="Normal"):
    return doc.add_paragraph(text, style)

def heading(text):
    p = para(text, "Heading 2")
    p.paragraph_format.page_break_before = True

def equation(parts):
    p = para("")
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    eq = OxmlElement("m:oMath")
    def run(value):
        r = OxmlElement("m:r")
        t = OxmlElement("m:t")
        t.text = value
        r.append(t)
        return r
    for part in parts:
        if isinstance(part, tuple):
            sub = OxmlElement("m:sSub")
            for tag, val in zip(("m:e", "m:sub"), part):
                e = OxmlElement(tag)
                e.append(run(val))
                sub.append(e)
            eq.append(sub)
        else:
            eq.append(run(part))
    p._p.append(eq)

def figure(filename, title, note):
    p = para("")
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.keep_with_next = True
    p.paragraph_format.first_line_indent = Cm(0)
    p.add_run().add_picture(str(figures / (filename + ".png")), width=Cm({"14_spatial_profiles": 13.1, "15_speed_repeats": 11.5}.get(filename, 14.25)))
    p = para(title, "Caption")
    p.paragraph_format.keep_with_next = True
    p = para(note, "Caption")
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT

def table(title, headers, rows, widths):
    p = para(title, "Caption")
    p.paragraph_format.keep_with_next = True
    template = doc.tables[1]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    t = doc.add_table(rows=1+len(rows), cols=len(headers))
    t._tbl.replace(t._tbl.tblPr, deepcopy(template._tbl.tblPr))
    t.autofit = False
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        e = OxmlElement("w:"+edge)
        e.set(qn("w:val"), "single" if edge in ("top","bottom") else "nil")
        e.set(qn("w:sz"), "8")
        borders.append(e)
    old = t._tbl.tblPr.find(qn("w:tblBorders"))
    if old is not None:
        t._tbl.tblPr.remove(old)
    t._tbl.tblPr.append(borders)
    for col, width in zip(t.columns, widths):
        col.width = Cm(width)
    for i, (row, values) in enumerate(zip(t.rows, [headers, *rows])):
        trpr = row._tr.get_or_add_trPr()
        trpr.append(OxmlElement("w:cantSplit"))
        if i == 0:
            trpr.append(OxmlElement("w:tblHeader"))
        for cell, value, width in zip(row.cells, values, widths):
            cell.width = Cm(width)
            p = cell.paragraphs[0]
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            fmt = p.paragraph_format
            fmt.first_line_indent = Cm(0)
            fmt.space_before = Pt(3)
            fmt.space_after = Pt(3)
            fmt.line_spacing = 1
            fmt.keep_with_next = i < len(rows)
            r = p.add_run(str(value))
            r.font.name = "Times New Roman"
            r.font.size = Pt(10.5)
            r.bold = i == 0
            r._r.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), "宋体")
            if i == 0:
                b = OxmlElement("w:tcBorders")
                e = OxmlElement("w:bottom")
                e.set(qn("w:val"),"single")
                e.set(qn("w:sz"),"4")
                b.append(e)
                cell._tc.get_or_add_tcPr().append(b)

p = para("三 稳态摩擦电流辨识与建模", "Heading 1")
p.paragraph_format.page_break_before = True
para("3.1 研究目的与辨识原理", "Heading 2")
para("前两阶段分别用静态双向保持建立位置电流表，并用匹配运动对辨识等效惯性系数。本阶段在 Z 轴位置伺服、R 轴固定、空载无接触条件下，比较扣除上述分项后的正反向电流，检验稳态滑动电流是否具有可重复的速度依赖，并建立可用于空载预测的摩擦项。")
equation([("r","±"),"(x,|v|) = ",("I","fb,±"),"(x,|v|) − ",("I","p"),"(x) − α",("a","±")])
equation([("H","d")," = (",("r","+")," − ",("r","−"),")/2，  ",("H","s")," = (",("r","+")," + ",("r","−"),")/2"])
para("式中 x 为反馈位置，|v| 为速度幅值，a 为带符号的实测加速度。正反向在相同位置、相近速度幅值处配对。半差是两分支间距的一半，表征随方向反转的分量。半和是两分支的中心，可能同时包含方向幅值不对称、位置基准偏差及会话变化。只有两向残差等幅反号时，半差才等于任一方向的摩擦幅值。")
para("3.2 稳态摩擦预实验", "Heading 2")
para("A0 实机预筛在 5,000、10,000、20,000 脉冲/s 各完成一个双向往返。六趟的有效恒速段均覆盖 3,500～22,000 脉冲，每 250 脉冲取一点，共 75 个配对位置。A0 仅扣除位置项，惯性项只用于敏感度估算，窗内最大估算影响小于 0.12 mA。正式 A 则在逐样本处理中同时扣除位置和惯性项。")
rows = [(f"{int(r['speed_pulse_s']):,}", *[milli(r[k]) for k in ("positive_raw_mean","negative_raw_mean","half_diff_raw_mean","half_sum_raw_mean")]) for r in read_csv(a0 / "summary.csv")]
table("表 3  A0 稳态摩擦预筛的双向电流统计",
      ["速度幅值\n(脉冲/s)","正向残差\n(mA)","反向残差\n(mA)","半差\n(mA)","半和\n(mA)"], rows, [3.25,2.7,2.7,2.7,2.7])
para("三个速度下，正向残差在所有评价位置均为正，反向均为负。10,000 至 20,000 脉冲/s 的半差增加 2.34 mA，5,000 至 10,000 脉冲/s 只增加 0.54 mA。三档半和均为负，说明分支中心相对位置基准存在偏移。每档只有一个往返，因此正式实验采用密集速度网格并独立重复，分别检验速度效应和会话复现性。")

heading("3.3 正式恒速摩擦实验")
para("最终协议 Z-AF-20261126-03 设置 2,000、3,000、4,000、5,000、6,000、8,000、10,000、12,000、14,000、16,000、18,000、20,000、24,000、28,000、32,000、36,000、40,000 脉冲/s 共 17 档。每轮各档一个往返，交错速度次序和首发方向。五轮共验收 85 个完整往返、170 趟运动。")
para("沿用实际时间戳，以采样点前后各约 50 ms 的位置变化重建速度和加速度。结合速度容差、加速度、采样间隙及运动状态筛选最长的连续单调匀速段。两向均需覆盖 10,000～22,000 脉冲的共同网格，间隔 250 脉冲，每个往返保留 49 个配对位置。图 13 给出 20,000 脉冲/s 的代表性波形。")
figure("13_waveforms","图 13  代表性双向扫描的重建速度与反馈电流",
       "第一轮 20,000 脉冲/s。按每趟扫描起点对齐时间，速度采用前后各约 50 ms 的编码器割线估计，粗线标出共同评价区间。")
para("前四轮来自现场会话 Z-AF-20261126-S01。整档留出 4,000、14,000、32,000 脉冲/s，共 12 个往返，其余 14 档的 56 个往返用于拟合。冻结两种候选参数后，在另一现场会话 Z-AF-20261126-S02 完成第五轮 17 个往返。整档留出检验未见速度的插值能力，第五轮检验冻结模型在独立现场会话的复现性。")

heading("3.4 空间分布与速度增量")
para("图 14 比较低、中、高三档的方向残差。相同速度下仍可见局部空间起伏，方向分支中心也会随位置变化。半差可减弱共有分量的影响，半和则反映两分支中心的变化。本节用速度和方向描述稳态摩擦的主趋势，独立验证保留逐位置起伏造成的误差。")
figure("14_spatial_profiles","图 14  同速配对后的正反向残差位置曲线",
       "每档 5 个往返。线为逐位置均值，浅色范围为该位置 5 次测量的最小值至最大值。")
figure("15_speed_repeats","图 15  五轮重复的双向摩擦半差随速度变化",
       "每个标记为一个完整往返在 49 个共同位置上的均值。连线用于观察已测档位间的趋势。")
deltas = [float(r["delta_raw"]) for r in read_csv(final / "middle_speed_by_round.csv")]
para("图 15 显示，20,000 脉冲/s 档的半差在五轮均高于 10,000 档。按轮计算的增量依次为 " + "、".join(map(milli,deltas)) + " mA，均值 4.19 mA，轮间样本标准差 0.78 mA。每轮两档在同一现场会话完成，五个完整往返对照支持中速区存在可重复的速度效应。该结果为加入黏性项提供依据，摩擦模型的形式仍需由留出预测检验。")

heading("3.5 双分支摩擦电流模型")
para("以每个开发往返的各方向平均残差和实测速度幅值作为辨识数据。F0 的两支分别取均值，相当于正向、反向各采用一个库仑常值。F1 在每个方向用最小二乘估计截距与速度斜率。表 4 中 u = |v|/(1,000 脉冲/s)，以无量纲的千脉冲每秒速度刻度代入，模型输出为带符号电流。")
equation([("I","f,0"),"(v) = ",("C","d"),"，   ",("I","f,1"),"(v) = ",("C","d")," + ",("K","d"),"u"])
para("其中 d 由实测滑动方向确定。表中 raw 系数为冻结文件的记录，mA 系数为同一系数乘 1.2 后的表达。按实测正反分支分别估计截距和斜率，可以保留表 3 及图 14 中观察到的非零分支中心。截距是滑动域内直线的参数，零速处的静态摩擦需另行辨识。")
models = json.loads((experiment / "manifest/formal_a/Z-AF-20261126-03/models_frozen.json").read_text(encoding="utf-8"))["models"]
rows = [(m, {"1":"正向","-1":"反向"}[d], f"{c:.5f}", f"{k:.5f}", f"{1.2*c:.5f} {1.2*k:+.5f}u") for m, branches in models.items() for d,(c,k) in branches.items()]
table("表 4  F0 与 F1 的冻结参数及模型表达式",
      ["模型","方向","截距\n(raw)","斜率\n[raw/(千脉冲/s)]","输出 (mA)"], rows,[1.45,1.65,2.55,3.75,4.85])
figure("16_development_fit","图 16  开发速度档实测结果与冻结模型",
       "各档 4 个开发往返。实测范围为同档所有配对位置的最小值至最大值。横坐标为各方向实测速度幅值的档内均值。")
para("在已测速度域内，F1 用每个方向一个斜率描述摩擦随速度增长的主趋势。A0 的低速差值和正式 A 的局部起伏尚不足以辨识近零速摩擦弱化或增加非线性参数。两种候选的比较沿用同一训练划分和验证窗口。")

heading("3.6 整档留出与独立现场会话验证")
para("表 5 中误差定义为实测残差减预测值。评价在每个配对位置使用该方向的实测速度逐点预测，按候选、方向和数据组统计。整档留出每个方向为 12 × 49 点，独立会话为 17 × 49 点。P95 取绝对误差的第 95 百分位，平均偏差保留符号。")
rows = [({"speed_validation":"整档留出","independent_session":"独立会话"}[r["split"]],r["model"],{"1":"正向","-1":"反向"}[r["direction"]], *[milli(r[k]) for k in ("rmse_raw","p95_absolute_raw","bias_raw")]) for r in read_csv(final / "model_metrics.csv")]
table("表 5  冻结模型的整档留出及独立现场会话误差",
      ["数据组","模型","方向","RMSE\n(mA)","绝对误差 P95\n(mA)","平均偏差\n(mA)"], rows,[2.9,1.5,1.6,2.2,3.1,2.95])
para("整档留出中，F1 的正、反向 RMSE 分别较 F0 降低 13.9% 和 5.8%。第五轮的降幅分别为 22.5% 和 11.4%，绝对误差 P95 也在两个方向下降。独立会话中，F1 的正向平均偏差为 −2.48 mA，表明其平均高估正向残差，选择模型时同时保留这一有符号偏差。")
para("").paragraph_format.page_break_before = True
figure("17_independent_validation","图 17  第五轮独立会话的方向电流预测与误差",
       "上排为每档 49 个位置的实测均值及最小至最大范围，下排为逐档平均误差。表 5 采用全部逐点误差。")

para("3.7 阶段结论与联合机理模型", "Heading 2")
para("整档留出和第五轮独立现场会话的结果均支持在双向库仑基线中保留速度项，最终确定 F1 为稳态滑动摩擦电流模型。独立会话的 F1 正向和反向 RMSE 分别为 7.34 和 9.90 mA，绝对误差 P95 分别为 14.20 和 18.08 mA。局部位置起伏和会话偏差仍保留在模型残差中。")
equation([("I","空载"),"(x,v,a) = ",("I","p"),"(x) + αa + ",("I","f,1"),"(v)"])
para("三项统一以 mA 表示。位置项采用第一阶段冻结的 301 点分段线性表，插值域为 1,000～31,000 脉冲。惯性项采用第二阶段冻结系数 α = 3.637 × 10⁻⁵ mA/(脉冲/s²)，其独立验证来自规定位置和速度的匹配运动对。F1 的实测验证覆盖 10,000～22,000 脉冲、2,000～40,000 脉冲/s 的双向稳态滑动。联合表达式汇总了三项辨识结果，各分项的实验证据仍按各自工况界定。")
para("近零速、起停转换及静止保持中的电流还受运动历史和停稳过程影响。后续可在同一机理电流基线上分段检查残差随运动状态及到位历史的变化，进一步界定动态补偿所需的适用范围。")
para("数据与图源  A0 为 Z-A0F-01 实机记录及对应回放。正式 A 为 Z-AF-20261126-03 的原始扫描、pairs.csv、profiles.csv、middle_speed_by_round.csv、model_metrics.csv 与 models_frozen.json。绘图入口为 plot_friction_report.m。", "Caption")
assert [node.xml for node in list(doc._element.body)[:len(original_body)]] == original_body
output = Path(sys.argv[1])
# Preserve the original package parts and extend its image relationships.
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED
from lxml import etree
buffer = BytesIO()
doc.save(buffer)
rels = "word/_rels/document.xml.rels"
content = "[Content_Types].xml"
with ZipFile(source) as before, ZipFile(buffer) as assembled, ZipFile(output, "w", ZIP_DEFLATED) as result:
    original_rels = etree.fromstring(before.read(rels))
    identifiers = {node.get("Id") for node in original_rels}
    for node in etree.fromstring(assembled.read(rels)):
        if node.get("Id") not in identifiers:
            original_rels.append(node)
    original_content = etree.fromstring(before.read(content))
    extensions = {node.get("Extension") for node in original_content}
    if "png" not in extensions:
        png = next(node for node in etree.fromstring(assembled.read(content)) if node.get("Extension") == "png")
        original_content.append(png)
    replaces = {
        "word/document.xml": assembled.read("word/document.xml"),
        rels: etree.tostring(original_rels),
        content: before.read(content) if "png" in extensions else etree.tostring(original_content),
    }
    for name in before.namelist():
        result.writestr(name, replaces.get(name, before.read(name)))
    for name in set(assembled.namelist()) - set(before.namelist()):
        if name.startswith("word/media/"):
            result.writestr(name, assembled.read(name))
if not backup.exists():
    shutil.copy2(report, backup)
