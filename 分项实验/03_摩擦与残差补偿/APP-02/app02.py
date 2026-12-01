"""Freeze and run only the reviewed S1 sequence; seal blind evidence before scoring."""
from argparse import ArgumentParser
from datetime import datetime, timedelta, timezone
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
for q in ("scripts","收尾与E","HOLD显式建模","HOLD显式建模/T3收尾离线","HOLD显式建模/D-EXT最终辨识"):
    sys.path.insert(0,str(ROOT/q))
from a_formal import locked,save,load
from b1_run import fields,read_state
from frozen_replay import check_inputs,sha,weight,HASHES,c,V3
from replay import require
from quality_app02 import check_trial

ID="Z-APP-02"
DIR=HERE/"manifest"/ID
EXE=ROOT/"bin/x64/Release/app02/ZRFrictionCurrent.exe"
DRAFT=ROOT/"HOLD显式建模/T3收尾离线/APP-02草案准备"
TRACK=ROOT/"HOLD显式建模/T3收尾离线/results/T3-1参数和划分.json"
LIMITS=dict(lo=0,hi=37000,reserve=4000,follow=500,min_stop=.99,response=50)
AUTH="现场操作者已确认 Z-APP-02 S1 14条、空载位置伺服且与弹簧隔离、R固定、急停限位抱闸可用、停车余量和人员就绪；沿用确认的D-EXT保护"
S1=("S1-R1-W1","S1-R1-V4","S1-R1-V6","S1-R1-V1","S1-R1-V3","S1-R1-V5","S1-R1-V2",
    "S1-R2-V3","S1-R2-V4","S1-R2-V1","S1-R2-V6","S1-R2-W2","S1-R2-V2","S1-R2-V5")
TZ=timezone(timedelta(hours=8))
GATES=dict(motion_rmse=15,motion_p95=30,hold_rmse=12,hold_p95=25,
           hold_windows_s=[[.2,1],[1,2],[.2,2]], grid_ms=5, watch_us=50,
           pre_hold_ms=1000, position_tolerance_pulse=10, hold_span_pulse=10,
           simple_stop_gap_ms=50, no_output_in_denominator=True, no_output_not_zero=True)
BATCH_FILES=("pre.txt","post.txt","native.txt","request.txt","request.json","exit.json","console.txt")


def inputs():
    files=[*HERE.glob("*.py"),EXE,EXE.with_name("gts.dll"),ROOT/"src/app02_capture.cpp",
           ROOT/"src/e_scan.cpp", ROOT/"ZRFrictionCurrent.vcxproj", TRACK,
           *DRAFT.glob("APP-02_*草案.*"),weight("T1"),c.prep.POSITION,c.prep.ALPHA,c.prep.FRICTION,
           V3/"protocol.json",V3/"state.py",V3/"common.py",c.V1/"prepare_joint.py",c.V2/"compare.py",
           c.V1/"train_joint.py",
           ROOT/"HOLD显式建模/D-EXT最终辨识/models.py",
           ROOT/"HOLD显式建模/T3收尾离线/coverage.py", ROOT/"HOLD显式建模/identify.py",
           *(ROOT/"收尾与E"/n for n in ("replay.py","frozen_replay.py","plan.py")),
           *(ROOT/"scripts"/n for n in ("a_formal.py","b1_run.py","a0_replay.py")),
           *(ROOT.parent/"02_等效惯性电流辨识/include"/n for n in ("matched_motion.hpp","matched_batch.hpp","watch_capture.hpp"))]
    return {str(p.resolve()):sha(p) for p in sorted(set(files))}


def slots(plan):
    q=sorted((s for s in plan["slots"] if s["session"]=="S1"),key=lambda s:s["order_in_session"])
    require(tuple(r["slot_id"] for r in q)==S1 and len(plan["slots"])==28,"Reviewed S1 order differs")
    return [dict(s,id=s["slot_id"],start=s["start_pulse"],target=s["target_pulse"],
                 speed=s["speed_pulse_s"]/1000,sign=1) for s in q]


def clearance(p,q,cap):
    need=LIMITS["reserve"]+LIMITS["follow"]+10+cap**2/(2*LIMITS["min_stop"])+cap*LIMITS["response"]
    require(min(p,q)-LIMITS["lo"]>=need and LIMITS["hi"]-max(p,q)>=need,"Insufficient stopping allowance")


