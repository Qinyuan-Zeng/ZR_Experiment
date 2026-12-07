"""Offline V2 encoder-only residual MLP. Train and freeze before opening test tables."""
import argparse
from pathlib import Path
import sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
V2 = HERE.parent
PREFREEZE = V2 / "冻结前定型_Z-V2-DEV"
sys.path.insert(0, str(PREFREEZE))
import prefreeze_replay as replay
from evaluate_blind_once import MODEL
import blind_capture

d, iv = replay.d, replay.iv
DEV = V2 / "开发集建模_S1_S4/results/development_samples_5ms.csv.gz"
S5 = PREFREEZE / "results/S5_full_replay.csv.gz"
BLIND_DIR = V2 / "results/Z-V2-BLIND-01"
BLIND = BLIND_DIR / "predictions_5ms.csv.gz"
DEV_PROTOCOL = V2 / "manifest/Z-V2-DEV-01/protocol.json"
BLIND_PROTOCOL = V2 / "manifest/Z-V2-BLIND-01/protocol.json"
OUTPUT = HERE / "results"
ARTIFACT = "mlp_frozen_model.npz"
CONFIG = "training_config.json"
SEEDS = (42, 43, 44)
FEATURES = ("position_pulse", "velocity_pulse_s", "speed_pulse_s", "acceleration_pulse_s2",
            "direction_memory", "smooth_moving", "log1p_causal_hold_s", "peak_speed_pulse_s")
DIRECTION_THRESHOLD = 500.0
MAX_EPOCHS, PATIENCE, BATCH = 80, 10, 512
LR, L2 = 1e-3, 1e-4
TO_A, N_PER_A = 0.0012, 4.87
WINDOWS = ("Startup", "Loading", "Arrival", "Hold")
METHODS = ("R0_encoder", "R0_encoder_plus_MLP", "V2_frozen")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def validate_grid(table):
    require(not table.duplicated(["trial", "frame"]).any(), "Duplicate trial/frame keys")
    for trial, q in table.groupby("trial", sort=False):
        require(q.session.nunique() == q.attempt.nunique() == q.actual_session_id.nunique() == 1, trial)
        require(q.elapsed_s.iloc[0] == 0 and q.frame.diff().dropna().eq(100).all(), f"Invalid grid: {trial}")


def sealed_package():
    digest = blind_capture.verify_seal()
    require(digest == "0b222aabb847e384e6cb6eb0253cda73889dce1b1e12ec553c3185b6998c8587",
            "Unexpected frozen package")
    seal = d.load(blind_capture.SEAL)
    root = V2.parents[1]
    require(digest and seal["files"].get(MODEL.relative_to(root).as_posix()) == d.digest(MODEL),
            "Model not tied to seal")
    model = d.load(MODEL)
    require(model["id"] == "Z-V2-MODEL-01" and model["candidate"] == "C0_base_clamped", "Unexpected model")
    return model, digest


def encoder_state(x):
    """Uniform 5 ms grid. Samples before the first frame use the observed x[0]."""
    require(len(x) > 0 and np.isfinite(x).all(), "Invalid encoder sequence")
    i = np.arange(len(x))
    v = (x - x[np.maximum(0, i-5)]) / (5*iv.DT)
    a = (x - 2*x[np.maximum(0, i-3)] + x[np.maximum(0, i-6)]) / (3*iv.DT)**2
    return v, a


def trial_features(x, v, a, previous_direction):
    """All values at row i are available at or before row i, with a trial-local reset."""
    require(previous_direction in (-1, 0, 1), "Invalid preceding direction")
    x, v = np.clip(x, iv.LO, iv.HI), np.clip(v, -iv.VMAX, iv.VMAX)
    speed = np.abs(v)
    z = np.empty((len(x), len(FEATURES)))
    direction, stop_ticks = previous_direction, 0
    peak = 0.
    for i, (pos, vel, s, acc) in enumerate(zip(x, v, speed, a, strict=True)):
        if s > DIRECTION_THRESHOLD:
            direction = 1 if vel > 0 else -1
            stop_ticks = 0
        else:
            stop_ticks += 1
        age = stop_ticks*iv.DT
        peak = max(peak, s)
        z[i] = (pos, vel, s, acc, direction or 1, iv.blend(s), np.log1p(age), peak)
    require(np.isfinite(z).all(), "Nonfinite encoder feature")
    return z


