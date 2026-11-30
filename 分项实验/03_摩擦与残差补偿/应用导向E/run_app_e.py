"""Independent application E acquisition and one-shot T1 evaluation."""
import argparse
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "收尾与E"))
from controller import identifier, locked, number, state, write_new
from frozen_replay import HASHES, c, sha, weight
from replay import capture, require
from app_score import score, HOLD

ID = "Z-E-APP-01"
EXE = ROOT / "bin/x64/Release/app_e_scan/ZRFrictionCurrent.exe"
MANIFEST = HERE / "manifest" / ID
OLD = ROOT / "收尾与E/E/manifest/Z-CLOSEOUT-E02/protocol.json"
DESIGN = HERE / "设计封条.sha256"
TABLE = HERE / "点表.json"
SPEC = HERE / "新版E实验方案.md"
KEYS = ("lo", "hi", "reserve", "follow", "stop", "response")
DEFAULTS = dict(zip(KEYS, (0, 37000, 4000, 500, .99, 50)))
SITE_TZ = timezone(timedelta(hours=8))


def site_now():
    return datetime.now(SITE_TZ)


def plan():
    sealed = {line.split(maxsplit=1)[1]: line.split()[0].lower()
              for line in DESIGN.read_text(encoding="utf-8-sig").splitlines() if line.strip()}
    require(all(sealed[p.name] == sha(p) for p in (SPEC, TABLE)), "设计封条校验失败")
    table = json.loads(TABLE.read_text(encoding="utf-8-sig"))
    require(table["protocol"] == ID and set(table["conditions"]) == {f"P{i}" for i in range(1, 9)},
            "点表不匹配")
    slots = []
    for block, (session, repeat) in zip(table["rounds"], (("S1", 1), ("S1", 2), ("S2", 1), ("S2", 2)), strict=True):
        require(block["session"] == session and block["round"] == repeat
                and sorted(block["order"]) == sorted(table["conditions"]), "轮序不完整")
        for index, condition in enumerate(block["order"]):
            start, target, speed, acc, hold = table["conditions"][condition]
            require(10000 <= start < target <= 22000 and target - start > speed * speed / acc,
                    "点表无正向匀速区")
            slots.append(dict(id=f"{session}-R{repeat}-{condition}", session=session, condition=condition,
                              round=repeat, batch=index // 3 + 1, family="APP", positions=[start, target],
                              speed=[speed / 1000], acc=[acc / 1000], dec=[acc / 1000], hold_ms=[hold * 1000]))
    require(len(slots) == 32, "点表规模错误")
    return slots


def seal_files():
    old = c.read(OLD)
    require(old["candidate"] == "T1" and old["candidate_sha256"] == HASHES["T1"].lower()
            and sha(weight("T1")) == old["candidate_sha256"], "原 E 的 T1 封条不符")
    # Validate only the historical prediction/capture dependencies that this entry reuses.
    names = {"frozen_replay.py", "replay.py", "prepare_joint.py", "train_joint.py", "compare.py",
             "state.py", "common.py", "diagnostics.py", "closeout_capture.cpp", "matched_batch.hpp",
             "matched_motion.hpp", "watch_capture.hpp"}
    old_files = {}
    for saved, digest in old["protected"].items():
        path = Path(saved)
        if path.name not in names:
            continue
        local = ROOT.parent.parent.joinpath(*path.parts[path.parts.index("分项实验"):])
        require(sha(local) == digest, f"历史依赖校验失败: {local}")
        old_files[local.name] = local
    require(names == set(old_files), "历史依赖清单不完整")
    paths = [*old_files.values(), OLD, DESIGN, TABLE, SPEC, Path(__file__), HERE / "app_score.py",
             ROOT / "src/app_e_scan.cpp", ROOT / "ZRFrictionCurrent.vcxproj", EXE, EXE.with_name("gts.dll"),
             weight("T1"), c.prep.POSITION, c.prep.ALPHA, c.prep.FRICTION,
             ROOT / "B0/audit_provenance.json", ROOT / "收尾与E/controller.py",
             ROOT / "scripts/a_formal.py", ROOT / "scripts/b1_run.py"]
    return {str(p): sha(p) for p in paths}