def state(path):
    proc=subprocess.run([str(EXE),"--state"],capture_output=True,text=True,encoding="ascii",errors="replace")
    path.write_text(proc.stdout+proc.stderr,encoding="utf-8")
    require(proc.returncode==0,f"Independent read-only state failed: {path}")
    return read_state(path,LIMITS)


def freeze():
    check_inputs()
    require(sha(weight("T1"))==HASHES["T1"].lower(),"T1 weight changed")
    chosen=load(TRACK)
    require(chosen["selected"]=="SPL","Unexpected selected HOLD model")
    plan=load(DRAFT/"APP-02_28条点表_草案.json")
    slot=slots(plan)
    for s in slot:
        clearance(s["start"],s["target"],15)
    if DIR.exists():
        verify()
        return
    DIR.mkdir(parents=True)
    plan["status"]="frozen_for_S1"
    plan["protocol_id"]=ID
    plan.pop("protocol_id_candidate",None)
    save(DIR/"point_table.json",plan)
    text=(DRAFT/"APP-02_试验协议_草案.md").read_text(encoding="utf-8-sig")
    text=text.replace("（草案）","（S1 冻结版）",1).replace("**未签署草案**","**frozen_for_S1**",1)
    text=text.replace("候选协议 ID","协议 ID",1).replace(" [28 条点表草案]"," [28 条点表]")
    text=text.replace("APP-02_28条点表_草案.json","point_table.json").replace("../T3-1_T3-2_离线选型与覆盖诊断报告.md","../../../HOLD显式建模/T3收尾离线/T3-1_T3-2_离线选型与覆盖诊断报告.md")
    text=text.split("本页与 JSON 只供评审。")[0]+"仅释放 S1 的 14 条。S2 仍需独立就绪与本轮之外的授权。\n"
    (DIR/"正式协议.md").write_text(text,encoding="utf-8")
    spec=dict(id=ID,status="frozen_for_S1",timestamp=datetime.now(TZ).isoformat(),authorization=AUTH,
              limits=LIMITS,measurement_mm_s=15,transfer_mm_s=5,quality_and_gates=GATES,blend_ms=100,
              point_sha256=sha(DIR/"point_table.json"),document_sha256=sha(DIR/"正式协议.md"),
              inputs=inputs(),hold_model_loc="T3-1参数和划分.json#full.SPL")
    save(DIR/"protocol.json",spec)
    (DIR/"protocol.sha256").write_text(sha(DIR/"protocol.json")+"\n",encoding="ascii")
    verify()


def verify():
    p=DIR/"protocol.json"
    spec=load(p)
    require(sha(p)==(DIR/"protocol.sha256").read_text().strip() and spec["inputs"]==inputs()
            and spec["point_sha256"]==sha(DIR/"point_table.json")
            and spec["document_sha256"]==sha(DIR/"正式协议.md")
            and spec["status"]=="frozen_for_S1","Protocol changed")
    return slots(load(DIR/"point_table.json"))