def features_for_table(table, mechanism, history):
    z = np.empty((len(table), len(FEATURES)))
    strict_speed = np.empty(len(table), dtype=bool)
    for trial, q in table.groupby("trial", sort=False):
        i = q.index.to_numpy()
        x = q.x_pulse.to_numpy()
        velocity, acceleration = encoder_state(x)
        z[i] = trial_features(x, velocity, acceleration, history[trial])
        strict_speed[i] = np.abs(velocity) <= iv.VMAX
    pure = np.fromiter((iv.mechanism(mechanism, x, v, a, int(direction))
                        for x, v, _, a, direction, *_ in z), dtype=float, count=len(z))
    require(np.isfinite(pure).all(), "Nonfinite frozen mechanism result")
    return z, pure, strict_speed


def manifest_inputs(protocol, sessions, table):
    """Match replay data to the actual accepted attempt of each complete trial."""
    trial_inputs, audits = {}, {}
    plan = d.load(protocol)["sessions"]
    for session in sessions:
        q = table[table.session.eq(session)]
        folder, binding, _, accepted = replay.load_sessions_manifest(protocol, session, len(plan[session]))
        require(set(q.trial) == set(accepted), f"Incomplete replay: {session}")
        require(q.actual_session_id.eq(binding["actual_session_id"]).all(), f"Session mismatch: {session}")
        audits[session] = dict(actual_session_id=binding["actual_session_id"], trials=len(accepted),
                               accepted_sha256=d.digest(folder / "accepted_trials.csv"))
        for trial, row in q.groupby("trial", sort=False):
            rec = accepted[trial]
            path = folder / "attempts" / rec["attempt"]
            frames = rec["metrics"]["event_frames"]
            require(row.attempt.eq(rec["attempt"]).all() and row.launch_id.eq(rec["launch_id"]).all(), trial)
            require(np.array_equal(row.frame, np.arange(frames["approach_after"], frames["hold_end"]+1, 100)),
                    f"Evaluation grid differs from accepted events: {trial}")
            trial_inputs[trial] = (path, rec)
    return trial_inputs, audits


def development(mechanism):
    table = pd.read_csv(DEV)
    sessions = ("S1","S2","S3","S4")
    require(set(table.session) == set(sessions) and table.trial.nunique() == 230, "Expected 230 S1–S4 trials")
    validate_grid(table)
    trial_inputs, audits = manifest_inputs(DEV_PROTOCOL, sessions, table)
    history = {trial:rec["history"]["direction"] for trial, (_,rec) in trial_inputs.items()}
    for trial,q in table.groupby("trial", sort=False):
        require(q.previous_direction.fillna(0).eq(history[trial] or 0).all(), f"History mismatch: {trial}")
    z, pure, _ = features_for_table(table, mechanism, history)
    target = table.current_raw.to_numpy() - pure
    require(np.isfinite(target).all() and table.fit_valid.dtype == bool, "Invalid development labels or mask")
    valid = table.fit_valid.to_numpy()
    require(table.loc[valid,"trial"].nunique() == 230, "A development trial has no eligible sample")
    return table, z, target, valid, audits


