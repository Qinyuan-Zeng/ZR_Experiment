"""Frozen S-B capture and isolated E2 hardware qualification."""
import argparse
import shutil
import subprocess
import time
from uuid import uuid4

import run_closeout_s02 as s
from closeout_pvt_replay import capture_pvt, np
from turn_probe import ROUTES, route, planned
from evaluate import select

c=s.c
ID="Z-CLOSEOUT-PVT01"
ROOT=c.HERE/"pvt_qualification"/ID
EXE=c.ROOT/"bin/x64/Release/closeout_pvt/ZRFrictionCurrent.exe"
ORDER=("SB-1","SB-2","E2-original","E2-mirror")
TABLE=1
SESSION="Z-SB-E2Q-20261130-01"


def specification():
    sa=s.plan()
    old=c.verify(s.OLD)
    file=s.DIR/"protocol.json"
    c.require(c.c.read(file)==sa and c.sha(file)==file.with_suffix(".sha256").read_text().strip(),
              "S02 seal changed")
    inherited={}
    for path, parent in ((s.OLD,old),(s.DIR,sa)):
        known,_=c.ledger(path,parent)
        for a in (path/"attempts").glob("*/accepted.json"):
            name=c.c.read(a)["id"]
            c.require(name in known and name not in inherited,"Duplicate S-A/H acceptance")
            inherited[name]={"sha":c.sha(a),"file":str(a)}
    c.require(len(inherited)==16,"S-A/H incomplete")
    paths=(c.ROOT/"scripts/run_closeout_pvt.py",c.ROOT/"scripts/build_closeout_pvt.ps1",
           c.ROOT/"scripts/closeout_pvt_replay.py",EXE,EXE.with_name("gts.dll"),
           c.ROOT/"src/turn_probe_diag.cpp",c.ROOT/"src/turn_probe_variants.cpp",
           c.ROOT/"obj/x64/Release/closeout_pvt/closeout_pvt.cpp")
    routes={}
    for name in ORDER:
        native=subprocess.check_output([str(EXE),"--plan",name],text=True)
        k=np.loadtxt(native.splitlines(),delimiter=",",skiprows=1)
        np.testing.assert_allclose(k,planned(name),rtol=0,atol=1e-9)
        slot=route(name)
        routes[name]=dict(slot=slot,knots=k.tolist(),scope="supplement" if name.startswith("SB") else "qualification_only")
        need=4000+500+10+50*50+50**2/(2*.99)
        c.require(min(min(slot["positions"]),37000-max(slot["positions"]))>=need,"Trajectory clearance insufficient")
    return dict(id=ID,limits=sa["limits"],table=TABLE,routes=routes,inherited=inherited,
                protected={str(p):c.sha(p) for p in paths})


def snapshot(folder, label, limits):
    f=folder/(label+".txt")
    try:
        x=c.state(EXE,f,limits)
    except ValueError:
        info=fields(f)
        c.require(info.get("reason")=="not_idle_or_not_aligned" and
                  abs(float(info["velocity_pulse_s"]))==20000 and
                  all(info[k]=="0" for k in ("fault","moving","limit_plus","limit_minus","planner","planned_velocity_pulse_s")) and
                  info["mode"]=="2" and info["enabled"]=="1" and
                  abs(float(info["position_pulse"])-float(info["planned_pulse"]))<=2 and
                  abs(float(info["following_error_pulse"]))<=2,"Axis state failed outside known isolated speed reading")
        positions=[]
        for i in range(3):
            q=folder/f"{label}_recheck_{i+1}.txt"
            time.sleep(.25)
            positions.append(c.state(EXE,q,limits))
        c.require(max(positions+[float(info["position_pulse"])])-min(positions+[float(info["position_pulse"])])<=2,
                  "Feedback moved during independent recheck")
        f.rename(folder/(label+"_initial_rejected.txt"))
        shutil.copyfile(q,f)
        x=positions[-1]
    c.require(10490<=x<=21510,"Position outside authorized staging range")
    return x,float(fields(f)["planned_pulse"])


def fields(file):
    return dict(line.split("=",1) for line in file.read_text().splitlines() if "=" in line)


def captures(p):
    records={}
    for receipt in ROOT.glob("attempts/*/accepted.json"):
        evidence=c.c.read(receipt)
        name=evidence["route"]
        c.require(name in p["routes"] and name not in records and
                  evidence["scope"]==p["routes"][name]["scope"] and
                  all(c.sha(receipt.parent/n)==v for n,v in evidence["sha"].items()),"PVT receipt changed")
        records[name]=receipt.parent
    return records


