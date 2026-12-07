"""Apply the existing V2 anchor to frozen encoder MLP without fitting or tuning."""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
import train_eval_mlp_baseline as m

import numpy as np
import pandas as pd

ROOT = m.OUTPUT / "anchor_ablation"
ARCHIVE = m.OUTPUT / "frozen_baseline" / m.ARTIFACT
CONFIG = ARCHIVE.with_name(m.CONFIG)
PRIOR = m.OUTPUT / "evaluation"
METHODS = ("MLP_off","MLP_on","V2_off","V2_on")


def run_anchor(table, unanchored, fused, allowed, tau):
    bias = np.empty(len(table))
    permitted = np.zeros(len(table), dtype=bool)
    current = table.current_raw.to_numpy()
    braking = table.braking.to_numpy(dtype=bool)
    previous = None
    for _, block in table.groupby("trial", sort=False):
        launch = (block.actual_session_id.iloc[0], block.launch_id.iloc[0])
        i = block.index.to_numpy()
        new_launch = launch != previous
        if new_launch:
            anchor = m.iv.Anchor(tau)
            previous = launch
        anchor.reset_trial()
        for row in i:
            bias[row] = anchor.step(fused[row], unanchored[row], current[row], allowed[row], braking[row])
            permitted[row] = anchor.active and not anchor.frozen
        if new_launch:
            assert bias[i[0]] == 0
        brakes = np.flatnonzero(braking[i])
        if len(brakes):
            frozen = bias[i[brakes[0]:]]
            assert (frozen == frozen[0]).all()
    return unanchored+bias,bias,permitted


def read_full_chronology(model):
    inputs = [(m.S5,m.DEV_PROTOCOL,("S5",)), (m.BLIND,m.BLIND_PROTOCOL,("B1","B2"))]
    pieces, trials, audits = [], {}, {}
    for csv, protocol, sessions in inputs:
        table = pd.read_csv(csv)
        entries, audit = m.manifest_inputs(protocol,sessions,table)
        pieces.append(table)
        trials.update(entries)
        audits.update(audit)
    table = pd.concat(pieces,ignore_index=True)
    m.validate_grid(table)
    assert table.groupby("session").trial.nunique().to_dict()=={"B1":45,"B2":45,"S5":40}
    fused = np.empty(len(table))
    prior_direction = {}
    for trial, block in table.groupby("trial",sort=False):
        path, record = trials[trial]
        enc, planner_x, planner_v, current = m.replay.native(path / "watch.csv")
        f = block.frame.to_numpy()
        assert np.array_equal(enc[f],block.x_pulse) and np.array_equal(current[f],block.current_raw)
        assert np.array_equal((np.abs(planner_v[f])/m.iv.TICK>=1590) &
               (np.abs(np.abs(planner_v[f]/m.iv.TICK)-np.abs(planner_v[f-100]/m.iv.TICK))<=25),block.cruise)
        fused[block.index] = m.replay.state_arrays(enc,planner_x,planner_v,f,model["lag_frames"])[0]
        prior_direction[trial] = record["history"]["direction"]
    np.testing.assert_array_equal(np.abs(fused)<=m.iv.VMAX,table.strict_speed)
    allowed = (table.cruise & table.strict_reference & table.strict_speed & table.history_known).to_numpy()
    z, r0, _ = m.features_for_table(table, model["mechanism"], prior_direction)
    return table, z, r0, np.clip(fused,-m.iv.VMAX,m.iv.VMAX), allowed, audits