def evaluate_inputs(mechanism):
    audit_path = BLIND_DIR / "closeout_selfcheck.json"
    if audit_path.exists():
        expected = d.load(audit_path)["formal_outputs_sha256"][BLIND.name]
        require(d.digest(BLIND) == expected, "Official blind prediction bytes changed")
    s5, blind = pd.read_csv(S5), pd.read_csv(BLIND)
    require(set(s5.session) == {"S5"} and s5.trial.nunique() == 40, "Unexpected S5")
    require(set(blind.session) == {"B1","B2"}, "Unexpected blind sessions")
    counts = blind.groupby("group").trial.nunique().to_dict()
    require(counts == {"D2":40,"E":50}, "Incomplete blind protocol")
    trial_s5, audit_s5 = manifest_inputs(DEV_PROTOCOL, ("S5",), s5)
    trial_blind, audit_blind = manifest_inputs(BLIND_PROTOCOL, ("B1","B2"), blind)
    e_pos = blind.group.eq("E") & blind.direction.eq(1)
    blind = blind.loc[blind.group.eq("D2") | e_pos].copy()
    require(blind.loc[blind.group.eq("E"),"trial"].nunique() == 37, "Expected 37 forward E trials")
    table = pd.concat([s5,blind], ignore_index=True)
    validate_grid(table)
    history = {}
    all_trials = {**trial_s5, **trial_blind}
    for trial, q in table.groupby("trial", sort=False):
        path, rec = all_trials[trial]
        watch = pd.read_csv(path/"watch.csv", usecols=["encoder_position_raw","current_feedback_raw"])
        x, f = watch.encoder_position_raw.to_numpy(float), q.frame.to_numpy(int)
        require(np.array_equal(x[f], q.x_pulse) and np.array_equal(watch.current_feedback_raw.to_numpy()[f], q.current_raw),
                f"Replay/native mismatch: {trial}")
        history[trial] = rec["history"]["direction"]
    z, pure, table["encoder_speed_strict"] = features_for_table(table, mechanism, history)
    return table, z, pure, {**audit_s5, **audit_blind}


def scaling(z, y):
    x_mean, x_std = z.mean(axis=0), z.std(axis=0)
    x_std[x_std < 1e-12] = 1.
    return x_mean, x_std, float(y.mean()), max(float(y.std()), 1e-12)


def forward(z, params):
    w1, b1, w2, b2, w3, b3 = params
    h1 = np.tanh(z @ w1 + b1)
    h2 = np.tanh(h1 @ w2 + b2)
    return h1, h2, (h2 @ w3 + b3)[:,0]


def gradients(z, target, params, weight):
    h1,h2,p = forward(z,params)
    g3 = ((2/len(z))*weight*(p-target))[:,None]
    g2 = (g3 @ params[4].T)*(1-h2**2)
    g1 = (g2 @ params[2].T)*(1-h1**2)
    return (z.T @ g1 + L2*params[0], g1.sum(axis=0),
            h1.T @ g2 + L2*params[2], g2.sum(axis=0),
            h2.T @ g3 + L2*params[4], g3.sum(axis=0))


def phase_weights(table):
    """Equal mass per phase and per contributing trial within each phase."""
    require(set(table.phase) == {"Loading","Arrival","Hold"}, "Expected all three phases in fit split")
    per_trial = table.groupby(["phase","trial"]).trial.transform("size")
    trials = table.groupby("phase").trial.transform("nunique")
    weights = (1/(per_trial*trials)).to_numpy()
    return weights / weights.mean()


def phase_mass(table, weight):
    return {str(phase): float(total/weight.sum())
            for phase,total in pd.Series(weight).groupby(table.phase.to_numpy()).sum().items()}


def fit(z, y, weight, seed, limit, validation=None):
    rng = np.random.default_rng(seed)
    params = []
    for fan_in, fan_out in ((8,64),(64,32),(32,1)):
        span = np.sqrt(6/(fan_in+fan_out))
        params.extend([rng.uniform(-span,span,(fan_in,fan_out)),np.zeros(fan_out)])
    mu, sigma, ym, ys = scaling(z,y)
    zn, yn = (z-mu)/sigma,(y-ym)/ys
    if validation is not None:
        vz, vy, v_weight = validation
        vz = (vz-mu)/sigma
    m, v = [[np.zeros_like(p) for p in params] for _ in range(2)]
    best, epoch_best, step, log = np.inf, 0, 0, []
    for epoch in range(1, limit+1):
        shuffled = rng.permutation(len(zn))
        for start in range(0,len(zn),BATCH):
            i = shuffled[start:start+BATCH]
            step += 1
            for j,g in enumerate(gradients(zn[i],yn[i],params,weight[i])):
                m[j] = .9*m[j]+.1*g
                v[j] = .999*v[j]+.001*g*g
                params[j] -= LR*(m[j]/(1-.9**step))/(np.sqrt(v[j]/(1-.999**step))+1e-8)
        if validation is not None:
            err = forward(vz,params)[2]*ys+ym-vy
            value = float(np.sqrt(np.average(err**2, weights=v_weight)))
            require(np.isfinite(value), "Nonfinite early stopping metric")
            log.append(dict(seed=seed,epoch=epoch,S4_phase_trial_equal_rmse_raw=value))
            if value < best:
                best, epoch_best = value, epoch
            if epoch-epoch_best >= PATIENCE:
                break
    if validation is not None:
        return epoch_best,best,log
    return dict(x_mean=mu,x_std=sigma,y_mean=np.array(ym),y_std=np.array(ys),
                **{f"p{j}":p for j,p in enumerate(params)})


