"""Predeclared V2.0 tuning. Only DEV-01 S1–S4 are passed to the fitter."""
from collections import Counter
from itertools import product
import json
from pathlib import Path

import numpy as np
import pandas as pd

import prefreeze_replay as replay

HERE=replay.HERE
V2=replay.V2
OUT=HERE/"results"
RELEASE=HERE/"release"
GRID=OUT/"predeclared_tuning_grid.json"
MODEL=RELEASE/"Z-V2-MODEL-01_frozen_model.json"
d=replay.d
iv=replay.iv
CONFIG=d.load(GRID)
DEV1=V2/"manifest/Z-V2-DEV-01/protocol.json"
DEV2=V2/"manifest/Z-V2-DEV-02/protocol.json"
THREE=("Loading","Arrival","Hold")
BASIC=CONFIG["base"]
WEIGHTS={"Loading":.50,"Arrival":.20,"Hold":.30}


def write(path,obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf8")


def mechanisms():
    root=V2.parent
    pos=root.parent/"01_位置相关空载电流辨识/models/position_B_primary_v1.json"
    alpha=root.parent/"02_等效惯性电流辨识/results/d/Z-DP_20261126-095126_343_29884_summary.json"
    fr=root/"manifest/formal_a/Z-AF-20261126-03/models_frozen.json"
    paths=(pos,alpha,fr)
    old=d.load(V2/"开发集建模_S1_S4/results/development_config.json")
    refs={}
    for p,k in zip(paths,("P1","P2","F1")):
        value=d.digest(p)
        assert old["mechanism_sha256"][p.name]==value
        refs[k]=dict(path=p.relative_to(root.parent).as_posix(),sha256=value)
    return dict(position=d.load(pos),alpha=d.load(alpha)["alpha"],
                friction=d.load(fr)["models"]["F1"]),refs


def tuning_model(c,coeff,mechanism,refs,source):
    return dict(id="Z-V2-MODEL-01",status="pending_user_seal",fit_protocol="Z-V2-DEV-01",
                fit_sessions=["S1","S2","S3","S4"],fit_trials=230,
                **c,lag_frames=int(c["lag_ms"]/.05),coefficients=np.asarray(coeff).tolist(),
                coefficient_source=source,mechanism=mechanism,mechanism_references=refs,
                spatial_nodes=list(range(10000,22001,1000)),
                tau=dict(arr_move=.03,arr_stop=.25,slow_move=.05,slow_stop=3.,peak_decay=2.),
                anchor=dict(enter_pulse_s=2000,stay_pulse_s=1600,min_samples=5,
                            sample_ms=5,cruise_delta_pulse_s=25,freeze="first observed braking or contact-risk"),
                domain=dict(position_pulse=[10000,22000],abs_speed_pulse_s_max=20000,
                            outside="clamp position and velocity; report strict flags; no output gap for validated native inputs"))


class Fitter:
    def __init__(self,training,mech):
        assert {x.audit["name"] for x in training}=={"S1","S2","S3","S4"}
        assert all(x.audit["protocol"]=="Z-V2-DEV-01" for x in training)
        self.training=training
        self.mech=mech
        self.cached={}

    def summary(self,session,lag,structure):
        key=(session.audit["name"],lag,structure)
        if key not in self.cached:
            z,r0,*_=session.design(lag,structure,self.mech)
            g=session.table
            mask=(g.valid_B & (g.arrival_age_s<g.nominal_hold_s)).to_numpy()
            q=g.loc[mask,["trial","phase"]]
            n=q.groupby(["trial","phase"]).phase.transform("size").to_numpy()
            w=q.phase.map(WEIGHTS).to_numpy()/n
            X=z[mask]
            weighted=X*np.sqrt(w[:,None])
            self.cached[key]=(weighted.T@weighted,X.T@(w*(g.current_raw.to_numpy()[mask]-r0[mask])),w.sum())
        return self.cached[key]

    def solve(self,c,exclude=None):
        data=[self.summary(s,int(c["lag_ms"]/.05),c["structure"])
              for s in self.training if s.audit["name"]!=exclude]
        mass=sum(x[2] for x in data)
        G=sum(x[0] for x in data)/mass
        rhs=sum(x[1] for x in data)/mass
        scale2=np.maximum(np.diag(G),.02**2)
        D=np.zeros((44,len(rhs)))
        for i in range(44):
            block,j=divmod(i,11)
            start=block*13+j
            D[i,start:start+3]=(1,-2,1)
        return np.linalg.solve(G+c["ridge"]*np.diag(scale2)+c["curvature"]*(D.T@D),rhs)


def targets(rows,limit):
    def passes(m,k,cap):
        value=abs(m["bias"]) if k=="abs_bias" else m[k]
        return value<=cap
    return all(passes(rows[phase],key,cap) for phase,lim in limit.items() for key,cap in lim.items())


def mean_error(rows):
    return sum(rows[k]["rmse"] for k in ("Loading","Hold"))/2


def assess(current,base,off,key):
    track=current[key]
    return targets(track,CONFIG["d1_target"] if key=="S5" else CONFIG["extreme"])


def eligible(index,base,off):
    return all(assess(index,base,off,key) and mean_error(index[key])<mean_error(off[key]) for key in base)


def beats_base(index,base):
    rule=CONFIG["replacement"]
    for key,reference in base.items():
        q=index[key]
        gain=mean_error(reference)-mean_error(q)
        alternate=(reference["Startup"]["rmse"]-q["Startup"]["rmse"]>=rule["each_set_startup_gain"]
                   and all(q[k]["rmse"]<=reference[k]["rmse"] for k in ("Loading","Hold")))
        if gain+1e-12<rule["each_set_mean_gain"] and not alternate:
            return False
        if any(q[k]["rmse"]-reference[k]["rmse"]>rule["any_window_max_rmse_regression"]
               or q[k]["p95"]-reference[k]["p95"]>rule["any_window_max_p95_regression"] for k in THREE):
            return False
    return True


def compare_streaming(run,model):
    worst=0.
    baseline,*_=run.prediction(model)
    # Includes transitions and full HOLD for one trial from each actual launch.
    checked_launches=set()
    for (_,q),(path,record,_) in zip(run.table.groupby("trial",sort=False),run.trials):
        launch=q.launch_id.iloc[0]
        if launch not in checked_launches:
            stepper=iv.ZRA_BaseModel_V2(model)
            checked_launches.add(launch)
        x,p,pv,fb=replay.native(path/"watch.csv")
        hist=record["history"]
        stepper.reset(hist["direction"],hist["static_age_s"])
        for i,f in zip(q.index,q.frame):
            w=slice(f-660,f+1)
            actual=stepper.step(x[w],p[w],pv[w],fb[f])
            worst=max(worst,abs(actual["I0_hat"]-baseline[i]))
    assert worst<1e-9,worst
    x=11500+.3*np.arange(1600)
    px=x.copy()
    pv=np.full(1600,.3)
    fb=np.linspace(300,350,1600)
    def synthetic(x,px,pv,fb,lag):
        m=iv.ZRA_BaseModel_V2(dict(model,lag_frames=lag,tau_anchor=.25))
        m.reset(-1,.7)
        return [m.step(x[f-660:f+1],px[f-660:f+1],pv[f-660:f+1],fb[f])["I0_hat"]
                for f in range(660,1600,100)]
    cut=1160
    changed=[a.copy() for a in (x,px,pv,fb)]
    for a in changed:
        a[cut+1:]+=7
    changed_fb=fb.copy()
    changed_fb[cut:]+=25
    for lag in replay.LAGS:
        prefix=synthetic(x,px,pv,fb,lag)
        assert prefix[:6]==synthetic(*changed,lag)[:6]
        current=synthetic(x,px,pv,changed_fb,lag)
        assert prefix[:6]==current[:6] and prefix[6]!=current[6]
    m=iv.ZRA_BaseModel_V2(model)
    m.reset(1,1.)
    result=m.step(np.full(661,9999.),np.full(661,10000.),np.full(661,1.3),0.)
    assert not result["strict_position"] and not result["strict_speed"] and np.isfinite(result["I0_hat"])
    return worst


def main():
    mech,refs=mechanisms()
    fit=[replay.Replay(DEV1,s,n,s) for s,n in (("S1",58),("S2",58),("S3",57),("S4",57))]
    tuner=Fitter(fit,mech)
    tuning={"S5":replay.Replay(DEV1,"S5",40,"S5"),
            "DEV02_S1":replay.Replay(DEV2,"S1",58,"DEV02_S1",full_check=True)}
    write(OUT/"input_audit.json",dict(fit=[s.audit for s in fit],validation=[r.audit for r in tuning.values()],
                                       grid_sha256=d.digest(GRID)))
    coeff=d.load(V2/"开发集建模_S1_S4/results/full_development_candidates.json")
    c0=coeff["models"]["R1_fused_decay_025"]
    assert c0["fit_sessions"]==["S1","S2","S3","S4"] and len(c0["coefficient"])==57
    fitted,tests,all_rows={},{},[]
    seen=set()
    def test(name,c,source=None):
        key=tuple(c[k] for k in ("lag_ms","structure","ridge","curvature","tau_anchor"))
        if key in seen:
            return
        seen.add(key)
        theta=c0["coefficient"] if source else tuner.solve(c)
        model=tuning_model(c,theta,mech,refs,"existing full S1–S4 candidate" if source else "refit S1–S4 fixed B mask")
        fitted[name]=model
        tests[name]={}
        for set_id,run in tuning.items():
            pred,*_=run.prediction(model)
            rows=list(replay.score(run.table,pred))
            tests[name][set_id]={r["window"]:r for r in rows if r["mode"]=="A"}
            all_rows.extend(dict(candidate=name,dataset=set_id,**c,**r) for r in rows)
    test("C0_base_clamped",BASIC,True)
    test("C0_anchor_off",dict(BASIC,tau_anchor=0),True)
    for lag,structure in product(CONFIG["lag_ms"],CONFIG["structures"]):
        test(f"align_{lag}_{structure}",dict(BASIC,lag_ms=lag,structure=structure))
    base,off=tests["C0_base_clamped"],tests["C0_anchor_off"]
    def rank(name):
        q=tests[name]
        return (not eligible(q,base,off),sum(mean_error(z) for z in q.values())/2,name)
    first=min((name for name in tests if name!="C0_anchor_off"),key=rank)
    pairs={ (m["lag_ms"],m["structure"]) for m in (fitted[first],fitted["C0_base_clamped"]) }
    ref=CONFIG["refine"]
    for (lag,structure),r,c,tau in product(sorted(pairs),ref["ridge"],ref["curvature"],ref["tau_anchor"]):
        test(f"refine_{lag}_{structure}_r{r}_c{c}_t{tau}",dict(lag_ms=lag,structure=structure,ridge=r,curvature=c,tau_anchor=tau))
    qualified=[n for n,q in tests.items() if n not in ("C0_base_clamped","C0_anchor_off")
               and eligible(q,base,off) and beats_base(q,base)]
    selected=min(qualified,key=rank) if qualified else "C0_base_clamped"
    model=fitted[selected]
    hard=eligible(tests[selected],base,off)
    model.update(candidate=selected,eligible_for_seal_review=bool(hard),source_grid_sha256=d.digest(GRID))
    write(MODEL,model)
    pd.DataFrame(all_rows).to_csv(OUT/"candidate_metrics.csv",index=False,encoding="utf-8-sig")
    write(OUT/"decision.json",dict(selected=selected,first_stage=first,refinement_pairs=sorted(pairs),
          eligible_for_seal_review=bool(hard),C0_eligible=eligible(base,base,off),replacements=qualified,
          scores=tests[selected],primary="A",total_candidates=len(tests)))
    # Score the selected model without anchor and record full trajectories on both development-only sets.
    cold=[]
    fallback={}
    for key,run in tuning.items():
        pred,bias,sv,hist=run.prediction(model)
        off_pred,*_=run.prediction(model,tau=0)
        g=run.table.copy()
        g["I0_hat"]=pred
        g["I0_hat_anchor_off"]=off_pred
        g["anchor_bias"]=bias
        g["strict_speed"]=sv
        g["strict_domain"]=g.strict_position&g.strict_speed
        g["history_known"]=hist
        g.to_csv(OUT/(key+"_full_replay.csv.gz"),index=False)
        by=[]
        for field in ("trial","group","condition","target_pulse","commanded_speed"):
            for value,q in g.groupby(field):
                by.extend(dict(slice=field,level=value,candidate="selected",**r) for r in replay.score(g,pred,g.index.isin(q.index)))
                if field=="condition":
                    by.extend(dict(slice=field,level=value,candidate="anchor_off",**r) for r in replay.score(g,off_pred,g.index.isin(q.index)))
        pd.DataFrame(by).to_csv(OUT/(key+"_by_trial_condition.csv"),index=False,encoding="utf-8-sig")
        for label,m in (("first6",g.ordinal.le(6)),("later",g.ordinal.gt(6))):
            cold.extend(dict(dataset=key,order_group=label,fit_role="tuning_only",**q) for q in replay.score(g,pred,m))
        if key=="S5":
            for label,mask in (("15-20mm_s",g.commanded_speed.between(15,20)),("dual_speed",g.subset.eq("dual_speed"))):
                rows={r["window"]:r for r in replay.score(g,pred,mask) if r["mode"]=="A"}
                fallback[label]=dict(target_pass=targets(rows,CONFIG["d1_target"]),
                    extreme_pass=targets(rows,CONFIG["extreme"]),windows=rows)
    for held in fit:
        name=held.audit["name"]
        c={k:model[k] for k in BASIC}
        folded=tuning_model(c,tuner.solve(c,exclude=name),mech,refs,"leave-session-out cold audit")
        pred,*_=held.prediction(folded)
        for label,mask in (("first6",held.table.ordinal.le(6)),("later",held.table.ordinal.gt(6))):
            cold.extend(dict(dataset=name,order_group=label,fit_role="leave_session_out",**q) for q in replay.score(held.table,pred,mask))
    pd.DataFrame(cold).to_csv(OUT/"first6_vs_later.csv",index=False,encoding="utf-8-sig")
    write(OUT/"fallback_54.json",dict(triggered=not all(x["target_pass"] for x in fallback.values()),subgroups=fallback))
    error=compare_streaming(tuning["S5"],model)
    write(OUT/"inference_selftest.json",dict(native_session="DEV-01/S5",max_abs_batch_step_raw=error,
          frames=len(tuning["S5"].table),changed_future_prefix_exact=True,same_frame_current_causal=True,
          boundary_clamping_finite=True))
    print(json.dumps(dict(selected=selected,eligible_for_seal_review=hard,first=first,
                          candidate_count=len(tests),fallback=fallback,streaming_max_abs=error),
                     ensure_ascii=False),flush=True)


if __name__=="__main__":
    main()
