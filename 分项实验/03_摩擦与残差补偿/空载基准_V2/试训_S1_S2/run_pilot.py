"""Exploratory, read-only S1 fit and S2 chronological replay. Units: raw and pulse."""
from collections import Counter
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
V2 = HERE.parent
sys.path.insert(0, str(V2))
import dev_capture as acquisition
from v2_inference import CruiseAnchor, mechanism_current

DT = .005
NATIVE_DT = .00005
STEP = 100
NODES = np.arange(10000, 22001, 1000)
TAU = {"arr_move": .03, "arr_stop": .25, "slow_move": .05, "slow_stop": 3., "peak_stop": 2., "anchor": .25}
WEIGHT = {"Loading": .50, "Arrival": .20, "Hold": .30}
RIDGE = .002
CURVATURE = .01
FEATURES = [f"{term}_{side}_{node}" for term in ("move","hold")
            for side in ("positive","negative") for node in NODES]
FEATURES += ["velocity_positive","velocity_negative","signed_peak_speed","arrival_state","slow_state"]
MODELS = ("R0","R1","R1_anchor")


def inputs():
    root = V2.parent
    paths = [
        root.parent/"01_位置相关空载电流辨识/models/position_B_primary_v1.json",
        root.parent/"02_等效惯性电流辨识/results/d/Z-DP_20261126-095126_343_29884_summary.json",
        root/"manifest/formal_a/Z-AF-20261126-03/models_frozen.json",
    ]
    provenance = acquisition.load(root/"B0/audit_provenance.json")
    for path,key in zip(paths,("position_model_sha256","alpha_source_sha256","friction_model_sha256")):
        assert acquisition.digest(path)==provenance[key],path
    position, inertia, friction = map(acquisition.load,paths)
    return (position,inertia["alpha"],friction["models"]["F1"]), paths


def motion_state(x, frames):
    """Trailing 25 ms velocity and two trailing 15 ms means for acceleration."""
    v = (x[frames]-x[frames-500])/.025
    a = (x[frames]-2*x[frames-300]+x[frames-600])/.015**2
    return v,a


def basis(x, v, history):
    """Causal states initialized from logged history at start of the approach."""
    features = np.zeros((len(x),len(FEATURES)))
    direction = history["direction"] or 0
    age = history["static_age_s"]
    slow = np.exp(-age/TAU["slow_stop"]) if age is not None else 0.
    arr = peak = 0.
    directions = np.empty(len(x),dtype=int)
    speed = np.abs(v)
    q = np.minimum(speed/2000,1)
    moving = q*q*(3-2*q)
    n = len(NODES)
    for i,(pos,s,ms) in enumerate(zip(x,speed,moving)):
        if s>500:
            direction = 1 if v[i]>0 else -1
            peak = max(peak,s)
        else:
            peak *= np.exp(-DT/TAU["peak_stop"])
        directions[i] = direction
        arr = evolve(arr,ms,TAU["arr_move"],TAU["arr_stop"])
        slow = evolve(slow,ms,TAU["slow_move"],TAU["slow_stop"])
        if direction==0 or not NODES[0]<=pos<=NODES[-1]:
            continue
        at = (pos - NODES[0])/1000
        node = min(int(at),n-2)
        frac = at-node
        side = int(direction<0)
        left = side*n+node
        features[i,left:left+2] = ms*np.array([1-frac,frac])
        hold = left+2*n
        features[i,hold:hold+2] = direction*(1-ms)*np.array([1-frac,frac])
        features[i,4*n+side] = ms*s/1000
        features[i,-3:] = (direction*(1-ms)*peak/1000,direction*arr,direction*slow)
    return features,directions


def evolve(value,moving,tau_move,tau_stop):
    charge = moving/tau_move
    rate = charge+(1-moving)/tau_stop
    end = charge/rate
    return end+(value-end)*np.exp(-DT*rate)


