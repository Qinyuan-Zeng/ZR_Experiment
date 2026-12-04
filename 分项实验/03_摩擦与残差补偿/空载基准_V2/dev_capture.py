"""Single operator entry for V2.0 development acquisition, excluding D2 and E."""
from argparse import ArgumentParser
from collections import Counter
import csv
import ctypes
from datetime import datetime
import json
import msvcrt
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from uuid import uuid4

import numpy as np
import pandas as pd

from dev_plan import (
    ID, SESSIONS, REST_SECONDS, PRE_HOLD_MS, LO, HI, RESERVE, FOLLOW,
    MIN_STOP, RESPONSE, TRANSFER_CAP, MEASURE_CAP, make_plan,
)
from a0_menu import read_card_with_retry
from a0 import LIMITS, digest, fields, locked, read_state, require

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MANIFEST = HERE/"manifest"/ID
EXE = ROOT/"bin/x64/Release/v2_dev_capture/ZRFrictionCurrent.exe"
MENU = ROOT/"bin/x64/Release/v2_dev_menu/ZRFrictionCurrent.exe"
HARDWARE = ROOT/"manifest/formal_a"
RAW_COLUMNS = ["frame","card_tick_raw","encoder_position_raw","current_feedback_raw",
               "planner_position_watch","planner_velocity_watch"]
PROTECTION = dict(lo=LO,hi=HI,reserve=RESERVE,follow=FOLLOW,stop=MIN_STOP,response=RESPONSE,
                  transfer_guard=TRANSFER_CAP,measurement_guard=MEASURE_CAP,pvt_table=1)


def now():
    return datetime.now().astimezone().isoformat()


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save(path, obj):
    with path.open("x",encoding="utf8") as f:
        json.dump(obj,f,ensure_ascii=False,indent=2,allow_nan=False)
        f.write("\n")


def request(trial):
    header = [trial[k] for k in ("id","backend","start","target","speed","acc","hold_ms")]
    lines = [header+[len(trial["knots"])],*trial["knots"]]
    return "\n".join(" ".join(map(str,line)) for line in lines)+"\n"


def preview_native(trial, folder):
    path = folder/"request.txt"
    path.write_text(request(trial),encoding="ascii")
    p = subprocess.run([str(EXE),"--plan",str(path)],capture_output=True,text=True)
    require(p.returncode==0,f"{trial['id']} 点表校验失败 {p.stderr.strip()}")
    actual = dict(line.split("=",1) for line in p.stdout.splitlines())
    require(actual["plan_valid"]==trial["id"],"Native request identity mismatch")
    for i,k in enumerate(trial["knots"]):
        np.testing.assert_allclose([float(v) for v in actual[f"knot_{i}"].split(",")],k)


def protection_clearance(x, y, cap):
    need = RESERVE+FOLLOW+10+cap*RESPONSE+cap**2/(2*MIN_STOP)
    require(min(x,y)-LO>=need and HI-max(x,y)>=need,
            f"转场或测量路径停车余量不足，Z={x:g} pulse，目标={y:g} pulse")


def definition():
    position = ROOT.parent/"01_位置相关空载电流辨识/models/position_B_primary_v1.json"
    alpha = ROOT.parent/"02_等效惯性电流辨识/results/d/Z-DP_20261126-095126_343_29884_summary.json"
    friction = ROOT/"manifest/formal_a/Z-AF-20261126-03/models_frozen.json"
    shared = ROOT.parent/"02_等效惯性电流辨识/include"
    inputs = [Path(__file__),HERE/"dev_plan.py",HERE/"a0_menu.py",HERE/"a0.py",
              HERE/"方案原文.docx",HERE/"manifest/Z-V2-A0-01/protocol.json",
              HERE/"results/Z-V2-A0-01/accepted_trials.csv",position,alpha,friction,
              EXE,EXE.with_name("gts.dll"),MENU,ROOT/"src/v2_dev_capture.cpp",
              ROOT/"src/v2_dev_menu.cpp",ROOT/"src/e_scan.cpp",ROOT/"ZRFrictionCurrent.vcxproj",
              *[ROOT/"scripts"/n for n in ("a_formal.py","b1_run.py","a0_replay.py")],
              *[shared/n for n in ("matched_batch.hpp","matched_motion.hpp","watch_capture.hpp")]]
    return dict(id=ID, role="development_only", protection=PROTECTION, sessions=make_plan(),
                between_blocks_s=REST_SECONDS, setup_hold_ms=PRE_HOLD_MS, watch_us=50, grid_ms=5,
                units=dict(pulse_per_mm=1000,raw_mA=1.2),
                files={p.relative_to(ROOT.parent).as_posix():digest(p) for p in inputs})


