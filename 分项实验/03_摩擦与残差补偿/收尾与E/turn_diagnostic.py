"""SB-2 engineering observation on the same motion with two extra Watch channels."""
import argparse
from pathlib import Path
from unittest.mock import patch

import turn_probe as t

np,pd=t.np,t.pd
PROTOCOL = "Z-TURN-PROBE-SB-2-D01"
DIR = t.HERE/"turn_diagnostics"/PROTOCOL/"SB-2"
EXE = t.ROOT/"bin/x64/Release/turn_probe_diag/ZRFrictionCurrent.exe"


def hashes():
    inputs=[EXE,EXE.with_name("gts.dll"),t.ROOT/"src/turn_probe_diag.cpp",Path(__file__),Path(t.__file__)]
    return {f.name:t.sha(f) for f in inputs}


def measure(x,plan,start):
    n=len(x)
    begin,end=max(0,start+2500),min(n,start+6500)
    t.require(end-begin>=400,"Apex window incomplete")
    i=begin+int(np.argmin(plan[begin:end]))
    j=begin+int(np.argmin(x[begin:end]))
    planned=float(plan[i])
    target=15000.
    t.require(14500<=planned<=15500,"Watch planner position scale or trajectory unverified")
    return dict(planner_apex_pulse=planned,feedback_at_planner_apex_pulse=float(x[i]),
                actual_apex_pulse=float(x[j]),planner_at_actual_apex_pulse=float(plan[j]),
                planned_apex_ms=(i-start)*.05,actual_apex_ms=(j-start)*.05,
                planner_to_target_pulse=planned-target,actual_to_target_pulse=float(x[j]-target),
                feedback_minus_plan_at_planner_apex_pulse=float(x[i]-plan[i]),
                feedback_minus_plan_at_actual_apex_pulse=float(x[j]-plan[j]),
                original_apex_pass=bool(abs(x[j]-target)<=10))


def replay(a,route):
    t.require(route=="SB-2","Only SB-2 is covered")
    m=dict(line.split("=",1) for line in (a/"native.txt").read_text().splitlines() if "=" in line)
    t.require(m.get("outcome")=="complete" and m.get("watch_contiguous")=="1" and m.get("trap_restored")=="1",
              "Capture incomplete")
    t.require(t.c.read(a/"exit.json")["returncode"]==0,"Native return code")
    w=pd.read_csv(a/"watch.csv")
    ticks=w.card_tick_raw.to_numpy(np.int64)
    t.require(len(w)>10000 and np.isfinite(w.to_numpy(float)).all() and
              np.array_equal((ticks-ticks[0])%2**32,w.frame.to_numpy()) and
              np.array_equal(w.frame.to_numpy(),np.arange(len(w))),"Invalid 50 us ticks")
    b=pd.read_csv(a/"watch_batches.csv")
    t.require(b.column.to_list()==[1,2,3,4,5] and b["count"].eq(len(w)).all()
              and b.rc.eq(0).all(),"Watch channels did not return complete data")
    def event(key):
        i=(int(m[key+"_tick"])-int(ticks[0]))%2**32
        t.require(i<len(w),"Invalid event tick")
        return i
    pre,end,start,arrive,tail,stop=(event(key) for key in
        ("initial_hold_begin","initial_hold_end","start_after","arrival","terminal_hold_begin","terminal_hold_end"))
    t.require(pre<end<=start<arrive<=tail<stop,"Invalid event order")
    x=w.encoder_position_raw.to_numpy()
    plan=w.planner_position_watch.to_numpy()
    for l,r in ((pre,end),(tail,stop)):
        t.require(r-l+1>=20000 and np.max(np.abs(x[l:r+1]-17000))<=10
                  and np.ptp(x[l:r+1])<=10 and np.max(np.abs(plan[l:r+1]-17000))<=2,
                  "Failed stationary hold or planner units check")

    result=measure(x,plan,start)
    group=w.loc[(w.frame-start).between(3600,5400)].copy()
    group.insert(0,"time_from_start_ms",(group.frame-start)*.05)
    group["feedback_minus_plan_pulse"]=group.encoder_position_raw-group.planner_position_watch
    group.to_csv(a/"apex_50us.csv",index=False,encoding="utf-8-sig")
    return dict(result,route=route,frames=len(w),state="diagnostic_only",
                planner_velocity_apex_watch=float(w.planner_velocity_watch.iloc[
                    start+round(result["planned_apex_ms"]/.05)]))


def freeze():
    t.require(not DIR.exists(),"Diagnostic already sealed")
    old_dir=t.PROBE/"SB-2"
    old=t.approved(old_dir)
    DIR.mkdir(parents=True)
    p=dict(id=PROTOCOL,route="SB-2",table=old["table"],limits=old["limits"],code=hashes(),
           source_protocol_sha=t.sha(old_dir/"protocol.json"),purpose="Same trajectory, extra Watch channels only")
    t.save(DIR/"protocol.json",p)
    (DIR/"protocol.sha256").write_text(t.sha(DIR/"protocol.json")+"\n",encoding="ascii")
    print(PROTOCOL,p["limits"],"PVT table",p["table"])


def run():
    with t.locked(DIR):
        protocol=DIR/"protocol.json"
        t.require(t.sha(protocol)==(DIR/"protocol.sha256").read_text().strip(),"Diagnostic seal mismatch")
        p=t.c.read(protocol)
        t.require(p["id"]==PROTOCOL and p["code"]==hashes() and
                  p["source_protocol_sha"]==t.sha(t.PROBE/"SB-2"/"protocol.json"),"Diagnostic provenance mismatch")
        with patch.object(t,"EXE",EXE),patch.object(t,"check_capture",replay):
            t.run(DIR,p)


def selftest():
    x=np.full(12000,17000.)
    p=x.copy()
    x[6000]=15011
    p[6002]=15000
    r=measure(x,p,1500)
    assert r["actual_to_target_pulse"]==11 and r["planner_to_target_pulse"]==0
    assert not r["original_apex_pass"]
    p[6002]=15011
    r=measure(x,p,1500)
    assert r["planner_to_target_pulse"]==11 and r["actual_to_target_pulse"]==11
    print("Synthetic planner-offset and feedback-offset cases distinguished.")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation",choices=("selftest","freeze","capture"))
    args=parser.parse_args()
    try:
        {"selftest":selftest,"freeze":freeze,"capture":run}[args.operation]()
    except (OSError,ValueError,KeyError,AssertionError,KeyboardInterrupt) as e:
        parser.exit(1,f"SB-2 diagnostic: {e}\n")