def one_trial(folder, slot, record, model):
    limits = record["metrics"]["event_frames"]
    start,arrival,last = (limits[key] for key in ("approach_after","approach_settled","hold_end"))
    assert limits["setup_hold_begin"]<=start-600
    watch = pd.read_csv(folder/"watch.csv",usecols=[
        "encoder_position_raw","current_feedback_raw","planner_position_watch","planner_velocity_watch"])
    x,feedback,plan_x,plan_v = watch.to_numpy(float).T
    plan_v *= 1/NATIVE_DT
    planned_distance = plan_x[arrival]-plan_x[start]
    integrated = np.trapezoid(plan_v[start:arrival+1],dx=NATIVE_DT)
    assert abs(integrated-planned_distance)<=10,(slot["id"],integrated,planned_distance)
    frames = np.arange(start,last+1,STEP)
    v,a = motion_state(x,frames)
    x,feedback,pv = x[frames],feedback[frames],plan_v[frames]
    age = (frames-arrival)*NATIVE_DT
    phase = np.where(age<0,"Loading",np.where(age<.2,"Arrival","Hold"))
    features,direction = basis(x,v,record["history"])
    pos,alpha,fric = model
    r0 = np.array([mechanism_current(pos,alpha,fric,x_encoder_pulse=p,v_pulse_s=s,a_pulse_s2=g,
                                      direction_memory=int(d))[0] if d else np.nan
                   for p,s,g,d in zip(x,v,a,direction)])
    position_ok = (10000<=x)&(x<=22000)
    speed_ok = np.abs(v)<=20000
    domain = position_ok&speed_ok&(direction!=0)
    assert np.array_equal(domain,np.isfinite(r0))
    # Exclude flagged terminal windows during fit/evaluation and retain status in the data.
    hold_quality = "holding_position_quality" in record["metrics"]["flags"]
    quality = (phase=="Loading") | (not hold_quality)
    valid = domain&quality
    target_core = 12000<=slot["target"]<=20000
    delay = np.r_[0,np.diff(np.abs(pv))]
    # Following a planned constant-velocity segment is observable at the current frame.
    # The first commanded speed drop above the quantization scale freezes the anchor.
    braking = delay < -25
    cruise = (np.abs(pv)>=1590)&(np.abs(delay)<=25)
    table = pd.DataFrame(dict(session=slot["session"],trial=slot["id"],group=slot["group"],
        slot_order=slot["order"],attempt=record["attempt"],launch_id=record["launch_id"],
        frame=frames,elapsed_s=(frames-start)*NATIVE_DT,arrival_age_s=age,phase=phase,
        target_pulse=slot["target"],nominal_mm_s=slot["speed"],planned_v_pulse_s=pv,
        x_pulse=x,v_pulse_s=v,a_pulse_s2=a,direction_memory=direction,
        history_source=record["history"]["source"],target_core=target_core,
        nominal_hold_s=slot["hold_ms"]/1000, position_ok=position_ok,speed_ok=speed_ok,
        domain_valid=domain, hold_quality_flag=hold_quality,valid=valid,current_raw=feedback,
        R0=r0,planned_cruise=cruise,planned_braking=braking))
    return table,features


def session_rows(session, protocol, spec, model):
    folder = V2/"manifest"/acquisition.ID/session
    plan = {t["id"]:t for t in spec["sessions"][session]}
    accepted, _ = acquisition.accepted_ledger(folder,set(plan),acquisition.digest(protocol))
    assert len(accepted)==len(plan)==58
    tables=[]
    for record in sorted(accepted.values(),key=lambda r:r["attempt"]):
        t = plan[record["trial_id"]]
        tables.append(one_trial(folder/"attempts"/record["attempt"],t,record,model))
    frames, arrays = zip(*tables)
    return pd.concat(frames,ignore_index=True),np.concatenate(arrays)


def fit(train,features):
    chosen = train.valid.to_numpy() & (train.arrival_age_s < train.nominal_hold_s)
    good = train.loc[chosen,["trial","phase"]].copy()
    phase_n = good.groupby(["trial","phase"]).phase.transform("size")
    row_weights = good.phase.map(WEIGHT).to_numpy()/phase_n.to_numpy()
    row_weights /= row_weights.sum()
    X = features[chosen]
    y = (train.current_raw-train.R0).to_numpy()[chosen]
    scale = np.maximum(np.sqrt(np.sum(row_weights[:,None]*X**2,axis=0)),.02)
    weighted = np.sqrt(row_weights)
    Z = (X/scale)*weighted[:,None]
    # Smooth each of the four spatial tables in raw coefficient space.
    smooth = np.zeros((4*(len(NODES)-2),len(FEATURES)))
    r = 0
    for off in range(0,4*len(NODES),len(NODES)):
        for node in range(len(NODES)-2):
            smooth[r,off+node:off+node+3] = (1,-2,1)
            r+=1
    left = np.vstack([Z,np.sqrt(RIDGE)*np.eye(Z.shape[1]),np.sqrt(CURVATURE)*smooth/scale])
    right = np.r_[y*weighted,np.zeros(Z.shape[1]+len(smooth))]
    theta = np.linalg.lstsq(left,right,rcond=None)[0]/scale
    return theta,scale,int(chosen.sum())


def predict(table, features, coefficients):
    out = table.copy()
    out["R1"] = out.R0 + features@coefficients
    out["anchor_bias"] = 0.0
    out["anchor_updated"] = False
    previous_launch = None
    for _,q in out.groupby("trial",sort=False):
        launch = q.launch_id.iloc[0]
        if launch!=previous_launch:
            anchor = CruiseAnchor(alpha=1-np.exp(-DT/TAU["anchor"]))
            previous_launch = launch
        anchor.begin_trial()
        bias,updates = [],[]
        for row in q.itertuples(index=False):
            prev = anchor.step(row.v_pulse_s,row.R1,row.current_raw,
                               cruise_allowed=row.planned_cruise and row.domain_valid,
                               braking=row.planned_braking,contact_risk=False)
            bias.append(prev)
            updates.append(anchor.bias_raw!=prev)
        out.loc[q.index,"anchor_bias"] = bias
        out.loc[q.index,"anchor_updated"] = updates
    out["R1_anchor"] = out.R1 + out.anchor_bias
    return out


