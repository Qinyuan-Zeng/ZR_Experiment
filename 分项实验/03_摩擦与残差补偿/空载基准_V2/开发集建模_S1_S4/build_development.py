"""V2.0 development. S1–S4 complete sessions; each validation launch starts with zero bias."""
from collections import Counter
from dataclasses import asdict, replace
from pathlib import Path
import json
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
V2 = HERE.parent
sys.path.insert(0,str(V2/"改进对照_S1_S3"))
import run_ablation as ab

old = ab.old
d = old.acquisition
SESSIONS = {"S1":58,"S2":58,"S3":57,"S4":57}
RELEASE = "development_only"
OUT = HERE/"results"
ORIGINAL = replace(ab.BASE,name="R1_original_025")
FUSED = replace(ab.BASE,name="R1_fused_025",estimator="fused")
DECAY = replace(FUSED,name="R1_fused_decay_025",history="peak_decay")
NO_ANCHOR = replace(DECAY,name="R1_fused_decay_off",tau=0)
MIXED = replace(DECAY,name="R1_fused_decay_mixed_025",intercept=True)
CANDIDATES = (ORIGINAL,FUSED,NO_ANCHOR,DECAY,MIXED)
MODELS = ("R0",*[c.name for c in CANDIDATES])


class Session(ab.Replay):
    """Reuse trial alignment and feature definitions with full-session provenance."""
    def __init__(self, name, protocol, spec, mechanism):
        plan = {t["id"]:t for t in spec["sessions"][name]}
        folder = protocol.parent/name
        accepted, rejected = d.accepted_ledger(folder,set(plan),d.digest(protocol))
        assert len(accepted)==len(plan)==SESSIONS[name] and set(plan)==set(accepted),name
        self.binding = d.load(folder/"session_binding.json")
        self.name = name
        self.path = protocol
        self.mechanism = mechanism
        self.histories, self.cache, self.inventory = [],{},[]
        tables, designs, estimates = [],[],[]
        for record in sorted(accepted.values(),key=lambda r:r["attempt"]):
            trial = plan[record["trial_id"]]
            attempt = folder/"attempts"/record["attempt"]
            assert self.binding["actual_session_id"]==record["actual_session_id"]
            table, features = old.one_trial(attempt,trial,record,mechanism)
            raw = pd.read_csv(attempt/"watch.csv",usecols=["encoder_position_raw","planner_position_watch",
                                                         "planner_velocity_watch"])
            x,px,pv = raw[["encoder_position_raw","planner_position_watch","planner_velocity_watch"]].to_numpy(float).T
            estimates.append(ab.state_estimates(x,px,pv/old.NATIVE_DT,table.frame.to_numpy(),
                                                 )["fused"])
            native = d.fields(attempt/"native.txt")
            clock = int(native["approach_after_tick"])
            table["card_tick_raw"] = (clock + table.frame-table.frame.iloc[0])%2**32
            table["actual_session_id"] = record["actual_session_id"]
            table["approach_direction"] = 1 if trial["target"]>trial["start"] else -1
            table["low_speed"] = trial.get("low_speed",np.nan)
            table["start_pulse"] = trial["start"]
            table["previous_direction"] = record["history"]["direction"]
            table["preceding_static_age_s"] = record["history"]["static_age_s"]
            tables.append(table)
            designs.append(features)
            self.histories.append(record["history"])
            self.inventory.append(dict(session=name,actual_session_id=record["actual_session_id"],
                trial=trial["id"],group=trial["group"],direction=table.approach_direction.iloc[0],
                target_pulse=trial["target"],nominal_mm_s=trial["speed"],low_speed=trial.get("low_speed"),
                hold_ms=trial["hold_ms"],attempt=attempt.name,launch_id=record["launch_id"],
                history_source=record["history"]["source"],quality_flags="|".join(record["metrics"]["flags"]),
                verdict_sha256=d.digest(attempt/"verdict.json"),watch_sha256=record["files"]["watch.csv"],
                original_frames=record["metrics"]["frames"]))
        self.table = pd.concat(tables,ignore_index=True)
        self.base = np.concatenate(designs)
        self.states = {"fused":tuple(np.concatenate(a) for a in zip(*estimates))}
        _,v,fused_mech = self.design(DECAY)
        self.table["fused_v_pulse_s"],self.table["fused_a_pulse_s2"] = self.states["fused"]
        self.table["R0_fused"] = fused_mech
        self.table["common_valid"] = self.table.valid & np.isfinite(fused_mech)
        self.table["fit_valid"] = self.table.common_valid & (self.table.arrival_age_s<self.table.nominal_hold_s)
        assert np.array_equal(v,self.table.fused_v_pulse_s)
        assert all(self.table.groupby("trial",sort=False).fit_valid.any())
        attempted = len(list((folder/"attempts").glob("*/binding.json")))
        self.audit = dict(session=name,accepted=len(accepted),not_accepted=attempted-len(accepted),
                          launch_count=self.table.launch_id.nunique(),created_at=self.binding["created_at"],
                          groups=dict(Counter(t["group"] for t in plan.values())),
                          acceptance_sha256=d.digest(folder/"accepted_trials.csv"),
                          quality_flags=dict(Counter(f for i in self.inventory for f in i["quality_flags"].split("|") if f)))
        self.stats = {}