def check_route(slots, limits, start=None):
    for slot in slots:
        first, target = slot["positions"]
        for left, right, cap in ((start, first, 5), (first, target, 50)):
            if left is None:
                continue
            margin = min(min(left, right) - limits["lo"], limits["hi"] - max(left, right))
            budget = limits["reserve"] + limits["follow"] + 10 + cap**2 / (2 * limits["stop"]) + cap * limits["response"]
            require(margin >= budget, f"{slot['id']} 停车余量不足")
        start = target


def validate_limits(limits):
    require(all(math.isfinite(x) for x in limits.values()), "保护参数必须有限")
    lo, hi, reserve, follow, stop, response = (limits[key] for key in KEYS)
    require(0 <= lo < 8000 and 24000 < hi <= 37000 and reserve >= 1 and 1 <= follow <= 500
            and stop > 0 and 0 <= response <= 1000, "保护参数超出已验证入口范围")


def freeze(authorization=None, limits=None):
    slots = plan()
    protected = seal_files()
    if authorization is None:
        print("请按本轮现场确认值输入。回车采用屏幕候选值。")
        limits = {key: number(key, value) for key, value in DEFAULTS.items()}
        require(input(f"确认现场条件、保护参数与授权范围并输入 {ID}: ").strip() == ID, "未完成冻结确认")
        authorization = "现场控制台确认"
    validate_limits(limits)
    check_route(slots, limits)
    MANIFEST.mkdir(parents=True, exist_ok=False)
    protocol = MANIFEST / "protocol.json"
    write_new(protocol, dict(id=ID, candidate="T1", protected=protected, trials=slots, limits=limits, authorization=authorization, frozen_at=site_now().isoformat()))
    (MANIFEST / "protocol.sha256").write_text(sha(protocol) + "\n", encoding="ascii")


def verify():
    path = MANIFEST / "protocol.json"
    require(sha(path) == (MANIFEST / "protocol.sha256").read_text().strip(), "协议哈希不匹配")
    p = c.read(path)
    require(p["id"] == ID and p["candidate"] == "T1" and p["trials"] == plan()
            and p["protected"] == seal_files(), "冻结协议依赖变更")
    return p


def bindings():
    entries = {s: c.read(MANIFEST / f"{s}.json") for s in ("S1", "S2") if (MANIFEST / f"{s}.json").exists()}
    require(len({v["session"] for v in entries.values()}) == len(entries), "会话编号重复")
    return entries


def accepted(p, sessions):
    known = {}
    by_id = {slot["id"]: slot for slot in p["trials"]}
    for path in sorted((MANIFEST / "attempts").glob("*/*.accepted.json")):
        ev = c.read(path)
        slot = by_id[ev["id"]]
        require(ev["id"] not in known and ev["session"] == sessions[slot["session"]]["session"], "试次重复或会话错误")
        for file, digest in ev["inputs"].items():
            require(sha(file) == digest, f"验收文件已变化: {file}")
        known[ev["id"]] = ev
    return known


