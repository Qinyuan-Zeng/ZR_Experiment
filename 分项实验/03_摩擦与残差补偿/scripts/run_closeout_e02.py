"""Prospective E2 quality revision and acquisition of the sealed T1 E set."""
import argparse
from datetime import datetime, timezone
from pathlib import Path
import subprocess
from unittest.mock import patch
from uuid import uuid4

import run_closeout_pvt as q
from closeout_pvt_e_revision import capture_pvt
from plan import plan, preview

c=q.c
ID="Z-CLOSEOUT-E02"
ROOT=c.HERE/"E/manifest"/ID
QUAL="Z-E2Q-20261130-02"
SELECT=q.ROOT/"supplement_selection/selected.json"
REPORT=SELECT.with_name("selection.json")


def frozen():
    sel=c.c.read(SELECT)
    parent=q.ROOT/"protocol.json"
    p=q.specification()
    c.require(c.sha(parent)==parent.with_suffix(".sha256").read_text().strip() and c.c.read(parent)==p,"PVT parent changed")
    c.require(sel["candidate"]=="T1" and sel["candidate_sha256"]==c.sha(c.weight("T1")) and
              sel["report_sha256"]==c.sha(REPORT) and c.c.read(REPORT)["passes"],"Candidate seal invalid")
    slots=plan("E")
    c.require(len(slots)==24 and all(r["geometry_ok"] for r in preview("E",p["limits"],16500)),
              "E point table or clearance failed")
    def prior(root,key):
        return c.c.read(root/"protocol.json")[key]
    a=c.c.read(c.ROOT/"manifest/formal_a/Z-AF-20261126-03/protocol.json")["params"]
    b=prior(c.ROOT/"B1/manifest/Z-B1-20261127-02","slots")
    d=prior(c.ROOT/"D/manifest/Z-D-HOLD-01","trials")
    h=prior(c.ROOT/"C/manifest/Z-C-HISTORY-01","trials")
    history={(a["lo"],a["hi"]),(a["hi"],a["lo"])}
    history|={(t["lo"],t["hi"]) for t in b}|{(t["hi"],t["lo"]) for t in b}
    history|={(t["start"],16000,t["end"]) for t in h}|{(t["start"],t["target"]) for t in d}
    history|={tuple(t["positions"]) for t in plan("supplement")}
    c.require(not any(tuple(t["positions"]) in history for t in slots),"E conflicts with historic endpoints")
    files=(Path(__file__),Path(__file__).with_name("closeout_pvt_e_revision.py"),
           *map(Path,c.protected()),*map(Path,p["protected"]),SELECT,REPORT,parent)
    return dict(id=ID,kind="E",candidate="T1",limits=p["limits"],table=p["table"],trials=slots,
                turn_tolerance_pulse=40,e2={k:v for k,v in p["routes"].items() if k.startswith("E2")},
                selection_sha256=c.sha(SELECT),candidate_sha256=c.sha(c.weight("T1")),
                protected={str(f):c.sha(f) for f in files})


def matches(folder, spec, name):
    w,legs=capture_pvt(folder,spec["slot"],name,spec["knots"])
    return float(w.encoder_position_raw.iloc[legs[0]["settled"]]),len(w)


def pvt(path,proto,slot,session,qualification):
    name="E2-mirror" if slot["mirror"] else "E2-original"
    spec=proto["e2"][name]
    c.require(slot["positions"]==spec["slot"]["positions"],"E2 geometry mismatch")
    a=path/"attempts"/uuid4().hex
    a.mkdir(parents=True)
    c.write_new(a/"request.json",dict(slot=slot,session=session,name=name,qualification=qualification,
                 protocol_sha256=c.sha(ROOT/"protocol.json")))
    o=proto["limits"]
    (a/"limits.txt").write_text(" ".join(map(str,[*(o[k] for k in ("lo","hi","reserve","follow","stop","response")),proto["table"]]))+"\n",encoding="ascii")
    target=slot["positions"][0]
    x,expected=q.snapshot(a,"before_transfer",o)
    if abs(x-target)>2 or abs(expected-target)>1:
        code=None
        try:
            code=subprocess.call([str(q.EXE),"--transfer",name,str(a)])
        finally:
            c.write_new(a/"transfer_exit.json",dict(returncode=code))
            q.snapshot(a,"after_transfer",o)
        c.require(code==0,"PVT transfer failed")
    x,expected=q.snapshot(a,"pre",o)
    c.require(abs(x-target)<=2 and abs(expected-target)<=1,"PVT initial stop tolerance exceeded")
    code=None
    try:
        code=subprocess.call([str(q.EXE),"--capture",name,str(a)])
    finally:
        c.write_new(a/"exit.json",dict(returncode=code))
        x,_=q.snapshot(a,"post",o)
    c.require(code==0 and abs(x-slot["positions"][-1])<=10,"PVT capture failed")
    apex,frames=matches(a,spec,name)
    c.write_new(a/"accepted.json",dict(id=name if qualification else slot["id"],session=session,
                route=name,pvt=True,apex_pulse=apex,frames=frames,prefix=str(a),
                inputs={str(f):c.sha(f) for f in a.iterdir()}))
    print(slot["id"],"accepted",name,apex,frames,flush=True)


