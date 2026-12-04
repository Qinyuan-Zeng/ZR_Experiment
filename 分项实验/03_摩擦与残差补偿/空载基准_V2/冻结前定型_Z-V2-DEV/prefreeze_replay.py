"""Shared offline replay, scoring and trial evidence for pre-freeze and sealed evaluation."""
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HERE=Path(__file__).resolve().parent
V2=HERE.parent
sys.path.insert(0,str(V2))
sys.path.insert(0,str(HERE/"release"))
import dev_capture as d
import v2_frozen_inference as iv

PHASES=("Loading","Arrival","Hold")
LAGS=(0,40,60)


def native(path):
    w=pd.read_csv(path,usecols=["encoder_position_raw","planner_position_watch","planner_velocity_watch",
                               "current_feedback_raw"])
    seq=tuple(w[c].to_numpy(float) for c in ("encoder_position_raw","planner_position_watch",
                                             "planner_velocity_watch","current_feedback_raw"))
    assert all(np.isfinite(x).all() for x in seq),path
    return seq


def state_arrays(x,p,pv_raw,f,lag):
    pv=pv_raw/iv.TICK
    k=f-lag
    v25=lambda y,i:(y[i]-y[i-500])/.025
    a30=lambda y,i:(y[i]-2*y[i-300]+y[i-600])/.015**2
    v=pv[k]+.5*(v25(x,k)-v25(p,k))
    a=(pv[k]-pv[k-100])/iv.DT+.5*(a30(x,k)-a30(p,k))
    return v,a


def known_direction(v,direction):
    valid=np.flatnonzero(np.abs(v)>500)
    ok=np.zeros(len(v),dtype=bool)
    if direction:
        ok[:]=True
    elif len(valid):
        ok[valid[0]:]=True
    return ok


def load_sessions_manifest(protocol_path,session,n):
    ph=d.digest(protocol_path)
    spec=d.load(protocol_path)
    plan={t["id"]:t for t in spec["sessions"][session]}
    folder=protocol_path.parent/session
    identity=d.load(folder/"session_binding.json")
    assert identity["planned_session"]==session and identity["protocol_sha256"]==ph
    records,_=d.accepted_ledger(folder,set(plan),ph)
    assert len(plan)==len(records)==n and set(plan)==set(records)
    summary=pd.read_csv(folder/"accepted_trials.csv")
    assert len(summary)==n and summary.trial_id.is_unique and set(summary.trial_id)==set(records)
    for row in summary.itertuples(index=False):
        rec=records[row.trial_id]
        assert (row.attempt,row.actual_session_id,row.launch_id,row.frames)==(
            rec["attempt"],identity["actual_session_id"],rec["launch_id"],rec["metrics"]["frames"])
        assert rec["actual_session_id"]==identity["actual_session_id"]
        binding=d.load(folder/"attempts"/rec["attempt"]/"binding.json")
        assert binding["trial"]==plan[row.trial_id] and binding["protocol_sha256"]==ph
        assert binding["actual_session_id"]==identity["actual_session_id"]
    return folder,identity,plan,records