def weighted_quantile(values, weights, q):
    order = np.argsort(values)
    return float(values[order[np.searchsorted(np.cumsum(weights[order]),q*weights.sum())]])


def masks(g):
    age = g.arrival_age_s
    yield "Loading",g.phase.eq("Loading")
    yield "Arrival_0-0.2s",g.phase.eq("Arrival")
    for label,end in (("Hold_core_0.2-2s",2),("Hold_core_0.2-4s",4)):
        yield label,g.target_core & g.nominal_hold_s.ge(end) & age.ge(.2) & age.lt(end)
    yield "Hold_extended_0.2-1s",~g.target_core & age.ge(.2) & age.lt(1)


def summaries(g):
    stages=[]
    trials=[]
    groups=[]
    for window,mask in masks(g):
        expected=g.loc[mask]
        valid=expected.loc[expected.valid]
        for family,q in [("all",expected),*expected.groupby("group")]:
            z=q.loc[q.valid]
            if z.empty:
                continue
            sizes=z.groupby("trial").trial.transform("size").to_numpy()
            weights=1/sizes
            for model in MODELS:
                e=(z.current_raw-z[model]).to_numpy()
                row=dict(window=window,group=family,model=model,expected_points=len(q),valid_points=len(z),
                         expected_trials=q.trial.nunique(),valid_trials=z.trial.nunique(),
                         rmse=float(np.sqrt(np.average(e**2,weights=weights))),
                         mae=float(np.average(abs(e),weights=weights)),
                         p95=weighted_quantile(abs(e),weights,.95),
                         bias=float(np.average(e,weights=weights)))
                (stages if family=="all" else groups).append(row)
        for trial,q in valid.groupby("trial"):
            for model in MODELS:
                e=(q.current_raw-q[model]).to_numpy()
                trials.append(dict(window=window,trial=trial,group=q.group.iloc[0],
                    target_pulse=q.target_pulse.iloc[0],nominal_mm_s=q.nominal_mm_s.iloc[0],
                    model=model,n=len(q),rmse=float(np.sqrt(np.mean(e**2))),bias=float(np.mean(e))))
    return [pd.DataFrame(rows) for rows in (stages,groups,trials)]


def main():
    out=HERE/"results"
    out.mkdir(exist_ok=True)
    protocol=V2/"manifest"/acquisition.ID/"protocol.json"
    spec=acquisition.load(protocol)
    model,paths=inputs()
    train,features=session_rows("S1",protocol,spec,model)
    theta,scale,n=fit(train,features)
    test,test_features=session_rows("S2",protocol,spec,model)
    result=predict(test,test_features,theta)
    train_summary, _, _ = summaries(predict(train,features,theta))
    train_summary.to_csv(out/"S1_in_sample.csv",index=False,encoding="utf-8-sig")
    summary,groups,trials=summaries(result)
    for name,frame in (("S2_summary",summary),("S2_by_group",groups),("S2_by_trial",trials)):
        frame.to_csv(out/(name+".csv"),index=False,encoding="utf-8-sig")
    result.to_csv(out/"S2_predictions_5ms.csv.gz",index=False)
    pd.DataFrame({"feature":FEATURES,"coefficient":theta,"train_scale":scale}).to_csv(out/"R1_coefficients.csv",index=False)
    details=dict(status="development_pilot",train="S1",test="S2",fit_rows=n,
                 protocol_sha256=acquisition.digest(protocol),
                 sources={f.name:acquisition.digest(f) for f in paths},
                 accepted_ledgers={s:acquisition.digest(protocol.parent/s/"accepted_trials.csv") for s in ("S1","S2")},
                 tau_s=TAU,phase_weights=WEIGHT,ridge=RIDGE,curvature=CURVATURE,nodes_pulse=NODES.tolist(),
                 fit_trials=int(train.trial.nunique()), test_trials=int(test.trial.nunique()),
                 anchors_per_launch={k:int(z.trial.nunique()) for k,z in
                   result.loc[result.anchor_updated==True].groupby("launch_id")})
    (out/"config.json").write_text(json.dumps(details,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(summary.to_string(index=False,float_format=lambda v:f"{v:.2f}"))
    print("fit_rows",n,"anchor_trial_count",result.loc[result.anchor_updated==True,"trial"].nunique(),
          "disabled hold",result.loc[result.hold_quality_flag,"trial"].nunique())


if __name__=="__main__":
    main()

