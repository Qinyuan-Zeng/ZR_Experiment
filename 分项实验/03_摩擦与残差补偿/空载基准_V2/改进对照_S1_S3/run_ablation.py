"""Causal estimator, approach-history and cruise-anchor ablations. Read-only acquisition inputs."""
from dataclasses import asdict, dataclass, replace
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
V2 = HERE.parent
PILOT = V2/"试训_S1_S2"
sys.path.insert(0,str(PILOT))
import run_pilot as old
from v2_inference import CruiseAnchor, mechanism_current

DT = old.DT
EXTRA = ("terminal_speed","low_speed_duration")
OUT = HERE/"results"


@dataclass(frozen=True)
class Candidate:
    name: str
    estimator: str = "original"
    history: str = "original"
    tau: float = .25
    pooled: bool = False
    intercept: bool = False


BASE = Candidate("original")
UNANCHORED = replace(BASE,name="no_anchor",tau=0)
ESTIMATORS = [replace(BASE,name=key,estimator=key) for key in ("short10","planner","fused")]
HISTORY = [replace(BASE,name=key,history=key) for key in ("peak_decay","terminal_memory")]
ANCHORS = [UNANCHORED,replace(BASE,name="anchor_2s",tau=2),replace(BASE,name="anchor_5s",tau=5)]
POOL = [replace(BASE,name="pooled0",pooled=True),
        replace(BASE,name="pooled_b",pooled=True,intercept=True)]


