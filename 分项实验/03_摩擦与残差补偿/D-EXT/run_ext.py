"""Narrow-domain D-EXT plan, sealed acquisition, and offline reporting."""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
import random
import subprocess
import sys
from uuid import uuid4

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT/"scripts"))
from a0_replay import digest, require
from a_formal import load, locked, save
from b1_run import fields, read_state
from quality import check_trial

ID = "Z-D-EXT-01"
DIR = HERE/"manifest"/ID
EXE = ROOT/"bin/x64/Release/d_ext/ZRFrictionCurrent.exe"
LIMITS = dict(lo=0, hi=37000, reserve=4000, follow=500, min_stop=.99, response=50)
CAPS = dict(measurement=15, transfer=5)
TZ = timezone(timedelta(hours=8))
EVIDENCE = ("pre.txt","post.txt","request.json","request.txt","exit.json","native.txt")


def plan():
    positions = (12000,16000,20000)
    rows = {1:[], 2:[]}
    for p in positions:
        for s in (5,7.5):
            extra = 1 if (positions.index(p)+(s==7.5))%2==0 else 2
            for n, session in enumerate((1,2,extra),1):
                rows[session].append((p,s,"fit",n))
        for session in rows:
            rows[session].append((p,10,"anchor",session))
    for n, session in enumerate((1,2,1),1):
        rows[session].append((16000,4,"boundary",n))
    ordered=[]
    for session, trials in rows.items():
        random.Random(20261130+session).shuffle(trials)
        for position,speed,role,repeat in trials:
            ordered.append(dict(id=f"S{session}-{position}-V{round(speed*1000)}-R{repeat}",session=session,
                                target=position,start=position-4000,sign=1,speed=speed,role=role,repeat=repeat))
    return ordered


def clearance(left, right, cap):
    margin=min(min(left,right)-LIMITS["lo"],LIMITS["hi"]-max(left,right))
    need=LIMITS["reserve"]+LIMITS["follow"]+10+cap**2/(2*LIMITS["min_stop"])+cap*LIMITS["response"]
    require(margin>=need,"D-EXT parking clearance insufficient")


def files():
    shared=ROOT.parent/"02_等效惯性电流辨识/include"
    inputs=[*HERE.glob("*.py"), HERE/"接触速度预校核.md", EXE, EXE.with_name("gts.dll"),
            ROOT/"src/d_ext.cpp", ROOT/"ZRFrictionCurrent.vcxproj",
            ROOT.parent/"01_位置相关空载电流辨识/models/position_B_primary_v1.json",
            *(ROOT/"scripts"/f"{n}.py" for n in ("a0_replay","a_formal","b1_run")),
            *(shared/n for n in ("matched_batch.hpp","matched_motion.hpp","watch_capture.hpp"))]
    return {p.relative_to(ROOT.parent).as_posix():digest(p) for p in sorted(inputs)}


def freeze():
    rows=plan()
    assert len(rows)==27 and len({r["id"] for r in rows})==27
    assert Counter(r["role"] for r in rows)=={"fit":18,"anchor":6,"boundary":3}
    for session in (1,2):
        previous=None
        for row in (r for r in rows if r["session"]==session):
            if previous is not None:
                clearance(previous,row["start"],CAPS["transfer"])
            clearance(row["start"],row["target"],CAPS["measurement"])
            assert row["speed"]**2/400 < 4
            previous=row["target"]
    if DIR.exists():
        return verify()
    hashes=files()
    DIR.mkdir(parents=True)
    save(DIR/"plan.json",rows)
    path=DIR/"protocol.json"
    save(path,dict(id=ID, limits=LIMITS,caps=CAPS,trials=rows,sha256=hashes,plan_sha256=digest(DIR/"plan.json"),
                   use="unloaded narrow candidate only", setup_hold_ms=1000,hold_ms=6000,watch_us=50,grid_ms=5))
    (DIR/"protocol.sha256").write_text(digest(path)+"\n",encoding="ascii")
    return verify()


def verify():
    p=DIR/"protocol.json"
    require((DIR/"protocol.sha256").read_text().strip()==digest(p),"Protocol checksum differs")
    spec=load(p)
    require(spec["trials"]==plan() and spec["limits"]==LIMITS and spec["caps"]==CAPS and
            spec["sha256"]==files() and spec["plan_sha256"]==digest(DIR/"plan.json"),"Sealed D-EXT inputs changed")
    return spec


def ledger():
    accepted={}
    for result in sorted((DIR/"attempts").glob("*/acceptance.json")):
        record=load(result)
        for path,sha in record["batch"].items():
            require(digest(result.parent/path)==sha,"Batch evidence changed")
        for item in record["accepted"]:
            require(item["id"] not in accepted,"Duplicate accepted slot")
            for path,sha in item["inputs"].items():
                require(digest(ROOT/path)==sha,"Trial evidence changed")
            accepted[item["id"]]=item
    return accepted