def run():
    assert not ROOT.exists(), ROOT
    config = m.d.load(CONFIG)
    base_prov = m.d.load(PRIOR/"comparison_provenance.json")
    baseline_weights_sha = m.d.digest(ARCHIVE)
    assert baseline_weights_sha == config["model_sha256"] == base_prov["baseline_model_sha256"]
    assert m.d.digest(Path(m.__file__)) == config["script_sha256"]
    for source in (m.S5,m.BLIND):
        assert m.d.digest(source)==base_prov["archived_predictions_sha256"][source.name]
    model, seal_sha = m.sealed_package()
    assert seal_sha==config["seal_sha256"]
    table,z,r0,fused,allowed,audits = read_full_chronology(model)
    tau = model["tau_anchor"]
    v2_pred,v2_bias, updates = run_anchor(table,table.I0_hat_anchor_off.to_numpy(),fused,allowed,tau)
    np.testing.assert_allclose(v2_pred,table.I0_hat,atol=1e-9,rtol=0)
    np.testing.assert_allclose(v2_bias,table.anchor_bias,atol=1e-9,rtol=0)

    # Only filter E directions after full chronological replay of the shared anchor state.
    use = table.group.ne("E") | table.direction.eq(1)
    q = table.loc[use].reset_index(drop=True)
    previous = pd.read_csv(PRIOR / "mlp_point_predictions_5ms.csv.gz")
    assert q[["trial","frame"]].equals(previous[["trial","frame"]])
    assert q.trial.nunique()==117
    selected_seed = config["selected_seed"]
    off_on = {}
    with np.load(ARCHIVE,allow_pickle=False) as archive:
        assert selected_seed == int(archive["selected_seed"])
        for seed in m.SEEDS:
            prefix = f"s{seed}_"
            net = {k[len(prefix):]:archive[k] for k in archive.files if k.startswith(prefix)}
            off = r0 + m.predict_residual(z,net)
            on,bias,used = run_anchor(table,off,fused,allowed,tau)
            assert np.array_equal(used,updates)
            off_on[seed] = off[use],on[use]
            if seed==selected_seed:
                q["MLP_anchor_bias"] = bias[use]
    mlp_off,mlp_on = off_on[selected_seed]
    np.testing.assert_allclose(mlp_off,previous.R0_encoder_plus_MLP,atol=1e-9,rtol=0)
    predict = dict(zip(METHODS,(mlp_off,mlp_on,q.I0_hat_anchor_off.to_numpy(),q.I0_hat.to_numpy()),strict=True))
    summary = m.metrics(q,predict,selected_seed).drop(columns="selected_seed")
    seed_preds = {f"seed_{seed}_{kind}":values for seed,pair in off_on.items()
                  for kind,values in zip(("off","on"),pair,strict=True)}
    seeds = m.metrics(q,seed_preds,selected_seed).drop(columns="selected_seed")
    q["anchor_updating"] = updates[use]
    for name,pred in predict.items():
        q[name] = pred
    for col in ("MLP_anchor_bias","anchor_bias"):
        assert np.isfinite(q[col]).all()
    trial_summary = q.groupby(["session","group","trial"],as_index=False).agg(
        anchor_update_ticks=("anchor_updating","sum"),MLP_anchor_final_raw=("MLP_anchor_bias","last"),
        V2_anchor_final_raw=("anchor_bias","last"))
    assert m.d.digest(ARCHIVE)==baseline_weights_sha
    m.sealed_package()
    ROOT.mkdir(exist_ok=False)
    summary.to_csv(ROOT/"anchor_metrics.csv",index=False)
    seeds.to_csv(ROOT/"anchor_by_seed.csv",index=False)
    trial_summary.to_csv(ROOT/"anchor_trial_audit.csv",index=False)
    q.to_csv(ROOT/"anchor_predictions_5ms.csv.gz",index=False)
    m.d.save(ROOT/"provenance.json",dict(tau_anchor_s=tau,seal_sha256=seal_sha,seed=selected_seed,
        baseline_weights_sha256=baseline_weights_sha,baseline_training_config_sha256=m.d.digest(CONFIG),
        baseline_evaluation_provenance_sha256=m.d.digest(PRIOR/"comparison_provenance.json"),
        source_sha256=base_prov["archived_predictions_sha256"],manifests=audits,
        gate="frozen V2 fused speed, cruise, strict reference/speed, known history",
        reset="per actual session and launch; latch reset each trial; earlier accepted E negative trials in chronology",
        retrospective=True, replayed_trials=130, scored_trials=117,
        formal_v2_prediction_reproduction_max_raw=float(np.max(np.abs(v2_pred-table.I0_hat))),
        formal_v2_bias_reproduction_max_raw=float(np.max(np.abs(v2_bias-table.anchor_bias)))))
    report(summary,seeds,trial_summary,selected_seed,tau)


def report(summary,seeds,trials,seed,tau):
    a = summary[summary["mode"].eq("A")].set_index(["scope","window","method"])
    s = seeds[seeds["mode"].eq("A")].set_index(["scope","window","method"])
    names = {"D2":"D2（40 条）","E_forward":"E 正向（37 条）","S5":"S5 开发对照（40 条）"}
    lines = [
        "# 冻结 MLP 锚定消融", "",
        f"沿用冻结的 MLP 主表种子 {seed} 和 V2 锚定时间常数 {tau:.2f} s。MLP 保持编码器残差预测，锚定门控使用 V2 的规划巡航、融合速度及有效域。每帧输出使用上一帧偏置；本帧电流只写入后续状态。首次制动锁存，同启动跨试次继承。完整回放 130 条以保留会话历史，评价范围固定为 117 条。E 负向仅用于维持实际会话的锚定历史。", "",
        "V2 带锚定预测和偏置逐点通过归档复现检查，MLP 无锚定预测也与原对照逐点一致。口径 A 同窗、试次等权，单元格为 RMSE / P95 / 有符号偏差，单位 raw。口径 B 和 A 的完整数值另存。", "",
        "| 范围 | 窗口 | MLP 无锚定 | MLP 有锚定 | V2 无锚定 | V2 有锚定 |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for scope,label in names.items():
        for window in m.WINDOWS:
            rows = [a.loc[(scope,window,name)] for name in METHODS]
            values = " | ".join(f"{r.rmse_raw:.2f} / {r.p95_raw:.2f} / {r.bias_raw:+.2f}" for r in rows)
            lines.append(f"| {label} | {window} | {values} |")
    lines.extend(["", "## 三种子的核心 HOLD 改变量", "",
                  "改变量取启用锚定减关闭锚定，负值表示 RMSE 下降。", "",
                  "| 范围 | 种子 42 | 种子 43 | 种子 44 |", "|---|---:|---:|---:|"])
    for scope,label in names.items():
        ds = [s.loc[(scope,"Hold",f"seed_{k}_on"),"rmse_raw"]-s.loc[(scope,"Hold",f"seed_{k}_off"),"rmse_raw"]
              for k in m.SEEDS]
        lines.append(f"| {label} | " + " | ".join(f"{x:+.2f}" for x in ds) + " |")
    lines.extend(["", f"本次纳入评分的试次中有 {int(trials.anchor_update_ticks.gt(0).sum())}/117 条发生锚定更新。"
                  "这次为已解封空载数据的对照诊断，当前模型与第四阶段执行范围继续沿用原正式文件。", "",
                  "[完整指标](anchor_metrics.csv) · [种子对照](anchor_by_seed.csv) · "
                  "[逐试次锚定审计](anchor_trial_audit.csv) · [溯源](provenance.json)。"])
    (ROOT/"锚定消融报告.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    print("\n".join(lines[6:]),flush=True)


if __name__ == "__main__":
    run()

