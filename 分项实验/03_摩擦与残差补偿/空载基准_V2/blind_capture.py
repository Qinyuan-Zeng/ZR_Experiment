"""D2/E blind acquisition. Model payloads are only checked by SHA-256."""
from argparse import ArgumentParser
from collections import Counter
import ctypes
import hashlib
import json
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

import dev_capture as d
from a0 import digest, require
from blind_plan import ID, SESSIONS, make_blind_plan

HERE = Path(__file__).resolve().parent
SEAL_ROOT = HERE.parents[1]
MANIFEST = HERE / "manifest" / ID
SEAL = HERE / "freeze" / "freeze_seal.json"
MENU = d.ROOT / "bin/x64/Release/v2_blind_menu/ZRFrictionCurrent.exe"
REQUIRED = {p.relative_to(SEAL_ROOT).as_posix() for p in
            (HERE / "blind_capture.py", HERE / "blind_plan.py")}


def plan_digest(plan):
    return hashlib.sha256(json.dumps(plan, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def sealed_input(name):
    path = PurePosixPath(name)
    require(name and not path.is_absolute() and "\\" not in name and ":" not in name
            and ".." not in path.parts and path.as_posix() == name,
            f"封条文件路径无效：{name}")
    source = (SEAL_ROOT / path).resolve()
    require(source.is_relative_to(SEAL_ROOT) and not source.is_relative_to(MANIFEST.resolve())
            and source != SEAL, f"封条仅允许分项实验内的非盲测数据文件：{name}")
    require(source.is_file(), f"封条引用文件缺失：{name}")
    return source


def verify_seal(path=SEAL):
    require(path.is_file(), "模型尚未冻结封存，盲测采集不可开始")
    try:
        raw = path.read_bytes()
        record = json.loads(raw)
    except (OSError, UnicodeError, ValueError) as error:
        raise ValueError("封条无法读取或 JSON 格式无效") from error
    require(isinstance(record, dict) and record.get("status") == "frozen",
            "封条状态无效，盲测采集不可开始")
    protected = record.get("files")
    require(isinstance(protected, dict) and len(protected) >= 6 and REQUIRED <= protected.keys(),
            "封条文件清单不完整，须绑定采集脚本、点表及四项冻结文件")
    for name, expected in protected.items():
        source = sealed_input(name)
        try:
            actual = digest(source)
        except OSError as error:
            raise ValueError(f"封条引用文件无法读取：{name}") from error
        require(isinstance(expected, str) and actual == expected, f"封条文件哈希不符：{name}")
    require(record.get("blind_plan_sha256") == plan_digest(make_blind_plan()),
            "封条与盲测点表哈希不符")
    return hashlib.sha256(raw).hexdigest()


def definition(plan=None):
    base = d.definition()
    files = dict(base["files"])
    for file in (Path(__file__), HERE / "blind_plan.py", MENU, d.ROOT / "src/v2_blind_menu.cpp"):
        files[file.relative_to(SEAL_ROOT).as_posix()] = digest(file)
    spec = dict(base, id=ID, role="blind_sealed_D2_E",
                sessions=make_blind_plan() if plan is None else plan,
                seal_sha256=digest(SEAL), files=files)
    return json.loads(json.dumps(spec, ensure_ascii=False))


def blind_preview(plan):
    rows = [trial for session in plan.values() for trial in session]
    assert len(rows) == len({t["id"] for t in rows}) == 90
    with TemporaryDirectory() as temp:
        for trial in rows:
            d.protection_clearance(trial["start"], trial["target"], d.MEASURE_CAP)
            d.preview_native(trial, Path(temp))
    print(f"90 条全部通过 native 点表验证，PVT {sum(t['backend'] == 'PVT' for t in rows)} 条")


def describe(plan, session=None):
    print(f"第三阶段 V2.0 D2/E 盲测采集  {ID}")
    print("目的：D2 跨会话盲测，E 未见工况盲测。采集阶段仅核对数据完整性。")
    print("运动：Z 轴空载，单速 TRAP，双速 PVT。")
    print("运动范围 10,000～22,000 pulse，速度 2～20 mm/s，HOLD 4 s，组间静置 120 s。")
    print("自动转场 2 mm/s、20 mm/s²，Watch 50 μs，PVT 表 1。")
    p = d.PROTECTION
    print(f"保护范围 {p['lo']:,}～{p['hi']:,} pulse，附加余量 {p['reserve']:,} pulse，"
          f"跟随误差 {p['follow']} pulse。")
    print(f"转场/测量速度保护 {p['transfer_guard']}/{p['measurement_guard']} mm/s，"
          f"平滑停减速度下限 {p['stop']} pulse/ms²，响应 {p['response']} ms。")
    for key, rows in plan.items():
        counts = Counter(t["group"] for t in rows)
        print(key, len(rows), "条", dict(counts))
    if session:
        for t in plan[session]:
            soft = f" 末速 {t['low_speed']} mm/s" if "low_speed" in t else ""
            print(f"{t['id']} 第 {t['block']} 组 {t['group']} {t['backend']} "
                  f"{t['start']}→{t['target']} pulse {t['speed']} mm/s{soft} "
                  f"{t['acc']} mm/s² HOLD {t['hold_ms']/1000:g} s {t.get('anchor', '')}")


def approve(session):
    message = (f"确认执行 {ID} 的 {session} 冻结点表与显示的保护设置？\n\n"
               "Z 已停稳且转场有余量，R 固定，全路径空载无接触。\n"
               "限位、急停、抱闸及 PVT 表 1 可用，现场有人监护。\n")
    if session == "B2":
        message += "B2 须为独立开机会话，开机证据以设备读卡记录为准，此处确认不作为开机证据。\n"
    message += "\n选“是”开始，选“否”退出。"
    return ctypes.windll.user32.MessageBoxW(None, message, "V2.0 盲测实机确认", 0x124) == 6


def main():
    parser = ArgumentParser()
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--session", choices=SESSIONS)
    args = parser.parse_args()
    plan = make_blind_plan()
    describe(plan, args.session)
    if args.preview:
        blind_preview(plan)
        return
    verify_seal()
    selection = args.session or input("选择会话 B1 或 B2（也可输入 1、2），回车退出：").strip().upper()
    if not selection:
        return
    if selection in ("1", "2"):
        selection = "B" + selection
    require(selection in SESSIONS, "未知盲测会话")
    if args.session is None:
        describe({selection: plan[selection]}, selection)
    if approve(selection):
        verified = verify_seal()
        spec = definition(plan)
        require(spec["seal_sha256"] == verified, "封条在运行确认期间发生变化")
        d.MANIFEST, d.ID = MANIFEST, ID
        d.definition = lambda: spec
        d.preview = blind_preview
        d.run_session(selection, spec)
        if args.session is None:
            input("按回车关闭窗口。")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("已按现场停止指令退出。已采数据保留。")
        raise SystemExit(1)
    except (ValueError, OSError) as error:
        print(error)
        raise SystemExit(1)