class Replay:
    def __init__(self,protocol,session,n,name,full_check=False):
        folder,identity,plan,records=load_sessions_manifest(protocol,session,n)
        tables,inputs,inventory=[],[],[]
        self.trials=[]
        self.cache={}
        for ordinal,record in enumerate(sorted(records.values(),key=lambda r:r["attempt"]),1):
            t=plan[record["trial_id"]]
            path=folder/"attempts"/record["attempt"]
            if full_check:
                assert d.check_watch(path,t)==record["metrics"]
            x,p,pv,fb=native(path/"watch.csv")
            ev=record["metrics"]["event_frames"]
            start,arr,end=(ev[k] for k in ("approach_after","approach_settled","hold_end"))
            assert start-660>=ev["setup_hold_begin"] and end<len(x)
            assert abs(np.trapezoid(pv[start:arr+1])- (p[arr]-p[start]))<=10,t["id"]
            f=np.arange(start,end+1,100)
            vref=(x[f]-x[f-500])/.025
            pv_now=pv[f]/iv.TICK
            delta=np.abs(pv_now)-np.abs(pv[f-100]/iv.TICK)
            age=(f-arr)*iv.TICK
            phase=np.where(age<0,"Loading",np.where(age<.2,"Arrival","Hold"))
            pos_ok=(iv.LO<=x[f])&(x[f]<=iv.HI)
            hist=record["history"]
            lagged={lag:state_arrays(x,p,pv,f,lag) for lag in LAGS}
            ref_ok=(pos_ok & (abs(vref)<=iv.VMAX) & (abs(lagged[0][0])<=iv.VMAX)
                    & known_direction(vref,hist["direction"]) & known_direction(lagged[0][0],hist["direction"]))
            quality_flag="holding_position_quality" in record["metrics"]["flags"]
            valid=ref_ok & ((phase=="Loading") | (not quality_flag))
            clock=int(d.fields(path/"native.txt")["approach_after_tick"])
            tables.append(pd.DataFrame(dict(dataset=name,session=session,ordinal=ordinal,
                trial=t["id"],attempt=record["attempt"],launch_id=record["launch_id"],
                actual_session_id=identity["actual_session_id"],frame=f,card_tick_raw=(clock+f-start)%2**32,
                elapsed_s=(f-start)*iv.TICK,arrival_age_s=age,nominal_hold_s=t["hold_ms"]/1000,
                phase=phase,x_pulse=x[f],current_raw=fb[f],strict_position=pos_ok,
                strict_reference=ref_ok,hold_quality_flag=quality_flag,valid_B=valid,
                cruise= (abs(pv_now)>=1590)&(abs(delta)<=25),braking=delta < -25,
                group=t["group"],subset=t.get("subset",t.get("shape","single")),
                condition=t.get("condition",t.get("cell",t["group"])),
                commanded_speed=t["speed"],low_speed=t.get("low_speed",np.nan),
                direction=1 if t["target"]>t["start"] else -1,target_pulse=t["target"],
                target_core=12000<=t["target"]<=20000)))
            inputs.append(lagged)
            self.trials.append((path,record,t))
            inventory.append(dict(trial=t["id"],ordinal=ordinal,attempt=record["attempt"],
                                  watch_sha256=record["files"]["watch.csv"],verdict_sha256=d.digest(path/"verdict.json")))
        self.table=pd.concat(tables,ignore_index=True)
        self.states={lag:tuple(np.concatenate([part[lag][i] for part in inputs]) for i in (0,1))
                     for lag in LAGS}
        self.audit=dict(protocol=d.load(protocol)["id"],protocol_sha256=d.digest(protocol),name=name,
                         actual_session_id=identity["actual_session_id"],accepted=n,
                         acceptance_sha256=d.digest(folder/"accepted_trials.csv"),
                         session_binding_sha256=d.digest(folder/"session_binding.json"),trials=inventory)

    def design(self,lag,structure,mechanism):
        key=(lag,structure)
        if key in self.cache:
            return self.cache[key]
        g=self.table
        v,a=self.states[lag]
        vv=np.clip(v,-iv.VMAX,iv.VMAX)
        xx=np.clip(g.x_pulse.to_numpy(),iv.LO,iv.HI)
        arr=np.empty((len(g),57 if structure=="original_57" else 60))
        r0=np.empty(len(g))
        known=np.empty(len(g),dtype=bool)
        for (_,q),(_,record,_) in zip(g.groupby("trial",sort=False),self.trials):
            history=record["history"]
            state=iv.Features(structure,history["direction"],history["static_age_s"])
            for i in q.index:
                f,direction=state.step(xx[i],vv[i])
                arr[i]=f
                r0[i]=iv.mechanism(mechanism,xx[i],vv[i],a[i],direction)
                known[i]=bool(state.direction)
        self.cache[key]=(arr,r0,vv,np.abs(v)<=iv.VMAX,known)
        return self.cache[key]

    def prediction(self,model,tau=None):
        lag=model["lag_frames"]
        z,r0,v,strict_speed,known=self.design(lag,model["structure"],model["mechanism"])
        unanchored=r0+z@np.asarray(model["coefficients"])
        g=self.table
        bias=np.zeros(len(g))
        previous=None
        allowed=g.cruise.to_numpy()&g.strict_reference.to_numpy()&strict_speed&known
        brake=g.braking.to_numpy()
        current=g.current_raw.to_numpy()
        for _,q in g.groupby("trial",sort=False):
            launch=q.launch_id.iloc[0]
            if launch!=previous:
                anchor=iv.Anchor(model["tau_anchor"] if tau is None else tau)
                previous=launch
            anchor.reset_trial()
            for i in q.index:
                bias[i]=anchor.step(v[i],unanchored[i],current[i],allowed[i],brake[i])
        out=unanchored+bias
        assert np.isfinite(out).all()
        return out,bias,strict_speed,known


def windows(g):
    age=g.arrival_age_s
    core=g.target_core & g.nominal_hold_s.ge(4)
    return {
        "Loading":g.phase.eq("Loading"),
        "Arrival":age.ge(0) & age.lt(.2),
        "Hold":core & age.ge(.2) & age.lt(2),
        "Hold_0_4":core & age.ge(0) & age.lt(4),
        "Startup":g.phase.eq("Loading") & g.elapsed_s.lt(.05),
    }


def score_rows(table,prediction,mask):
    q=table.loc[mask]
    if q.empty:
        return dict(points=0,trials=0,rmse=None,mae=None,p95=None,bias=None)
    e=(q.current_raw.to_numpy()-prediction[q.index])
    w=1/q.groupby("trial").trial.transform("size").to_numpy()
    j=np.argsort(np.abs(e))
    i=np.searchsorted(np.cumsum(w[j]),.95*w.sum())
    return dict(points=len(q),trials=int(q.trial.nunique()),rmse=float(np.sqrt(np.average(e**2,weights=w))),
                mae=float(np.average(np.abs(e),weights=w)),p95=float(abs(e[j[i]])),
                bias=float(np.average(e,weights=w)))


def score(table,prediction,subset=None):
    selected=pd.Series(True,index=table.index) if subset is None else subset
    for window,mask in windows(table).items():
        mask=mask & selected
        total=int(mask.sum())
        if not total:
            continue
        for mode in ("A","B"):
            metrics=score_rows(table,prediction,mask if mode=="A" else mask&table.valid_B)
            yield dict(mode=mode,window=window,expected=total,coverage=metrics["points"]/total,**metrics)