def fit_stats(session, candidate):
    key = candidate.estimator,candidate.history
    if key in session.stats:
        return session.stats[key]
    rows = session.table
    keep = rows.fit_valid.to_numpy()
    z,_,mech = session.design(candidate)
    X = z[keep]
    y = rows.current_raw.to_numpy()[keep]-mech[keep]
    group = rows.loc[keep,["trial","phase"]]
    w = group.phase.map(old.WEIGHT).to_numpy()/group.groupby(["trial","phase"]).phase.transform("size").to_numpy()
    z = X*np.sqrt(w[:,None])
    assert np.isfinite(z).all() and np.isfinite(y).all()
    result = dict(gram=z.T@z,rhs=X.T@(w*y),sum_x=X.T@w,sum_y=np.dot(w,y),
                  mass=float(w.sum()),frames=len(w))
    session.stats[key] = result
    return result


def fit(sessions, candidate):
    stats = [fit_stats(s,candidate) for s in sessions]
    mass = sum(q["mass"] for q in stats)
    gram = sum(q["gram"] for q in stats)/mass
    rhs = sum(q["rhs"] for q in stats)/mass
    n = gram.shape[0]
    scale = np.maximum(np.sqrt(np.diag(gram)),.02)
    penalty = old.RIDGE*np.diag(scale**2)
    smooth = np.zeros((4*(len(old.NODES)-2),n))
    for i in range(smooth.shape[0]):
        block,offset = divmod(i,len(old.NODES)-2)
        j = block*len(old.NODES)+offset
        smooth[i,j:j+3] = (1,-2,1)
    gram = gram+penalty+old.CURVATURE*smooth.T@smooth
    if candidate.intercept:
        # Parameterize b as k independent constants and the negative of their sum.
        k = len(sessions)-1
        design = np.vstack((np.eye(k),-np.ones((1,k))))
        cross = np.column_stack([q["sum_x"] for q in stats])@design/mass
        weights = np.array([q["mass"] for q in stats])
        added = (design.T*weights)@design/mass
        gram = np.block([[gram,cross],[cross.T,added]])
        rhs = np.r_[rhs, np.array([q["sum_y"] for q in stats])@design/mass]
    solved = np.linalg.solve(gram,rhs)
    b = dict(zip([s.name for s in sessions],(design@solved[n:]).tolist())) if candidate.intercept else {}
    assert abs(sum(b.values()))<1e-8
    return dict(setting=asdict(candidate),fit_sessions=[s.name for s in sessions],
                fit_frames=sum(q["frames"] for q in stats),coefficient=solved[:n],
                offsets=b,features=old.FEATURES)


def predict(session, fitted):
    table = session.table.copy()
    table["R0"] = table.R0_fused
    for candidate in CANDIDATES:
        result,bias,update = ab.predict(session,candidate,fitted[candidate.name]["coefficient"])
        assert np.isfinite(result[table.common_valid]).all()
        table[candidate.name] = result
        table[candidate.name+"_bias"] = bias
        table[candidate.name+"_update"] = update
    return table