def quality(prefix, slot):
    w, legs = capture(prefix, slot)
    leg = legs[0]
    position = w.encoder_position_raw.iloc[leg["start"]:leg["settled"] + 1]
    require(position.diff(400).dropna().ge(-10).all(), "Watch 显示非预期反向位移")
    # Exact half-open HOLD grids must already be scoreable before sealing the trial.
    for lo, hi in HOLD.values():
        if hi <= slot["hold_ms"][0] * 20:
            first_grid = ((leg["settled"] + lo + 99) // 100) * 100
            require(leg["hold_end"] >= first_grid + hi - lo - 100,
                    "HOLD 缺少完整评分窗口")
    return w, legs


def batch(p, pending, sessions, authorization=None):
    require(not (MANIFEST / "score_started.json").exists(), "已进入正式评分")
    if not pending:
        print("32 条已验收")
        return
    first = pending[0]
    key = ("session", "round", "batch")
    scope = [s for s in pending if all(s[k] == first[k] for k in key)]
    for s in scope:
        print(s["id"], s["positions"], s["speed"][0] * 1000, "pulse/s",
              s["acc"][0] * 1000, "pulse/s²", s["hold_ms"][0], "ms")
    print("保护 lo/hi/reserve/follow/stop/response =", [p["limits"][k] for k in KEYS])
    planned = first["session"]
    bound = sessions.get(planned)
    automatic = authorization is not None
    if not automatic:
        authorization = input(f"确认 {ID} 本批范围、设备就绪、无接触和保护参数，输入 READY: ").strip()
        require(authorization == "READY", "现场未确认")
    stamp = site_now()
    session = bound["session"] if bound else f"{ID}-{planned}-{stamp:%Y%m%dT%H%M%S}-{uuid4().hex[:8]}"
    with locked(ROOT / "manifest/formal_a", "hardware.lock"):
        attempt = MANIFEST / "attempts" / f"{stamp:%Y%m%dT%H%M%S}-{uuid4().hex}"
        attempt.mkdir(parents=True)
        digest = sha(MANIFEST / "protocol.json")
        write_new(attempt / "request.json", dict(slots=scope, session=session, protocol_sha256=digest,
                                                 requested_at=stamp.isoformat(), authorization=authorization))
        try:
            position = state(EXE, attempt / "pre.txt", p["limits"])
            observed = site_now()
            check_route(scope, p["limits"], position)
        except (ValueError, OSError, KeyError) as exc:
            raise ValueError(f"批前检查未通过，停止发令: {attempt}: {exc}") from exc
        if not bound:
            earlier = sessions.get("S1") if planned == "S2" else None
            previous_posts = []
            if earlier:
                for proof in (MANIFEST / "attempts").glob("*/post_check.json"):
                    entry = c.read(proof)
                    if entry["session"] == earlier["session"]:
                        require(sha(proof.with_name("post.txt")) == entry["state_sha256"], "前会话批后记录已变化")
                        previous_posts.append(datetime.fromisoformat(entry["observed_at"]))
            cross_day = bool(previous_posts and observed.date() > max(previous_posts).date())
            write_new(MANIFEST / f"{planned}.json",
                      dict(session=session, observed_at=observed.isoformat(),
                           first_precheck=str(attempt / "pre.txt"),
                           state_sha256=sha(attempt / "pre.txt"),
                           independence="verified_cross_day" if cross_day else "unverified",
                           preceding_session_end=max(previous_posts).isoformat() if previous_posts else None))
        lines = [" ".join(map(str, [*(p["limits"][k] for k in KEYS), len(scope)]))]
        for s in scope:
            lines.append(" ".join(map(str, [s["id"], s["positions"][0], 1, s["positions"][1],
                                           s["speed"][0], s["acc"][0], s["dec"][0], s["hold_ms"][0]])))
        (attempt / "request.txt").write_text("\n".join(lines) + "\n", encoding="ascii")
        (attempt / "release.receipt").write_text(digest + "\n", encoding="ascii")
        rc = None
        try:
            cmd = [str(EXE), "--run-batch", ID, attempt.name]
            if automatic:
                with (attempt / "console.txt").open("w", encoding="utf-8") as log:
                    rc = subprocess.run(cmd, input="START\n", text=True, stdout=log,
                                        stderr=subprocess.STDOUT).returncode
            else:
                rc = subprocess.call(cmd)
        finally:
            write_new(attempt / "exit.json", dict(returncode=rc))
            state(EXE, attempt / "post.txt", p["limits"])
            write_new(attempt / "post_check.json",
                      dict(session=session, observed_at=site_now().isoformat(),
                           state_sha256=sha(attempt / "post.txt")))
        require(rc == 0, "采集未完成，原始记录保留，停止本批")
    raw = HERE / "data/raw" / ID / attempt.name
    failures = []
    for s in scope:
        prefix = raw / s["id"]
        try:
            quality(prefix, s)
            inputs = [prefix.with_suffix(ext) for ext in (".csv", ".txt", ".sdk.csv", ".batches.csv")]
            inputs.extend(attempt / name for name in ("native.txt", "request.json", "request.txt", "exit.json",
                                                       "pre.txt", "post.txt", "post_check.json", "release.receipt"))
            inputs.append(raw / "guard.csv")
            write_new(attempt / f"{s['id']}.accepted.json",
                      dict(id=s["id"], session=session, prefix=str(prefix), inputs={str(f): sha(f) for f in inputs}))
            print(s["id"], "合格")
        except (ValueError, OSError, KeyError) as exc:
            write_new(attempt / f"{s['id']}.rejected.json", dict(id=s["id"], reason=str(exc)))
            failures.append(s["id"])
    return failures


def score_session(p, known, planned):
    slots = [s for s in p["trials"] if s["session"] == planned]
    require(all(s["id"] in known for s in slots), "本会话质量验收尚未完成")
    output = HERE / "results" / ID / f"{planned}-session"
    output.mkdir(parents=True, exist_ok=True)
    if (output / "grade.json").exists():
        return
    records = []
    for slot in slots:
        ev = known[slot["id"]]
        records.append((slot, ev["session"], *quality(Path(ev["prefix"]), slot)))
    result = score(records, output)
    write_new(output / "grade.json", dict(result, formal_two_session_grade=False, planned_session=planned,
                                          independence=bindings()[planned]["independence"]))


def authorized_session(planned, authorization, limits):
    require(authorization.strip(), "须记录已获授权的来源")
    validate_limits(limits)
    if not MANIFEST.is_dir():
        require(planned == "S1", "先完成 S1")
        freeze(authorization, limits)
    with locked(MANIFEST):
        p = verify()
        require(p["limits"] == limits, "本轮保护参数与冻结值不一致")
        retries = {}
        while True:
            sessions = bindings()
            known = accepted(p, sessions)
            pending = [s for s in p["trials"] if s["id"] not in known and s["session"] == planned]
            if not pending:
                score_session(p, known, planned)
                return
            if planned == "S2":
                require(all(s["id"] in known for s in p["trials"] if s["session"] == "S1"), "S1 尚未完成")
            for name in batch(p, pending, sessions, authorization):
                retries[name] = retries.get(name, 0) + 1
                require(retries[name] <= 1, f"{name} 同一槽位再次未通过数据质量检查")


def formal_score(p, known):
    require(len(known) == len(p["trials"]), "须先验收全部 32 条")
    require(bindings()["S2"]["independence"] == "verified_cross_day", "两会话独立就绪证据尚未核实")
    output = HERE / "results" / ID
    require(not (output / "grade.json").exists(), "正式评分已完成")
    records = []
    for slot in p["trials"]:
        ev = known[slot["id"]]
        watch, legs = quality(Path(ev["prefix"]), slot)
        records.append((slot, ev["session"], watch, legs))
    marker = MANIFEST / "score_started.json"
    inputs = {key: ev["inputs"] for key, ev in known.items()}
    if marker.exists():
        require(c.read(marker)["accepted"] == inputs, "评分恢复的输入与原封条不符")
    else:
        require(input(f"确认 32 条质量封存并输入 {ID}: ").strip() == ID, "未确认评分")
        write_new(marker, dict(candidate="T1", at_utc=datetime.now(timezone.utc).isoformat(), accepted=inputs))
    output.mkdir(parents=True, exist_ok=True)
    write_new(output / "grade.json", score(records, output))


def dispatch(action):
    if action == "preview":
        for s in plan():
            print(s["id"], s["positions"], s["speed"][0] * 1000, s["acc"][0] * 1000, s["hold_ms"][0])
        return
    if action == "freeze":
        freeze()
        return
    require(MANIFEST.is_dir(), "请先冻结现场协议")
    with locked(MANIFEST):
        p = verify()
        sessions = bindings()
        known = accepted(p, sessions)
        pending = [slot for slot in p["trials"] if slot["id"] not in known]
        if action == "pending":
            print(f"{len(known)}/32 已验收", " ".join(s["id"] for s in pending))
        elif action == "batch":
            failures = batch(p, pending, sessions)
            require(not failures, f"质量未通过，原槽位待补采: {failures}")
        else:
            formal_score(p, known)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = ("preview", "freeze", "pending", "batch", "score")
    parser.add_argument("action", choices=(*options, "menu", "authorized"))
    parser.add_argument("--session", choices=("S1", "S2"))
    parser.add_argument("--authorization")
    parser.add_argument("--limits", nargs=6, type=float)
    args = parser.parse_args()
    action = args.action
    try:
        if action == "menu":
            print("Z-E-APP-01 | 1 预览 | 2 冻结 | 3 进度 | 4 采集下一批 | 5 正式评分")
            index = input("操作编号（回车退出）: ").strip()
            if not index:
                return
            require(index in "12345" and len(index) == 1, "操作无效")
            action = options[int(index) - 1]
        if action == "authorized":
            require(args.session and args.authorization and args.limits, "须给出授权会话、来源和已确认保护值")
            authorized_session(args.session, args.authorization, dict(zip(KEYS, args.limits)))
        else:
            dispatch(action)
    except (OSError, ValueError, AssertionError, KeyError, EOFError, KeyboardInterrupt) as exc:
        parser.exit(1, f"应用导向 E: {exc or '已取消'}\n")


if __name__ == "__main__":
    main()