def predict_residual(z, model):
    return forward((z-model["x_mean"])/model["x_std"], [model[f"p{j}"] for j in range(6)])[2] * model["y_std"] + model["y_mean"]


def train():
    path = OUTPUT / "frozen_baseline"
    require(not path.exists(), f"Existing freeze: {path}")
    model, seal_sha = sealed_package()
    table,z,y,valid,audits = development(model["mechanism"])
    tune = valid & table.session.ne("S4").to_numpy()
    hold = valid & table.session.eq("S4").to_numpy()
    tune_weight, hold_weight, final_weight = (phase_weights(table.loc[mask]) for mask in (tune,hold,valid))
    ranking, history, frozen = [], [], {}
    for seed in SEEDS:
        epoch, value, log = fit(z[tune],y[tune],tune_weight,seed,MAX_EPOCHS,(z[hold],y[hold],hold_weight))
        ranking.append((value,seed,epoch))
        history.extend(log)
        print(f"Seed {seed}: epoch {epoch}, S4 RMSE {value:.3f} raw", flush=True)
    representative = sorted(ranking)[1][1]
    for _,seed,epoch in ranking:
        frozen.update({f"s{seed}_{key}":value for key,value in fit(z[valid],y[valid],final_weight,seed,epoch).items()})
    path.mkdir(parents=True, exist_ok=False)
    np.savez_compressed(path/ARTIFACT, **frozen, selected_seed=np.array(representative), features=np.array(FEATURES))
    pd.DataFrame(history).to_csv(path/"S4_early_stopping.csv",index=False)
    d.save(path/CONFIG, dict(model_id="V2-MLP-BASELINE-v2", seal_sha256=seal_sha, train_trials=230,
           source_sha256=d.digest(DEV), protocol_sha256=d.digest(DEV_PROTOCOL), script_sha256=d.digest(Path(__file__)),
           sealed_model_sha256=d.digest(MODEL), model_sha256=d.digest(path/ARTIFACT), development_sessions=audits,
           features=list(FEATURES), architecture=[8,64,32,1], activation="tanh", optimizer="Adam",
           training_loss="phase/trial balanced MSE on standardized residual + L2/2 on weights only",
           phase_weighting="Loading, Arrival, Hold equal mass; equal trial mass within each phase",
           phase_mass={"S1_S3":phase_mass(table.loc[tune],tune_weight),
                       "S4":phase_mass(table.loc[hold],hold_weight),
                       "S1_S4":phase_mass(table.loc[valid],final_weight)},
           encoder_states="5 ms grid; x0 padding; v 25 ms backward and a 15 ms spaced backward second difference",
           stop_feature="consecutive <=500 pulse/s bins times 5 ms from first row; >500 resets",
           training_mask="fit_valid", early_stopping="minimum S4 phase/trial balanced RMSE over fit_valid, earliest tie",
           s4_results=[dict(seed=s,epoch=e,rmse_raw=v) for v,s,e in ranking], selected_seed=representative,
           seed_rule="middle S4 RMSE among three seeds; ascending seed breaks equal-RMSE ties",
           lr=LR,batch=BATCH,l2=L2,patience=PATIENCE,max_epochs=MAX_EPOCHS,numpy=np.__version__,
           label="current_raw - R0_encoder", development_open_rows=int(tune.sum()),
           validation_rows=int(hold.sum()), final_train_rows=int(valid.sum())))
    print(f"Frozen baseline: {path}",flush=True)