def one(trial, binding):
    stamp=datetime.now(TZ)
    attempt=DIR/"attempts"/f"{stamp:%Y%m%dT%H%M%S}-{uuid4().hex[:12]}"
    attempt.mkdir(parents=True)
    save(attempt/"request.json",dict(trial=trial,session=binding["session"],authorization=AUTH,
                                     started_at=stamp.isoformat(),protocol_sha256=sha(DIR/"protocol.json")))
    with locked(ROOT/"manifest/formal_a","hardware.lock"):
        x=state(attempt/"pre.txt")
        clearance(x,trial["start"],5)
        clearance(trial["start"],trial["target"],15)
        line=" ".join(map(str,LIMITS.values()))+f' 1\n{trial["id"]} {trial["target"]} 1 {trial["speed"]} {trial["hold_ms"]}\n'
        (attempt/"request.txt").write_text(line,encoding="ascii")
        result=None
        try:
            with (attempt/"console.txt").open("w",encoding="utf-8") as output:
                result=subprocess.run([str(EXE),"--run-batch",ID,attempt.name],input="START\n",
                                      text=True,stdout=output,stderr=subprocess.STDOUT).returncode
        finally:
            save(attempt/"exit.json",dict(returncode=result))
            state(attempt/"post.txt")
    native=attempt/"native.txt"
    require(fields(native).get("core_period_ns")=="50000" and "GTN_Close.rc=0" in native.read_text(),"Native clock or cleanup unconfirmed")
    raw=HERE/"data/raw"/ID/attempt.name
    meta=fields(raw/(trial["id"]+".txt"))
    if result:
        require("reason" not in fields(native) and meta.get("reason") in
                ("D_continuous_hold_not_established","D_Watch_continuity_failed"),"Native motion or safety interruption")
    record=dict(trial=trial,attempt=attempt.name,batch={n:sha(attempt/n) for n in BATCH_FILES})
    try:
        data=check_trial(raw,trial,LIMITS)
        require(result==0,"Incomplete native acquisition")
        from analysis_app02 import replay_grid
        grid=replay_grid(trial,raw,binding["session"],inference=False)
        require(grid.phase.eq("hold").any() and grid.hold_zero.any()
                and grid.phase.eq("hold").sum()>=trial["hold_ms"]//5,"Missing motion-to-HOLD masks or coverage")
        require((grid.frame.diff().dropna()==100).all(),"Blind grid clock seal failed")
    except (OSError,KeyError,ValueError) as exc:
        record.update(accepted=False,reason=str(exc))
    else:
        record.update(accepted=True,quality=data)
    save(attempt/"blind.json",record)
    print(trial["id"],"accepted" if record["accepted"] else record["reason"],flush=True)
    return record


def ledger():
    done={}
    failures={}
    for f in sorted((DIR/"attempts").glob("*/blind.json")):
        r=load(f)
        for n,h in r["batch"].items():
            require(sha(f.parent/n)==h,"Blind batch changed")
        key=r["trial"]["id"]
        if r["accepted"]:
            require(key not in done,"Duplicate slot")
            for n,h in r["quality"]["inputs"].items():
                require(sha(ROOT/n)==h,"Accepted Watch evidence changed")
            done[key]=r
        else:
            failures[key]=failures.get(key,0)+1
    return done,failures


def run():
    with locked(DIR):
        plan=verify()
        done,failures=ledger()
        require(not (DIR/"score_started.json").exists(),"S1 is already sealed for evaluation")
        first=datetime.now(TZ)
        binding_path=DIR/"S1.json"
        if not binding_path.exists():
            with locked(ROOT/"manifest/formal_a","hardware.lock"):
                pos=state(DIR/"S1-上机前独立读卡.txt")
                clearance(pos,plan[0]["start"],5)
            binding=dict(session=f"{ID}-S1-{first:%Y%m%dT%H%M%S}",at=first.isoformat(),authorization=AUTH,
                         first_readback_sha256=sha(DIR/"S1-上机前独立读卡.txt"),
                         limits=LIMITS,quality=GATES,field_position_pulse=pos,
                         independence="S1 first ready session; no dual-session conclusion")
            save(binding_path,binding)
        binding=load(binding_path)
        for s in plan:
            while s["id"] not in done:
                require(failures.get(s["id"],0)<2,f"Repeated blind failure at {s['id']}; order preserved")
                r=one(s,binding)
                if r["accepted"]:
                    done[s["id"]]=r
                else:
                    failures[s["id"]]=failures.get(s["id"],0)+1
        require(tuple(done)==S1,"Accepted order differs")
        sealed=DIR/"S1-blind-seal.json"
        save(sealed,dict(order=list(S1),accepted={k:v["attempt"] for k,v in done.items()},
                         files={str(f.relative_to(DIR)):sha(f) for f in (DIR/"attempts").glob("*/blind.json")},
                         at=datetime.now(TZ).isoformat(), failures=failures))
        print("Quality blind gate complete: 14/14",flush=True)


def main():
    p=ArgumentParser()
    p.add_argument("action",choices=["freeze","capture","score"])
    action=p.parse_args().action
    if action=="freeze":
        freeze()
        print("Protocol sealed",sha(DIR/"protocol.json"))
    elif action=="capture":
        run()
    else:
        from analysis_app02 import score
        score()


if __name__=="__main__":
    main()

