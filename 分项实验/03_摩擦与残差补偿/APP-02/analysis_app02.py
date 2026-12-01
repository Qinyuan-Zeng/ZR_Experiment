"""APP-02 blind replay and the single S1 frozen evaluation."""
import numpy as np
import pandas as pd

from app02 import (DIR,HERE,ID,TRACK,TZ,S1,verify,ledger,load,save,sha,require,locked,fields)
from datetime import datetime
from frozen_replay import predict as frozen,c
from replay import grid_trace
from models import predict as predict_hold
from identify import measure
from coverage import motion_audit

PHASES=("accelerate","cruise","brake","near_zero","startup")
WINDOWS=((0,.2),(.2,1),(1,2),(.2,2),(2,4),(4,6),(0,6))
OUT=HERE/"results"/ID/"S1"


def replay_grid(trial, raw, session, inference=False):
    path=raw/(trial["id"]+".csv")
    w=pd.read_csv(path)
    m=fields(path.with_suffix(".txt"))
    first=int(w.card_tick_raw.iloc[0])
    def event(name):
        return (int(m[name+"_tick"])-first)%2**32
    leg=dict(start=event("approach_after"),settled=event("approach_settled"),hold_end=event("hold_end"),
             target=trial["target"],direction=1,peak=trial["speed"],acc=400,dec=400,name="approach")
    g,_=grid_trace(w,dict(id=trial["id"],family=trial["condition"]),session,[leg])
    g["arrival_tick_offset"]=leg["settled"]
    g["target"]=trial["target"]
    g["hold_length_ms"]=trial["hold_ms"]
    return g


def compare(g, explicit):
    shaped,pred,available=frozen(g,"T1")
    t1=pd.Series(pred,index=g.index).where(available)
    motion=t1.where(g.candidate)
    mech=shaped.ip_raw+shaped.ia_raw+shaped.if_raw
    hold=predict_hold(g,explicit)
    u=(g.hold_age_s/.1).clip(0,1)
    w=u*u*(3-2*u)
    delta=t1-mech
    extension=mech+(1-w)*delta.where(w.lt(1),0)+w*hold.where(w.gt(0),0)
    return motion,extension.where(g.hold_zero & g.candidate)


def stats(q,series,stage):
    r=measure(q,series,series.notna())
    rmse,p95=(15,30) if stage=="loading" else (12,25)
    r["B"]=("insufficient" if not r["valid"] else "pass" if r["rmse"]<=rmse and r["p95"]<=p95 else "fail")
    return r


def score():
    with locked(DIR):
        plan=verify()
        known,_=ledger()
        blind=load(DIR/"S1-blind-seal.json")
        require(tuple(known)==S1 and blind["accepted"]=={k:x["attempt"] for k,x in known.items()},"S1 blind seal incomplete")
        for name,h in blind["files"].items():
            require(sha(DIR/name)==h,"Blind seal changed")
        marker=DIR/"score_started.json"
        previous=(DIR/"S1-score-complete.json").exists()
        require(not previous,"S1 has already been scored")
        if marker.exists():
            require(load(marker)["blind_sha256"]==sha(DIR/"S1-blind-seal.json"),"Scoring inputs changed")
        else:
            save(marker,dict(at=datetime.now(TZ).isoformat(),blind_sha256=sha(DIR/"S1-blind-seal.json")))
        OUT.mkdir(parents=True,exist_ok=True)
        all_trials=[]
        session=load(DIR/"S1.json")["session"]
        for t in plan:
            rec=known[t["id"]]
            g=replay_grid(t,HERE/"data/raw"/ID/rec["attempt"],session)
            g["actual_v"]=rec["quality"]["measured_speed_mm_s"]
            g["condition"]=t["condition"]
            g["role"]=t["role"]
            all_trials.append(g)
        g=pd.concat(all_trials,ignore_index=True)
        motion, hold=compare(g,load(TRACK)["full"]["SPL"])
        g["T1_loading"]=motion
        g["SPL_hold"]=hold
        rows=[]
        groups=[("core","core_all",g.loc[g.role.eq("core")])]
        for key,q in g.groupby("condition"):
            groups.append((q.role.iloc[0],key,q))
        for key,q in g.groupby("trace"):
            groups.append((q.role.iloc[0],key,q))
        for role,group,q in groups:
            for phase in ("all",*PHASES):
                mask=q.phase.isin(PHASES) if phase=="all" else q.phase.eq(phase)
                h=q.loc[mask]
                rows.append(dict(role=role,group=group,stage="loading",window=phase,**stats(h,h.T1_loading,"loading")))
            for lo,hi in WINDOWS:
                h=q.loc[q.hold_length_ms.ge(hi*1000) & q.hold_age_s.ge(lo-1e-9)&q.hold_age_s.lt(hi-1e-9)]
                if h.empty:
                    continue
                rows.append(dict(role=role,group=group,stage="hold",window=f"{lo:g}-{hi:g}s",
                                 **stats(h,h.SPL_hold,"hold")))
        pd.DataFrame(rows).to_csv(OUT/"逐试次分窗分相位.csv",index=False)
        gaps=[]
        for trial,q in g.groupby("trace"):
            move=q.loc[q.phase.isin(PHASES)]
            arrival=int(q.arrival_tick_offset.iloc[0])
            last=move.loc[move.T1_loading.notna(),"frame"]
            tail=0
            for phase in reversed(move.phase.to_list()):
                if phase!="near_zero":
                    break
                tail+=1
            gaps.append(dict(trial=trial, condition=q.condition.iloc[0],role=q.role.iloc[0],
                             near_zero_tail_grids=tail, near_zero_tail_grid_ms=5*tail,
                             last_valid_to_arrival_ms=(arrival-last.iloc[-1])*.05 if len(last) else None))
        pd.DataFrame(gaps).to_csv(OUT/"到位前盲区.csv",index=False)
        motion_audit({"APP02_S1_core":g.loc[g.role.eq("core")],
                      **{key:g.loc[g.condition.eq(key)] for key in ("W1","W2")}},OUT,frozen,measure,c)
        table=pd.DataFrame(rows)
        core=table.loc[table.group.isin(["core_all",*(f"V{i}" for i in range(1,7))])]
        decision=core.loc[(core.stage.eq("loading")&core.window.eq("all"))|
                          (core.stage.eq("hold")&core.window.isin(["0.2-1s","1-2s","0.2-2s"])),
                          ["group","stage","window","B"]]
        decision.to_csv(OUT/"S1阶段双门控.csv",index=False)
        save(DIR/"S1-score-complete.json",dict(at=datetime.now(TZ).isoformat(),independent_sessions=1,
                  provisional=True,blind_sha256=sha(DIR/"S1-blind-seal.json"),
                  result_hashes={p.name:sha(p) for p in OUT.glob("*.csv")}))
        print(core.loc[core.group.eq("core_all") & (core.window.isin(["all","0.2-2s"])),
                       ["stage","window","expected","valid","rmse","p95","B"]].to_string(index=False))