def windows(table):
    age = table.arrival_age_s
    common = table.target_core & table.nominal_hold_s.ge(4)
    yield "startup_0_50ms",table.phase.eq("Loading") & table.elapsed_s.lt(.05)
    yield "loading",table.phase.eq("Loading")
    yield "arrival_0_0.2",table.phase.eq("Arrival")
    yield "hold_core_0.2_2",common & age.ge(.2) & age.lt(2)
    yield "hold_core_0.2_4",common & age.ge(.2) & age.lt(4)
    yield "hold_core_0_4",common & age.ge(0) & age.lt(4)
    yield "hold_C1_2mms",common & age.ge(.2) & age.lt(2) & table.group.eq("C1") & table.low_speed.eq(2)
    yield "hold_extended_0.2_1",~table.target_core & age.ge(.2) & age.lt(1)


def evaluate(table, scope, slices):
    out = []
    for window,mask in windows(table):
        expected = table.loc[mask]
        for name,key,q in slices(expected):
            valid = q.loc[q.common_valid]
            for model in MODELS:
                group = dict(scope=scope,window=window,slice=name,level=key,model=model,
                             expected_trials=q.trial.nunique(),valid_trials=valid.trial.nunique(),
                             expected_points=len(q),valid_points=len(valid),
                             coverage=len(valid)/len(q)) if len(q) else None
                if group is None:
                    continue
                if len(valid):
                    group.update(ab.metric(valid,table[model].to_numpy()))
                else:
                    group.update(rmse=np.nan,mae=np.nan,p95=np.nan,bias=np.nan)
                out.append(group)
    return out


def all_slice(q):
    yield "all","all",q


def condition_slices(q):
    for field in ("group","target_pulse","nominal_mm_s","approach_direction"):
        for key,rows in q.groupby(field):
            yield field,key,rows


def trial_slice(q):
    for key,rows in q.groupby("trial"):
        yield "trial",key,rows


def save_fit(models):
    return {name:{**params,"coefficient":params["coefficient"].tolist()} for name,params in models.items()}