def ledger(path,p,qualification=False,load=False):
    slots={t["id"]:t for t in p["trials"]}
    if qualification:
        slots={n:v["slot"] for n,v in p["e2"].items()}
    known,records={},[]
    for r in path.glob("attempts/*/accepted.json"):
        row=c.c.read(r)
        name=row["id"]
        c.require(name in slots and name not in known and
                  all(c.sha(f)==d for f,d in row["inputs"].items()),"Acquisition receipt changed")
        known[name]=row
        if load:
            if row.get("pvt"):
                w,legs=capture_pvt(Path(row["prefix"]),slots[name],row["route"],p["e2"][row["route"]]["knots"])
            else:
                w,legs=c.capture(Path(row["prefix"]),slots[name])
            records.append((slots[name],row["session"],w,legs))
    return known,records


def session_run(p,index,session):
    known,_=ledger(ROOT,p)
    named={t["id"]:t["session"] for t in p["trials"]}
    c.require(all((named[k]==index)==(a["session"]==session) for k,a in known.items()),"Independent session ID disagrees")
    c.require(index==1 or sum(named[k]==1 for k in known)==12,"Complete the first session before second")
    if index==2:
        c.require(input("Confirm independent second setup. Type session ID: ").strip()==session,
                  "Independent second setup not attested")
    c.require(not (ROOT/"score_started.json").exists(),"Evaluation already started")
    auth=ROOT/f"session_{index}.json"
    if not auth.exists():
        c.write_new(auth,dict(id=session,session=index,approved_at_utc=datetime.now(timezone.utc).isoformat(),
                    confirmed_in_chat=True))
    else:
        c.require(c.c.read(auth)["id"]==session,"Session metadata changed")
    for slot in p["trials"]:
        if slot["session"]!=index or slot["id"] in known:
            continue
        if slot["family"]=="E2":
            pvt(ROOT,p,slot,session,False)
        else:
            subset={**p,"trials":[v for v in p["trials"] if v["family"]!="E2"]}
            normal={k:v for k,v in known.items() if not v.get("pvt")}
            answers={"Authorized slot ID: ":slot["id"],"Actual field session ID: ":session,
                     "Confirm separately started or date-separated E session: ":session,
                     "Confirm this protocol, scope, field conditions and safeguards with READY: ":"READY"}
            with patch.object(c,"ledger",return_value=(normal,[])),patch.object(c,"verify_release",return_value=None), \
                 patch("builtins.input",side_effect=answers.__getitem__):
                c.batch(ROOT,subset)
        known,_=ledger(ROOT,p)


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("op",choices=("freeze","qualify","run","pending","score"))
    ap.add_argument("--index",type=int,choices=(1,2))
    ap.add_argument("--session")
    args=ap.parse_args()
    p=frozen()
    f=ROOT/"protocol.json"
    if args.op=="freeze":
        ROOT.mkdir(parents=True)
        c.write_new(f,p)
        f.with_suffix(".sha256").write_text(c.sha(f)+"\n",encoding="ascii")
        return
    c.require(c.c.read(f)==p and c.sha(f)==f.with_suffix(".sha256").read_text().strip(),"E seal changed")
    qp=ROOT/"qualification"
    done,_=ledger(qp,p,True)
    if args.op=="pending":
        accepted,_=ledger(ROOT,p)
        print("E2 qualification",sorted(done),"formal E",sorted(accepted))
        return
    if args.op=="score":
        accepted,records=ledger(ROOT,p,load=True)
        c.require(len(accepted)==24 and len({v["session"] for v in accepted.values()})==2,
                  "Two complete independent sessions required")
        c.require(input("Confirm formal one-time scoring. Type protocol ID: ").strip()==ID,"Score authorization missing")
        c.write_new(ROOT/"score_started.json",dict(candidate="T1",at_utc=datetime.now(timezone.utc).isoformat(),accepted=accepted))
        result,*tables=c.e_score(records,"T1")
        for name,frame in zip(("grades.csv","metrics.csv","waveforms.csv.gz","peak_windows.csv",
                               "worst_by_speed_direction.csv","switch_diagnostics.csv"),tables):
            frame.to_csv(ROOT/name,index=False)
        c.write_new(ROOT/"grade.json",result)
        return
    c.require(input(f"Confirm site and scope. Type {ID}: ").strip()==ID,"Site confirmation missing")
    with c.locked(ROOT),c.locked(c.ROOT/"manifest/formal_a","hardware.lock"):
        if args.op=="qualify":
            for name,spec in p["e2"].items():
                if name not in done:
                    pvt(qp,p,spec["slot"],QUAL,True)
        else:
            c.require(set(done)==set(p["e2"]),"Fresh E2 qualification incomplete")
            c.require(args.index and args.session and args.session!=QUAL,"Missing actual E session")
            session_run(p,args.index,c.identifier(args.session))


if __name__=="__main__":
    main()