def run(p):
    c.require(input(f"Confirm site and scope. Type {ID}: ").strip()==ID,"Site confirmation required")
    with c.locked(ROOT),c.locked(c.ROOT/"manifest/formal_a","hardware.lock"):
        if not (ROOT/"site_authorization.json").exists():
            c.write_new(ROOT/"site_authorization.json",dict(protocol=ID,session=SESSION,
                        scope=list(ORDER),description="On-site operator confirmed the four named slots"))
        done=captures(p)
        for name in ORDER:
            if name in done:
                continue
            spec=p["routes"][name]
            folder=ROOT/"attempts"/uuid4().hex
            folder.mkdir(parents=True)
            c.write_new(folder/"request.json",dict(name=name,session=SESSION,scope=spec["scope"],
                        protocol_sha=c.sha(ROOT/"protocol.json")))
            o=p["limits"]
            (folder/"limits.txt").write_text(" ".join(map(str,[*(o[k] for k in ("lo","hi","reserve","follow","stop","response")),p["table"]]))+"\n",encoding="ascii")
            x,expected=snapshot(folder,"before_transfer",o)
            target=spec["slot"]["positions"][0]
            if abs(x-target)>2 or abs(expected-target)>1:
                rc=None
                try:
                    rc=subprocess.call([str(EXE),"--transfer",name,str(folder)])
                finally:
                    c.write_new(folder/"transfer_exit.json",dict(returncode=rc))
                    snapshot(folder,"after_transfer",o)
                c.require(rc==0,"Transfer failed")
            x,expected=snapshot(folder,"pre",o)
            c.require(abs(x-target)<=2 and abs(expected-target)<=1,"First knot not ready")
            rc=None
            try:
                rc=subprocess.call([str(EXE),"--capture",name,str(folder)])
            finally:
                c.write_new(folder/"exit.json",dict(returncode=rc))
                x,expected=snapshot(folder,"post",o)
            c.require(rc==0 and abs(x-spec["slot"]["positions"][-1])<=10,"PVT acquisition failed")
            w,legs=capture_pvt(folder,spec["slot"],name,spec["knots"])
            actual=float(w.encoder_position_raw.iloc[legs[0]["settled"]])
            c.write_new(folder/"accepted.json",dict(route=name,scope=spec["scope"],apex_pulse=actual,
                        frames=len(w),sha={f.name:c.sha(f) for f in folder.iterdir()}))
            print(name,spec["scope"],"actual apex",actual,"frames",len(w),flush=True)


def selection(p):
    done=captures(p)
    c.require(set(done)==set(ORDER),"Both S-B and both E2 qualifications required")
    records=[]
    for path,trial_plan in ((s.OLD,c.verify(s.OLD)),(s.DIR,s.plan())):
        _,batch=c.ledger(path,trial_plan,True)
        records.extend(batch)
    for name in ORDER[:2]:
        spec=p["routes"][name]
        w,legs=capture_pvt(done[name],spec["slot"],name,spec["knots"])
        records.append((spec["slot"],SESSION,w,legs))
    report,metrics,waves,events,timing=select(records)
    c.require(not (ROOT/"selection.json").exists(),"Selection already computed")
    for name,frame in (("selection_metrics.csv",metrics),("selection_waves.csv.gz",waves),
                       ("selection_false_signs.csv",events),("selection_reversal_timing.csv",timing)):
        frame.to_csv(ROOT/name,index=False)
    c.write_new(ROOT/"selection.json",report)
    print(report)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("operation",choices=("freeze","run","pending","select"))
    operation=parser.parse_args().operation
    p=specification()
    f=ROOT/"protocol.json"
    if operation=="freeze":
        ROOT.mkdir(parents=True)
        c.write_new(f,p)
        f.with_suffix(".sha256").write_text(c.sha(f)+"\n",encoding="ascii")
        print(ID,list(p["routes"]))
        return
    c.require(c.sha(f)==f.with_suffix(".sha256").read_text().strip() and c.c.read(f)==p,"PVT freeze mismatch")
    if operation=="run":
        run(p)
    elif operation=="select":
        with c.locked(ROOT):
            selection(p)
    else:
        print("Accepted",list(captures(p)))


if __name__=="__main__":
    main()