def preview(plan):
    with TemporaryDirectory() as temp:
        for rows in plan.values():
            for t in rows:
                protection_clearance(t["start"],t["target"],MEASURE_CAP)
                preview_native(t,Path(temp))
    a = [t for rows in plan.values() for t in rows]
    assert len(a)==len({t["id"] for t in a})==270
    print(f"{ID} 270 条全部通过 native 点表验证，PVT {sum(t['backend']=='PVT' for t in a)} 条。")


def read_card(path):
    proc = subprocess.run([str(EXE),"--state"],capture_output=True)
    path.write_bytes(proc.stdout+proc.stderr)
    require(proc.returncode==0,"Independent card read failed")
    return read_state(path,LIMITS)


def check_watch(folder, trial):
    native = fields(folder/"native.txt")
    for key,value in (("schema","v2_dev_watch_v1"),("slot_id",trial["id"]),
                      ("backend",trial["backend"]),("watch_contiguous","1"),
                      ("motion_complete","1"),("cleanup_ok","1"),("pvt_mode_unrestored","0"),
                      ("GTN_Close.rc","0"),("core_period_ns","50000"),
                      ("start_pulse",str(trial["start"])),("target_pulse",str(trial["target"])),
                      ("hold_ms",str(trial["hold_ms"]))):
        require(native.get(key)==value,f"Native field differs: {key}")
    if trial["backend"]=="PVT":
        for i,k in enumerate(trial["knots"]):
            require(np.allclose([float(v) for v in native[f"knot_{i}"].split(",")],k,
                                rtol=0,atol=1e-8),f"Native PVT knot differs: {i}")
    else:
        require(int(native["approach_target_readback_pulse"])==trial["target"] and
                abs(float(native["approach_speed_readback_pulse_ms"])-trial["speed"])<=.01,
                "TRAP readback mismatch")
    data = pd.read_csv(folder/"watch.csv")
    require(data.columns.to_list()==RAW_COLUMNS and np.isfinite(data.to_numpy(float)).all(),
            "Missing or invalid Watch columns")
    ticks = data.card_tick_raw.to_numpy(dtype=np.int64)
    index = np.arange(len(ticks))
    require(len(ticks)>100 and np.array_equal(data.frame,index)
            and np.array_equal((ticks-ticks[0])%2**32,index),"Watch frame or tick gap")
    batches = pd.read_csv(folder/"watch_batches.csv")
    require(batches.column.to_list()==[1,2,3,4,5] and batches.rc.eq(0).all()
            and batches["count"].eq(len(ticks)).all(),"Watch column lengths differ")
    keys=("setup_hold_begin","setup_hold_end","approach_before","approach_after",
          "approach_settled","hold_begin","hold_end")
    offsets=[(int(native[k+"_tick"])-int(ticks[0]))%2**32 for k in keys]
    pre,preend,when,start,arrive,tail,end = offsets
    require(0<=pre<preend<=when<=start<arrive<=tail<end<len(ticks),"Watch event window missing")
    # The event clock can round a fractional 50 us at each endpoint.
    require(preend-pre>=20*PRE_HOLD_MS-1 and end-tail>=20*trial["hold_ms"]-1,
            "HOLD capture shorter than requested")
    x = data.encoder_position_raw.to_numpy()
    z = data.planner_position_watch.to_numpy()
    baseline=x[pre:preend+1]
    holding=x[tail:end+1]
    grids=np.arange(start,arrive+1,100)
    v=np.diff(x[grids])/5
    require(len(v)>=5,"Motion shorter than five 5 ms samples")
    d=1 if trial["target"]>trial["start"] else -1
    flags=[]
    if np.max(d*v)<.90*trial["speed"]:
        flags.append("measured_peak_below_90_percent")
    if (np.max(np.abs(baseline-trial["start"]))>10 or np.ptp(baseline)>10 or
            np.max(np.abs(holding-trial["target"]))>10 or np.ptp(holding)>10):
        flags.append("holding_position_quality")
    if np.min(x[start:arrive+1])<10000 or np.max(x[start:arrive+1])>22000:
        flags.append("has_samples_outside_position_domain")
    if np.max(np.abs(v))>20:
        flags.append("has_samples_above_nominal_speed_domain")
    if trial["backend"]=="PVT":
        require(abs(z[start]-trial["start"])<=5 and abs(z[arrive]-trial["target"])<=2,
                "PVT Watch endpoints inconsistent with command")
    return dict(frames=len(ticks), event_frames=dict(zip(keys,offsets)),
                measured_peak_mm_s=float(np.max(d*v)), hold_span_pulse=float(np.ptp(holding)),
                pre_hold_span_pulse=float(np.ptp(baseline)), arrival_pulse=float(x[arrive]),
                flags=flags, preceding_transfer_direction=int(native["preceding_transfer_direction"]))