def metrics(table, predictions, representative):
    scopes = {"S5":table.session.eq("S5"),"D2":table.group.eq("D2"),"E_forward":table.group.eq("E")}
    rows = []
    for scope, subset in scopes.items():
        for method, values in predictions.items():
            require(np.isfinite(values).all(), f"Nonfinite prediction: {method}")
            for score in replay.score(table,values,subset):
                if score["window"] not in WINDOWS:
                    continue
                row = dict(scope=scope, method=method, selected_seed=representative if method==METHODS[1] else None)
                for key,value in score.items():
                    if key in ("rmse","mae","p95","bias"):
                        row.update({f"{key}_raw":value, f"{key}_A":value*TO_A if value is not None else None,
                                    f"{key}_N_equiv":value*TO_A*N_PER_A if value is not None else None})
                    else:
                        row[key] = value
                rows.append(row)
    result = pd.DataFrame(rows)
    primary = result[result["mode"].eq("A")]
    require(primary.coverage.eq(1).all() and primary.points.eq(primary.expected).all(), "Incomplete A coverage")
    same = result.groupby(["scope","mode","window"])[["points","trials","expected"]].nunique()
    require(same.eq(1).all().all(), "Methods received mismatched scoring points")
    return result


def evaluate():
    source, target = OUTPUT/"frozen_baseline", OUTPUT/"evaluation"
    require(not target.exists(), f"Existing comparison output: {target}")
    config = d.load(source/CONFIG)
    require(config["model_sha256"]==d.digest(source/ARTIFACT) and config["script_sha256"]==d.digest(Path(__file__)),
            "Baseline weights/configuration or scoring implementation changed")
    model, seal_sha = sealed_package()
    require(config["seal_sha256"]==seal_sha and config["sealed_model_sha256"]==d.digest(MODEL), "Freeze mismatch")
    representative = config["selected_seed"]
    table,z,pure,audits = evaluate_inputs(model["mechanism"])
    with np.load(source/ARTIFACT,allow_pickle=False) as archive:
        require(int(archive["selected_seed"])==representative and tuple(archive["features"])==FEATURES,
                "Wrong model archive")
        seed_estimates = {}
        for seed in SEEDS:
            prefix = f"s{seed}_"
            params = {key[len(prefix):]:archive[key] for key in archive.files if key.startswith(prefix)}
            seed_estimates[seed] = pure+predict_residual(z,params)
    comparisons = dict(zip(METHODS,(pure,seed_estimates[representative],table.I0_hat.to_numpy()),strict=True))
    summary = metrics(table,comparisons,representative)
    seed_table = metrics(table,{f"MLP_seed_{s}":p for s,p in seed_estimates.items()},representative)
    q = table.copy()
    for key,values in comparisons.items():
        q[key] = values
        q[f"error_{key}_raw"] = q.current_raw-values
    selections = [("S5",q.session.eq("S5")),("D2",q.group.eq("D2")),
                  ("E_single_forward_16000",q.group.eq("E") & q.subset.eq("single") & q.target_pulse.eq(16000)),
                  ("E_dual_forward_17500_to_3000",q.group.eq("E") & q.subset.eq("dual") &
                   q.commanded_speed.eq(17.5) & q.low_speed.eq(3))]
    waves = []
    for label,mask in selections:
        trial = q.loc[mask,"trial"].iloc[0]
        waves.append(q.loc[q.trial.eq(trial)].assign(plot_case=label))
    target.mkdir(parents=True,exist_ok=False)
    summary.to_csv(target/"mlp_comparison_metrics.csv",index=False)
    seed_table.to_csv(target/"mlp_seed_metrics.csv",index=False)
    pd.concat(waves,ignore_index=True).to_csv(target/"mlp_rep_waveforms.csv",index=False)
    q.to_csv(target/"mlp_point_predictions_5ms.csv.gz",index=False)
    d.save(target/"comparison_provenance.json", dict(baseline_model_sha256=config["model_sha256"],
           training_config_sha256=d.digest(source/CONFIG), seal_sha256=seal_sha,
           archived_predictions_sha256={p.name:d.digest(p) for p in (S5,BLIND)}, sessions=audits,
           nominal_trials=dict(S5=40,D2=40,E_forward=37), raw_to_A=TO_A, N_per_A=N_PER_A,
           main_mode="A", additional_mode="shared archived V2 strict mask B",
           S5_role="cross-day development comparison; used historically for V2 candidate selection",
           blind_role="retrospective comparison of frozen artifacts on previously released blind data",
           wave_trials={name:q.loc[mask,"trial"].iloc[0] for name,mask in selections}))
    print(f"Comparison saved: {target}",flush=True)