def dump(path, obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf8")


def state_estimates(x, plan_x, pv, frame):
    v, a = old.motion_state(x,frame)
    short_v = (x[frame]-x[frame-200])/.010
    short_a = (x[frame]-2*x[frame-200]+x[frame-400])/.010**2
    now_pv = pv[frame]
    plan_a = (now_pv-pv[frame-100])/DT
    plan_v25, plan_a30 = old.motion_state(plan_x,frame)
    return {
        "short10":(short_v,short_a),
        "planner":(now_pv,plan_a),
        "fused":(now_pv+.5*(v-plan_v25),plan_a+.5*(a-plan_a30)),
    }


def history_variant(features, velocity, direction, kind):
    if kind=="original":
        return features
    z = features.copy()
    speed = np.abs(velocity)
    q = np.minimum(speed/2000,1)
    stop = 1-q*q*(3-2*q)
    if kind=="peak_decay":
        peak = 0.
        decay = np.exp(-DT/2)
        for i,value in enumerate(speed):
            peak = max(value,peak*decay)
            z[i,-3] = stop[i]*direction[i]*peak/1000
        return z
    if kind!="terminal_memory":
        raise ValueError(kind)
    memo = np.zeros((len(speed),2))
    end_speed = duration = 0.
    blend = 1-np.exp(-DT/.08)
    for i,value in enumerate(speed):
        if value>500:
            end_speed += blend*(value-end_speed)
            duration = min(2.,duration+DT) if value<=3000 else 0.
        memo[i] = (end_speed/1000,duration)
    return np.column_stack((z,memo*(stop*direction)[:,None]))


class Replay:
    def __init__(self, session, protocol, spec, mechanism, estimators):
        plan = {x["id"]:x for x in spec["sessions"][session]}
        folder = protocol.parent/session
        accepted, _ = old.acquisition.accepted_ledger(folder,set(plan),old.acquisition.digest(protocol))
        assert len(accepted)==len(plan)=={"S1":58,"S2":58,"S3":57}[session]
        assert set(accepted)==set(plan)
        self.estimators = estimators
        tables, original, states, histories = [],[],[],[]
        for rec in sorted(accepted.values(),key=lambda r:r["attempt"]):
            trial = plan[rec["trial_id"]]
            path = folder/"attempts"/rec["attempt"]
            data, features = old.one_trial(path,trial,rec,mechanism)
            data["low_speed"] = trial.get("low_speed",np.nan)
            data["approach_direction"] = 1 if trial["target"]>trial["start"] else -1
            tables.append(data)
            original.append(features)
            histories.append(rec["history"])
            if estimators:
                df = pd.read_csv(path/"watch.csv",usecols=[
                    "encoder_position_raw","planner_position_watch","planner_velocity_watch"])
                x,px,pv = df[["encoder_position_raw","planner_position_watch",
                             "planner_velocity_watch"]].to_numpy(float).T
                states.append(state_estimates(x,px,pv/old.NATIVE_DT,data.frame.to_numpy()))
        self.table = pd.concat(tables,ignore_index=True)
        self.path = protocol
        self.mechanism = mechanism
        self.base = np.concatenate(original)
        self.states = {k:tuple(np.concatenate([t[k][i] for t in states]) for i in (0,1))
                       for k in estimators}
        self.histories = histories
        self.cache = {}

    def design(self, candidate):
        key = candidate.estimator,candidate.history
        if key in self.cache:
            return self.cache[key]
        table = self.table
        if candidate.estimator=="original":
            velocity = table.v_pulse_s.to_numpy()
            direction = table.direction_memory.to_numpy()
            mech = table.R0.to_numpy()
            z = self.base
        else:
            velocity, acc = self.states[candidate.estimator]
            x = table.x_pulse.to_numpy()
            pieces = [old.basis(x[q.index],velocity[q.index],hist)
                      for (_,q),hist in zip(table.groupby("trial",sort=False),self.histories)]
            z = np.concatenate([f for f,_ in pieces])
            direction = np.concatenate([f for _,f in pieces])
            pos,alpha,friction = self.mechanism
            mech = np.array([mechanism_current(pos,alpha,friction,x_encoder_pulse=p,
                             v_pulse_s=v,a_pulse_s2=a,direction_memory=int(d))[0] if d else np.nan
                             for p,v,a,d in zip(x,velocity,acc,direction)])
        if candidate.history!="original":
            z = np.concatenate([history_variant(z[q.index],velocity[q.index],direction[q.index],candidate.history)
                                for _,q in table.groupby("trial",sort=False)])
        result = z,velocity,mech
        self.cache[key] = result
        return result


def fit(replays, candidate):
    tables, features, currents = [],[],[]
    for replay in replays:
        z,_,mech = replay.design(candidate)
        frame = replay.table
        keep = frame.valid.to_numpy() & np.isfinite(mech) & (frame.arrival_age_s<frame.nominal_hold_s)
        tables.append(frame.loc[keep,["session","trial","phase"]])
        features.append(z[keep])
        currents.append(frame.current_raw.to_numpy()[keep]-mech[keep])
    meta = pd.concat(tables,ignore_index=True)
    X = np.concatenate(features)
    if candidate.intercept:
        assert meta.session.nunique()==2
        X = np.column_stack((X,np.where(meta.session=="S1",1.,-1.)))
    y = np.concatenate(currents)
    n = meta.groupby(["trial","phase"]).phase.transform("size").to_numpy()
    w = meta.phase.map(old.WEIGHT).to_numpy()/n
    w /= w.sum()
    scale = np.maximum(np.sqrt(np.sum(w[:,None]*X**2,axis=0)),.02)
    ridge = np.eye(X.shape[1])
    if candidate.intercept:
        ridge[-1,-1] = 0
    smooth = []
    for k in range(4):
        for i in range(len(old.NODES)-2):
            row = np.zeros(X.shape[1])
            j = k*len(old.NODES)+i
            row[j:j+3] = (1,-2,1)
            smooth.append(row)
    M = np.vstack((X/scale*np.sqrt(w[:,None]),np.sqrt(old.RIDGE)*ridge,
                   np.sqrt(old.CURVATURE)*np.asarray(smooth)/scale))
    target = np.r_[y*np.sqrt(w),np.zeros(len(ridge)+len(smooth))]
    theta = np.linalg.lstsq(M,target,rcond=None)[0]/scale
    return theta,int(len(y))


def predict(replay, candidate, coefficient):
    z,v,mech = replay.design(candidate)
    # Training-only intercept never enters the held-out prediction.
    expected = mech + z@coefficient[:z.shape[1]]
    table = replay.table
    bias = np.zeros(len(table))
    updates = np.zeros(len(table),dtype=bool)
    if candidate.tau:
        previous_launch = None
        for _,group in table.groupby("trial",sort=False):
            launch = group.launch_id.iloc[0]
            if launch!=previous_launch:
                anchor = CruiseAnchor(alpha=1-np.exp(-DT/candidate.tau))
                previous_launch = launch
            anchor.begin_trial()
            for i in group.index:
                before = anchor.bias_raw
                bias[i] = anchor.step(v[i],expected[i],table.current_raw.iat[i],
                                      cruise_allowed=bool(table.planned_cruise.iat[i] and
                                                          table.domain_valid.iat[i] and np.isfinite(mech[i])),
                                      braking=bool(table.planned_braking.iat[i]),contact_risk=False)
                updates[i] = anchor.bias_raw!=before
    return expected+bias,bias,updates


def windows(table):
    age = table.arrival_age_s
    core = table.target_core & table.nominal_hold_s.ge(2) & age.ge(.2) & age.lt(2)
    return {
        "startup_0_50ms":table.phase.eq("Loading") & table.elapsed_s.lt(.05),
        "loading":table.phase.eq("Loading"),"arrival":table.phase.eq("Arrival"),
        "hold_core":core,"hold_C1":core & table.group.eq("C1"),
        "hold_C1_2mms":core & table.group.eq("C1") & table.low_speed.eq(2),
    }


def metric(subset, expected):
    e = (subset.current_raw-expected[subset.index]).to_numpy()
    weights = 1/subset.groupby("trial").trial.transform("size").to_numpy()
    return dict(rmse=float(np.sqrt(np.average(e*e,weights=weights))),
                mae=float(np.average(np.abs(e),weights=weights)),
                p95=old.weighted_quantile(abs(e),weights,.95),
                bias=float(np.average(e,weights=weights)))


def compare(replay, reference, runs):
    table = replay.table
    rows = []
    details = []
    for name,(prediction,_,_) in runs.items():
        for label,mask in windows(table).items():
            baseline_mask = mask & table.valid & np.isfinite(reference)
            subset = table.loc[baseline_mask & np.isfinite(prediction)]
            if subset.empty:
                continue
            cur,base = metric(subset,prediction),metric(subset,reference)
            rows.append(dict(model=name,window=label,expected_points=int(mask.sum()),base_valid=int(baseline_mask.sum()),
                common_points=len(subset),trials=subset.trial.nunique(),
                **cur,**{"reference_"+k:v for k,v in base.items()},
                delta_rmse=cur["rmse"]-base["rmse"]))
            for trial,q in subset.groupby("trial"):
                details.append(dict(model=name,window=label,trial=trial,group=q.group.iloc[0],
                    target=q.target_pulse.iloc[0],direction=int(q.approach_direction.iloc[0]),
                    low_speed=q.low_speed.iloc[0],points=len(q),
                    **metric(q,prediction),reference_rmse=metric(q,reference)["rmse"]))
    return pd.DataFrame(rows),pd.DataFrame(details)


def select(development):
    def family(models,objective,min_gain,guard):
        permitted = []
        guards = guard if objective=="hold_core" else {"loading":.5,"arrival":1.,"hold_core":.5}
        for c in models:
            q = development.loc[development.model.eq(c.name)].set_index("window")
            sub = q.loc[objective]
            improvement = -sub.delta_rmse
            if (improvement >= min_gain*sub.reference_rmse
                    and all(q.loc[k,"delta_rmse"]<=limit for k,limit in guards.items())
                    and all(q.loc[k,"common_points"]>=.9*q.loc[k,"base_valid"] for k in (*guards,objective))
                    and (objective!="hold_core" or abs(q.loc["loading","bias"])<=2)):
                permitted.append((sub.delta_rmse,c.name,c))
        return min(permitted)[-1] if permitted else BASE
    est = family(ESTIMATORS,"startup_0_50ms",.05,{})
    hist = family(HISTORY,"hold_C1_2mms",.10,{})
    anchor = family(ANCHORS,"hold_core",.02,{"loading":.5,"arrival":1.})
    return est,hist,anchor


def save_model(candidate, coefficient, n):
    names = old.FEATURES+list(EXTRA if candidate.history=="terminal_memory" else ())
    if candidate.intercept:
        names += ["session_contrast_S1_positive_S2_negative"]
    assert len(names)==len(coefficient)
    return dict(candidate=asdict(candidate),fit_frames=n,
                coefficients=dict(zip(names,coefficient.tolist())))


def test_causality():
    x = np.round(np.linspace(10000,12000,1800))
    px = np.linspace(10000,12000,1800)
    pv = np.full(len(x),22000.)
    frame = np.arange(600,1700,100)
    a = state_estimates(x,px,pv,frame)
    x[1051:] += 13
    px[1051:] -= 14
    pv[1051:] += 500
    b = state_estimates(x,px,pv,frame)
    for key in a:
        for first,second in zip(a[key],b[key]):
            assert np.array_equal(first[frame<=1050],second[frame<=1050])
    v = np.r_[np.linspace(0,18000,10),np.full(45,2000.),np.zeros(50)]
    z = np.zeros((len(v),len(old.FEATURES)))
    for mode in ("peak_decay","terminal_memory"):
        before = history_variant(z,v,np.ones(len(v)),mode)
        changed = v.copy()
        changed[45:] += 26000
        after = history_variant(z,changed,np.ones(len(v)),mode)
        assert np.array_equal(before[:45],after[:45])
    print("Estimator and history future-input perturbation tests passed.",flush=True)


def main():
    OUT.mkdir(exist_ok=True)
    test_causality()
    protocol = V2/"manifest"/old.acquisition.ID/"protocol.json"
    spec = old.acquisition.load(protocol)
    mech,paths = old.inputs()
    fit_set = Replay("S1",protocol,spec,mech,{x.estimator for x in ESTIMATORS})
    development = Replay("S2",protocol,spec,mech,{x.estimator for x in ESTIMATORS})
    original = pd.read_csv(PILOT/"results/R1_coefficients.csv").coefficient.to_numpy()
    coefficient,n = fit([fit_set],BASE)
    np.testing.assert_allclose(coefficient,original,rtol=1e-8,atol=1e-8)
    finished = {}
    dev_runs = {}
    for c in (BASE,*ESTIMATORS,*HISTORY,*ANCHORS):
        theta,count = ((coefficient,n) if c.estimator==c.history=="original" else fit([fit_set],c))
        finished[c.name] = (c,theta,count)
        dev_runs[c.name] = predict(development,c,theta)
    stored = pd.read_csv(PILOT/"results/S2_predictions_5ms.csv.gz")
    np.testing.assert_allclose(dev_runs[BASE.name][0],stored.R1_anchor,rtol=1e-9,atol=1e-9,equal_nan=True)
    dev_summary, _ = compare(development,dev_runs[BASE.name][0],dev_runs)
    finalists = select(dev_summary)
    combined = Candidate("combined_S2_selected",estimator=finalists[0].estimator,
                         history=finalists[1].history,tau=finalists[2].tau)
    heldout_candidates = [BASE,UNANCHORED,*[c for c in finalists if c not in (BASE,UNANCHORED)],*POOL]
    if combined.estimator!="original" and combined.history!="original" or (
            combined.tau!=.25 and (combined.estimator!="original" or combined.history!="original")):
        theta,count = fit([fit_set],combined)
        finished[combined.name] = (combined,theta,count)
        heldout_candidates.append(combined)
        dev_runs[combined.name] = predict(development,combined,theta)
    dev_summary,dev_trials = compare(development,dev_runs[BASE.name][0],dev_runs)
    dev_summary.to_csv(OUT/"S2_candidate_metrics.csv",index=False,encoding="utf-8-sig")
    dev_trials.to_csv(OUT/"S2_candidate_by_trial.csv",index=False,encoding="utf-8-sig")
    for c in POOL:
        theta,count = fit([fit_set,development],c)
        finished[c.name] = (c,theta,count)
    # Seal the decisions and the actual coefficient vectors before reading S3 trial files.
    decision_file = OUT/"selection_before_S3.json"
    if decision_file.exists():
        prior = json.loads(decision_file.read_text(encoding="utf8"))
        assert [c.name for c in finalists]==prior["selected_by_family"]
        assert [c.name for c in heldout_candidates]==prior["tested_on_S3"]
    dump(decision_file,dict(
        status="development_only",development="S2",fit="S1 unless pooled0 or pooled_b",
        validation="S3, whole session, no choice based on this session",
        base_sha256=old.acquisition.digest(PILOT/"results/R1_coefficients.csv"),
        protocol_sha256=old.acquisition.digest(protocol),
        script_sha256=old.acquisition.digest(Path(__file__)),
        frozen_inputs={p.name:old.acquisition.digest(p) for p in paths},
        selected_by_family=[c.name for c in finalists],
        tested_on_S3=[c.name for c in heldout_candidates],
        thresholds=dict(startup_min_rel=.05,low_speed_C1_min_rel=.10,anchor_hold_min_rel=.02,
                        other_loading_max_delta_raw=.5,other_arrival_max_delta_raw=1.,
                        other_hold_max_delta_raw=.5,anchor_loading_bias_max_abs_raw=2.,common_min_fraction=.9),
        models={k:save_model(*result) for k,result in finished.items()}))
    print("S2 candidates chosen before S3:",[c.name for c in finalists],flush=True)
    print(dev_summary.loc[dev_summary.window.isin(("startup_0_50ms","loading","hold_core","hold_C1_2mms")),
          ["model","window","common_points","trials","rmse","delta_rmse"]].round(3).to_string(index=False),flush=True)
    validation = Replay("S3",protocol,spec,mech,{c.estimator for c in heldout_candidates}-{"original"})
    validated = {c.name:predict(validation,c,finished[c.name][1]) for c in heldout_candidates}
    val_summary,val_trials = compare(validation,validated[BASE.name][0],validated)
    val_summary.to_csv(OUT/"S3_fixed_metrics.csv",index=False,encoding="utf-8-sig")
    val_trials.to_csv(OUT/"S3_fixed_by_trial.csv",index=False,encoding="utf-8-sig")
    evidence = validation.table[["session","trial","attempt","frame","elapsed_s","arrival_age_s",
                                 "phase","group","x_pulse","v_pulse_s","current_raw","valid"]].copy()
    for name,(prediction,bias,update) in validated.items():
        evidence[name]=prediction
        evidence[name+"_bias"]=bias
        evidence[name+"_anchor_update"]=update
    evidence.to_csv(OUT/"S3_predictions_5ms.csv.gz",index=False)
    print("S3 fixed validation")
    print(val_summary[["model","window","common_points","trials","rmse","bias","delta_rmse"]].round(3).to_string(index=False))


if __name__=="__main__":
    main()