def accepted_ledger(directory, allowed, protocol_sha):
    done={}
    incomplete={}
    for attempt in sorted((directory/"attempts").glob("*")):
        if not (attempt/"verdict.json").is_file():
            continue
        record=load(attempt/"verdict.json")
        key=record["trial_id"]
        require(key in allowed and record["protocol_sha256"]==protocol_sha,"Attempt binding differs")
        if record["accepted"]:
            require(key not in done and all(digest(attempt/n)==h for n,h in record["files"].items()),
                    "Duplicate or changed accepted data")
            done[key]=record
        else:
            incomplete[key]=incomplete.get(key,0)+1
    return done,incomplete


def one_trial(directory, trial, protocol_sha, launch_id, prior, actual_session_id):
    attempt=directory/"attempts"/(datetime.now().strftime("%Y%m%dT%H%M%S")+"-"+uuid4().hex[:10]+"-"+trial["id"])
    attempt.mkdir(parents=True)
    save(attempt/"binding.json",dict(protocol_sha256=protocol_sha,trial=trial,
                                     launch_id=launch_id,actual_session_id=actual_session_id,at=now()))
    readback=lambda name: read_card_with_retry(read_card,attempt/name)
    x=readback("pre.txt")
    protection_clearance(x,trial["start"],TRANSFER_CAP)
    protection_clearance(trial["start"],trial["target"],MEASURE_CAP)
    (attempt/"request.txt").write_text(request(trial),encoding="ascii")
    code=None
    try:
        with (attempt/"console.txt").open("wb") as log:
            code=subprocess.run([str(EXE),"--capture",str(attempt)],input=b"START\n",
                                stdout=log,stderr=subprocess.STDOUT).returncode
    finally:
        save(attempt/"exit.json",dict(returncode=code))
        end_position=readback("post.txt")
    native=fields(attempt/"native.txt") if (attempt/"native.txt").exists() else {}
    if code==1 and native.get("reason")=="operator_stop":
        raise KeyboardInterrupt
    require(code in (0,2),f"设备或运行异常，已停止。日志 {attempt}")
    metrics={}
    problem=None
    try:
        require(code==0,"Native Watch incomplete")
        metrics=check_watch(attempt,trial)
    except (OSError,ValueError,KeyError) as exc:
        problem=str(exc)
    history=dict(direction=None,static_age_s=None,source="unobserved")
    if metrics:
        d=metrics["preceding_transfer_direction"]
        if d:
            history=dict(direction=d,static_age_s=(int(native["approach_before_host_us"])-
                          int(native["transfer_settled_host_us"]))/1e6, source="this_transfer")
        elif prior and abs(prior[0]-x)<=2:
            history=dict(direction=prior[1],static_age_s=(int(native["approach_before_host_us"])-
                          prior[2])/1e6,source="previous_trial_same_launch")
    record=dict(trial_id=trial["id"],group=trial["group"],role=trial["role"],session=trial["session"],
                attempt=attempt.name,protocol_sha256=protocol_sha,accepted=problem is None,
                actual_session_id=actual_session_id,launch_id=launch_id,
                problem=problem,metrics=metrics,history=history,
                files={f.name:digest(f) for f in attempt.iterdir() if f.is_file()})
    save(attempt/"verdict.json",record)
    print(trial["id"],"已采齐" if problem is None else f"待补采 ({problem})",
          *(metrics.get("flags",[])),flush=True)
    next_prior=(end_position,1 if trial["target"]>trial["start"] else -1,
                int(native["approach_settled_host_us"]))
    return record,next_prior