def check():
    # A suffix change must never alter prefix features or encoder differences.
    pos = np.linspace(12000,12100,8)
    speed = np.array([0.,1000.,2000.,0.,0.,-600.,0.,0.])
    acc = np.zeros(8)
    z = trial_features(pos,speed,acc,1)
    np.testing.assert_array_equal(z[:5],trial_features(pos[:5],speed[:5],acc[:5],1))
    np.testing.assert_allclose(z[:,6], np.log1p(iv.DT*np.array([1,0,0,1,2,0,1,2])))
    require(z[6,7]==2000 and z[5,4]==-1, "Causal feature regression failed")
    v, a = encoder_state(pos)
    np.testing.assert_array_equal(v[:5], encoder_state(pos[:5])[0])
    np.testing.assert_array_equal(a[:5], encoder_state(pos[:5])[1])
    require(v[0]==a[0]==0 and np.isclose(v[5],(pos[5]-pos[0])/.025), "5 ms padding mismatch")
    fixture = pd.DataFrame(dict(phase=["Loading","Loading","Loading","Arrival","Hold"],
                                trial=["X","X","Y","X","Y"]))
    weight = phase_weights(fixture)
    np.testing.assert_allclose(list(phase_mass(fixture,weight).values()), [1/3]*3)
    np.testing.assert_allclose([sum(weight[:2]),weight[2]], [5/6,5/6])
    # Verify backpropagation against a finite difference, then exercise final fitting.
    rng = np.random.default_rng(11)
    x,y = rng.normal(size=(256,8)),rng.normal(size=256)
    params = [rng.normal(0,.1,shape) for shape in ((8,64),(64,),(64,32),(32,),(32,1),(1,))]
    sample_weight = np.linspace(.5,1.5,len(y))
    def loss():
        return np.mean(sample_weight*(forward(x,params)[2]-y)**2) + .5*L2*sum(np.sum(params[k]**2) for k in (0,2,4))
    for j in range(len(params)):
        analytic = gradients(x,y,params,sample_weight)[j].flat[0]
        original = params[j].flat[0]
        params[j].flat[0] = original+1e-5
        upper = loss()
        params[j].flat[0] = original-1e-5
        lower = loss()
        params[j].flat[0] = original
        np.testing.assert_allclose(analytic,(upper-lower)/2e-5,atol=1e-8)
    theta = fit(x,y,sample_weight,42,2)
    n_cal = 160
    epoch,_,_ = fit(x[:n_cal],y[:n_cal],sample_weight[:n_cal],42,2,
                    (x[n_cal:],y[n_cal:],sample_weight[n_cal:]))
    require(1 <= epoch <= 2, "Early-stopping path failed")
    require(np.isfinite(predict_residual(x,theta)).all(), "Synthetic learner failed")
    model,_ = sealed_package()
    table,_,_,valid,audits = development(model["mechanism"])
    print(f"Synthetic checks passed; verified {len(table)} training grid points, {int(valid.sum())} fit rows, "
          f"{sum(q['trials'] for q in audits.values())} trials. No held-out predictions evaluated.",flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("check","train","evaluate"))
    {"check":check,"train":train,"evaluate":evaluate}[parser.parse_args().phase]()