def state(path):
    result=subprocess.run([str(EXE),"--state"],capture_output=True,text=True,encoding="ascii",errors="replace")
    path.write_text(result.stdout+result.stderr,encoding="utf-8")
    require(result.returncode==0,f"Independent state check failed: {path}")
    return read_state(path,LIMITS)


def batch(rows, binding, authorization):
    now=datetime.now(TZ)
    attempt=DIR/"attempts"/f"{now:%Y%m%dT%H%M%S}-{uuid4().hex[:12]}"
    attempt.mkdir(parents=True)
    print(attempt.name,[row["id"] for row in rows],flush=True)
    save(attempt/"request.json",dict(trials=rows,session=binding["id"],authorization=authorization,
                                     started_at=now.isoformat(),protocol_sha256=digest(DIR/"protocol.json")))
    with locked(ROOT/"manifest/formal_a","hardware.lock"):
        position=state(attempt/"pre.txt")
        for r in rows:
            clearance(position,r["start"],CAPS["transfer"])
            clearance(r["start"],r["target"],CAPS["measurement"])
            position=r["target"]
        request=" ".join(map(str,LIMITS.values()))+f" {len(rows)}\n"
        request+="".join(f'{r["id"]} {r["target"]} 1 {r["speed"]}\n' for r in rows)
        (attempt/"request.txt").write_text(request,encoding="ascii")
        rc=None
        try:
            with (attempt/"console.txt").open("w",encoding="utf-8") as log:
                rc=subprocess.run([str(EXE),"--run-batch",ID,attempt.name],input="START\n",
                                  text=True,stdout=log,stderr=subprocess.STDOUT).returncode
        finally:
            save(attempt/"exit.json",dict(returncode=rc))
            state(attempt/"post.txt")
    native=fields(attempt/"native.txt")
    require(native.get("core_period_ns")=="50000" and "GTN_Close.rc=0" in
            (attempt/"native.txt").read_text(),"Native clock or cleanup unconfirmed")
    accepted=[]
    rejected={}
    raw=HERE/"data/raw"/ID/attempt.name
    for r in rows:
        try:
            checked=check_trial(raw,r,LIMITS)
        except (ValueError,OSError,KeyError) as error:
            rejected[r["id"]]=str(error)
        else:
            accepted.append(dict(r,**checked,attempt=attempt.name,field_session=binding["id"]))
    artifacts={n:digest(attempt/n) for n in (*EVIDENCE,"console.txt")}
    save(attempt/"acceptance.json",dict(accepted=accepted,rejected=rejected,batch=artifacts))
    print(f"{len(accepted)} passed; {len(rejected)} unaccepted",flush=True)
    if rc:
        # Reissue only if the native code stopped due to a documented acquisition-quality outcome.
        recorded=[fields(f) for f in raw.glob("*.txt")]
        require("reason" not in native and any(f.get("reason") in
                ("D_continuous_hold_not_established","D_Watch_continuity_failed") for f in recorded),
                "Unresolved native or safety fault")
    return accepted,{key: value for key,value in rejected.items() if (raw/(key+".txt")).exists()}


def run(session, authorization, independence):
    require(authorization and authorization.strip(),"D-EXT field authorization missing")
    with locked(DIR):
        verify()
        key=DIR/f"S{session}.json"
        now=datetime.now(TZ)
        if not key.exists():
            if session==2:
                require((DIR/"S1.json").exists() and independence is not None,
                        "S2 requires actual independent readiness evidence")
                first=load(DIR/"S1.json")
                require(independence.strip() and (now.date()>datetime.fromisoformat(first["date"]).date()
                        or independence.startswith("independent_start:")), "S2 evidence must document date or independent startup")
            save(key,dict(id=f"{ID}-S{session}-{now:%Y%m%dT%H%M%S}",date=now.isoformat(),
                          independence=independence or "first session; independence evaluated against S2"))
        binding=load(key)
        failed=Counter()
        while True:
            known=ledger()
            rows=[r for r in plan() if r["session"]==session and r["id"] not in known and failed[r["id"]]<2]
            if not rows:
                return
            # After a first failure, retry that cell alone to preserve later slots.
            scope=rows[:1] if failed[rows[0]["id"]] else rows[:3]
            _, rejected=batch(scope,binding,authorization)
            for r in scope:
                if r["id"] in rejected:
                    failed[r["id"]]+=1


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("freeze","pending","batch","analysis"))
    parser.add_argument("--session",type=int,choices=(1,2))
    parser.add_argument("--authorization")
    parser.add_argument("--independence")
    args=parser.parse_args()
    if args.action=="freeze":
        freeze()
        print("Frozen",ID,len(plan()),flush=True)
    elif args.action=="batch":
        require(args.session is not None,"Choose the authorized session")
        try:
            run(args.session,args.authorization,args.independence)
        finally:
            from analysis_ext import summarize
            summarize(ledger())
    else:
        verify()
        known=ledger()
        if args.action=="pending":
            print(f"{len(known)}/27", [r["id"] for r in plan() if r["id"] not in known])
        else:
            from analysis_ext import summarize
            summarize(known)


if __name__=="__main__":
    main()