def stopped():
    while msvcrt.kbhit():
        if msvcrt.getwch().lower()=="q":
            raise KeyboardInterrupt


def interblock_rest(directory, launch_id):
    path=directory/"block2_rest.json"
    if path.is_file():
        rec=load(path)
        require(rec["seconds"]>=REST_SECONDS,"Incomplete block rest record")
        return
    print(f"组间静置 {REST_SECONDS} s，按 Q 可退出。",flush=True)
    since=time.monotonic()
    began=now()
    while time.monotonic()-since<REST_SECONDS:
        stopped()
        time.sleep(.25)
    save(path,dict(seconds=time.monotonic()-since,start=began,end=now(),launch_id=launch_id))


def session_csv(directory, rows, done):
    header=("trial_id","group","role","session","attempt","actual_session_id","launch_id","frames","peak_mm_s","hold_span_pulse","flags")
    tmp=directory/"accepted_trials.tmp"
    with tmp.open("w",encoding="utf-8-sig",newline="") as f:
        writer=csv.writer(f)
        writer.writerow(header)
        for t in rows:
            r=done.get(t["id"])
            if r:
                m=r["metrics"]
                writer.writerow([r[k] for k in header[:7]]+[
                    m["frames"],m["measured_peak_mm_s"],m["hold_span_pulse"],"|".join(m["flags"])])
    tmp.replace(directory/"accepted_trials.csv")


def run_session(session, spec):
    rows=spec["sessions"][session]
    MANIFEST.mkdir(parents=True,exist_ok=True)
    with locked(MANIFEST),locked(HARDWARE,"hardware.lock"):
        protocol=MANIFEST/"protocol.json"
        if protocol.exists():
            require(load(protocol)==spec,"冻结协议内容或程序文件已有变更")
        else:
            preview(spec["sessions"])
            save(protocol,spec)
        ph=digest(protocol)
        directory=MANIFEST/session
        directory.mkdir(exist_ok=True)
        done,failures=accepted_ledger(directory,{t["id"] for t in rows},ph)
        session_csv(directory,rows,done)
        if len(done)==len(rows):
            print(f"{session} 已完成 {len(done)}/{len(rows)}，无需重复采集。")
            return
        session_file=directory/"session_binding.json"
        if not session_file.exists():
            uid=f"{session}-"+datetime.now().strftime("%Y%m%dT%H%M%S")+"-"+uuid4().hex[:8]
            save(session_file,dict(actual_session_id=uid,planned_session=session,
                                   protocol_sha256=ph,created_at=now()))
        binding=load(session_file)
        require(binding["protocol_sha256"]==ph and binding["planned_session"]==session,
                "Session binding differs from selected protocol")
        uid=binding["actual_session_id"]
        launch=uuid4().hex
        auth=directory/"launches"
        auth.mkdir(exist_ok=True)
        save(auth/(launch+".json"),dict(protocol_sha256=ph, session=session, at=now(),
                             confirmed_site=True, actual_session_id=uid, independent_device_start="not_verified",
                             new_planned_session=not bool(done)))
        prior=None
        for block in (1,2):
            group=[t for t in rows if t["block"]==block]
            if all(t["id"] in done for t in group):
                continue
            if block==2:
                interblock_rest(directory,launch)
            first,*body,last=group
            for section in ([first],body,[last]):
                for repeat in range(2):
                    for trial in section:
                        stopped()
                        key=trial["id"]
                        if key in done or failures.get(key,0)>=2:
                            continue
                        rec,prior=one_trial(directory,trial,ph,launch,prior,uid)
                        if rec["accepted"]:
                            done[key]=rec
                            session_csv(directory,rows,done)
                        else:
                            failures[key]=failures.get(key,0)+1
                    if all(t["id"] in done for t in section):
                        break
                if any(t["id"] not in done for t in section):
                    missing=[t["id"] for t in section if t["id"] not in done]
                    print(f"{session} 第 {block} 组尚缺：{', '.join(missing)}。已保留证据，暂缓组尾和后续组。")
                    return
        print(f"{session} 数据齐套 {len(done)}/{len(rows)}，未完成槽位 {len(rows)-len(done)}。")