def main():
    OUT.mkdir(exist_ok=True)
    ab.test_causality()
    protocol=V2/"manifest"/d.ID/"protocol.json"
    spec=d.load(protocol)
    mech,paths=old.inputs()
    previous=V2/"改进对照_S1_S3"/"results"/"selection_before_S3.json"
    assert d.load(previous)["protocol_sha256"]==d.digest(protocol)
    config = dict(status=RELEASE,source_protocol=d.ID,protocol_sha256=d.digest(protocol),
                  source_rule_no_S5_D2_E=True,predeclared_candidates=[asdict(c) for c in CANDIDATES],
                  s3_previous_selection_sha256=d.digest(previous),script_sha256=d.digest(Path(__file__)),
                  code_inputs={str(p.relative_to(V2)):d.digest(p) for p in (Path(ab.__file__),Path(old.__file__),V2/"v2_inference.py")},
                  mechanism_sha256={p.name:d.digest(p) for p in paths},
                  training_trial_counts=SESSIONS,fit_phase_weight=old.WEIGHT,spatial_nodes_pulse=old.NODES.tolist(),
                  state_tau_s=old.TAU,ridge=old.RIDGE,spatial_curvature=old.CURVATURE,
                  estimator=dict(kind="planner_plus_encoder_innovation",gain=.5,velocity_window_ms=25,
                                 accel_window_ms=30,planning_velocity_delta_ms=5),
                  common_mask="original valid and finite fused mechanism; original quality/domain applied to every candidate")
    ab.dump(OUT/"development_config.json",config)
    replay = []
    for name in SESSIONS:
        s = Session(name,protocol,spec,mech)
        replay.append(s)
        print(name,s.audit,flush=True)
    inventory = pd.DataFrame(i for s in replay for i in s.inventory)
    assert inventory.groupby("group").size().to_dict()=={"A":70,"B":120,"C1":25,"C2":15}
    inventory.to_csv(OUT/"trial_inventory.csv",index=False,encoding="utf-8-sig")
    ab.dump(OUT/"session_audit.json",[s.audit for s in replay])
    predictions, folds, metrics = [],{},[]
    for held in reversed(replay):
        training=[s for s in replay if s is not held]
        fitted={c.name:fit(training,c) for c in CANDIDATES}
        folds[held.name]=save_fit(fitted)
        frame=predict(held,fitted)
        metrics.extend(evaluate(frame,f"held_{held.name}",all_slice))
        predictions.append(frame)
        print("Completed held-out session",held.name,flush=True)
    oof=pd.concat(predictions[::-1],ignore_index=True)
    ab.dump(OUT/"leave_session_out_coefficients.json",folds)
    metrics.extend(evaluate(oof,"all_held_out",all_slice))
    combined = pd.DataFrame(metrics)
    combined.to_csv(OUT/"validation_metrics.csv",index=False,encoding="utf-8-sig")
    pd.DataFrame(evaluate(oof,"all_held_out",condition_slices)).to_csv(OUT/"validation_subgroups.csv",index=False,encoding="utf-8-sig")
    pd.DataFrame(evaluate(oof,"all_held_out",trial_slice)).to_csv(OUT/"validation_by_trial.csv",index=False,encoding="utf-8-sig")
    small = ["session","trial","attempt","frame","phase","group","card_tick_raw","arrival_age_s",
             "elapsed_s","target_pulse","approach_direction","nominal_mm_s","low_speed","x_pulse",
             "v_pulse_s","fused_v_pulse_s","fused_a_pulse_s2","current_raw","common_valid"]
    bias_cols=[name for name in oof if name.endswith(("_bias","_update"))]
    oof[small+list(MODELS)+bias_cols].to_csv(OUT/"out_of_session_predictions_5ms.csv.gz",index=False)
    # Exercise the cached sufficient-statistic solver against the direct ridge fit.
    # The original fit uses the original mask, so set the source mask to the fixed common mask.
    s1 = replay[0]
    ref = s1.table.copy()
    ref["valid"] = ref.common_valid
    direct,_,_ = old.fit(ref,s1.base)
    np.testing.assert_allclose(direct,fit([s1],ORIGINAL)["coefficient"],rtol=2e-7,atol=2e-7)
    full={c.name:fit(replay,c) for c in CANDIDATES}
    ab.dump(OUT/"full_development_candidates.json",dict(status=RELEASE,models=save_fit(full)))
    base_cols=["actual_session_id","launch_id","start_pulse","nominal_hold_s","target_core",
               "preceding_static_age_s","previous_direction","history_source","a_pulse_s2",
               "position_ok","speed_ok","hold_quality_flag","domain_valid","valid","fit_valid"]
    samples=pd.concat([s.table[small+base_cols+["R0_fused"]] for s in replay],ignore_index=True)
    samples.insert(0,"row_id",np.arange(len(samples)))
    samples["residual_raw"]=samples.current_raw-samples.R0_fused
    samples.to_csv(OUT/"development_samples_5ms.csv.gz",index=False)
    matrix=np.concatenate([s.design(DECAY)[0] for s in replay])
    np.savez_compressed(OUT/"development_features.npz",features=matrix,row_id=samples.row_id.to_numpy(),
                        feature_names=np.array(old.FEATURES))
    ab.dump(OUT/"dataset_schema.json",dict(row_order="S1,S2,S3,S4; actual attempt chronology; frame ascending",
            raw_tick_column="card_tick_raw wraps 32 bits at 50 us",feature_matrix_join="row_id",
            label="residual_raw = current_raw - R0_fused",fit_mask="fit_valid",
            outputs="development only; not D1, blind or release",
            trials=len(inventory),sample_rows=len(samples),fit_rows=int(samples.fit_valid.sum()),
            total_raw_frames=int(inventory.original_frames.sum())))
    print(combined.loc[combined.scope.isin(("held_S4","all_held_out")) &
          combined.window.isin(("loading","arrival_0_0.2","hold_core_0.2_2","hold_C1_2mms")),
          ["scope","window","model","rmse","p95","bias","coverage"]].round(3).to_string(index=False),flush=True)
    print("Final fit only after validation. Dataset rows",len(samples),"fit rows",int(samples.fit_valid.sum()),flush=True)


if __name__=="__main__":
    main()