def describe(plan, session=None):
    print(f"第三阶段 V2.0 开发集采集  {ID}")
    print("目的：采集连续空载电流的空间、速度、变速与保持响应，供拟合与独立会话调优。")
    print("运动：Z 轴空载，单速梯形用 TRAP，双速软着陆和连续正弦变速用 PVT。")
    print("设置：位置 10,000～22,000 pulse，测量峰速 2～20 mm/s，转场 2 mm/s。")
    print("保持 1 或 4 s，组间静置 120 s。控制卡 Watch 50 μs，离线网格 5 ms。")
    print("保护：0～37,000 pulse，余量 4,000、跟随误差 500 pulse，转场/测量保护速度 5/25 mm/s。")
    print("停减速度下限 0.99 pulse/ms²，响应 50 ms，PVT 表 1。")
    for key,rows in plan.items():
        print(key,len(rows),"拟合" if key!="S5" else "D1 调优",dict(Counter(t["group"] for t in rows)))
    if session:
        for t in plan[session]:
            tags=[t["backend"],t.get("shape",""),t.get("anchor","")]
            if t.get("shape")=="dual_speed":
                tags.append(f"末速 {t['low_speed']} mm/s，低速平台起点 {t['switch_pulse']:g} pulse")
            print(f"{t['id']} {t['group']} 组{t['block']} {t['start']}→{t['target']} pulse "
                  f"{t['speed']} mm/s {t['acc']} mm/s² HOLD {t['hold_ms']/1000:g}s",
                  " ".join(tag for tag in tags if tag))
    sys.stdout.flush()


def approve(session):
    fresh=not (MANIFEST/session/"launches").exists()
    independence = "首次执行本会话时，请确认已按计划另起一段采集会话。\n" if fresh else ""
    message=(f"确认执行 {ID} 的 {session} 点表与已显示的保护设置？\n\n"
             "Z 停稳且转场有余量，R 固定，路径空载无接触。\n"
             "限位、急停、抱闸及 PVT 表 1 可用，现场有人监护。\n"
             +independence+"选择是开始，选择否退出。")
    return ctypes.windll.user32.MessageBoxW(None,message,"V2.0 开发集实机确认",0x124)==6


def main():
    parser=ArgumentParser()
    parser.add_argument("--preview",action="store_true")
    parser.add_argument("--session",choices=SESSIONS)
    args=parser.parse_args()
    plan=make_plan()
    describe(plan,args.session)
    if args.preview:
        preview(plan)
        return
    selection=args.session or input("选择会话 S1～S5（也可输入 1～5），回车退出：").strip().upper()
    if not selection:
        return
    if selection in "12345" and len(selection)==1:
        selection="S"+selection
    require(selection in SESSIONS,"未知会话")
    if not args.session:
        describe({selection:plan[selection]},selection)
    if approve(selection):
        run_session(selection,definition())
        if args.session is None:
            input("按回车关闭窗口。")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("已按现场停止指令退出。已采数据保留。")
        sys.exit(1)
    except (ValueError,OSError) as error:
        print(error)
        sys.exit(1)

