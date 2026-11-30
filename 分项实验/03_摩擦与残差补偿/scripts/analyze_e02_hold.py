"""Describe stationary endpoint errors from the one-time E02 output only."""
from pathlib import Path

import numpy as np
import pandas as pd

from run_closeout_e02 import ROOT, c

WINDOWS = (("0–0.2", 0, .2), ("0.2–1", .2, 1), ("1–2", 1, 2),
           ("2–4", 2, 4), ("4–6", 4, 6), ("2–6", 2, 6))
KEYS = ["family", "speed_mm_s", "arrival_direction", "target_pulse", "window_s"]


def summary_group(g):
    return pd.Series(dict(
        trials=len(g), strict_frames=g.strict_frames.sum(), expected_frames=g.expected_frames.sum(),
        bias_raw=g.bias_raw.mean(), rmse_raw=np.sqrt(g.mse_raw.mean()),
        p95_by_trial_mean_raw=g.p95_raw.mean(), mae_raw=g.mae_raw.mean(),
        trial_bias_sd_raw=g.bias_raw.std(), positive_trial_bias_count=g.bias_raw.gt(0).sum(),
        negative_trial_bias_count=g.bias_raw.lt(0).sum()))


def source():
    protocol=c.c.read(ROOT/"protocol.json")
    grades=c.c.read(ROOT/"grade.json")
    if grades["scored_candidate"]!="T1" or not (ROOT/"score_started.json").exists():
        raise ValueError("The sealed formal score is required")
    waves=pd.read_csv(ROOT/"waveforms.csv.gz")
    if set(waves.unit)!={slot["id"] for slot in protocol["trials"]}:
        raise ValueError("Score waveform evidence incomplete")
    return protocol,waves


def trial_rows(protocol,waves):
    rows=[]
    for slot in protocol["trials"]:
        speed=slot["speed"][-1]
        target=slot["positions"][-1]
        d=int(np.sign(target-slot["positions"][-2]))
        h=waves.loc[waves.unit.eq(slot["id"]) & waves.phase.eq("hold") &
                    waves.speed.eq(speed) & waves.direction.eq(d)]
        if h.empty or h.session.nunique()!=1:
            raise ValueError("Terminal HOLD missing: "+slot["id"])
        duration=slot["hold_ms"][-1]/1000
        for label,lo,hi in WINDOWS:
            if lo>=duration:
                continue
            win=h.loc[h.hold_age_s.ge(lo) & h.hold_age_s.lt(min(hi,duration))]
            keep=win.T1_strict & np.isfinite(win.current_raw) & np.isfinite(win.T1)
            err=(win.loc[keep,"current_raw"]-win.loc[keep,"T1"]).to_numpy()
            row=dict(slot=slot["id"],family=slot["family"],session=h.session.iloc[0],
                     speed_mm_s=speed,arrival_direction=d,target_pulse=target,window_s=label,
                     duration_s=duration,expected_frames=len(win),strict_frames=len(err))
            if len(err):
                row.update(bias_raw=err.mean(),mse_raw=np.mean(err**2),mae_raw=np.abs(err).mean(),
                           p95_raw=np.quantile(np.abs(err),.95))
            else:
                row.update(bias_raw=np.nan,mse_raw=np.nan,mae_raw=np.nan,p95_raw=np.nan)
            rows.append(row)
    return pd.DataFrame(rows)


def groups(raw,keys):
    rows=[]
    for values,group in raw.groupby(keys,sort=False):
        values=values if isinstance(values,tuple) else (values,)
        rows.append(dict(zip(keys,values),**summary_group(group).to_dict()))
    return pd.DataFrame(rows)


def save():
    p,w=source()
    raw=trial_rows(p,w)
    by_family=groups(raw,["session","family","speed_mm_s","duration_s","window_s"])
    by_cell=groups(raw,["session",*KEYS])
    names=sorted(raw.session.unique())
    q1=by_cell[by_cell.session.eq(names[0])].drop(columns="session")
    q2=by_cell[by_cell.session.eq(names[1])].drop(columns="session")
    paired=q1.merge(q2,on=KEYS,how="outer",suffixes=("_s1","_s2"),validate="one_to_one")
    paired["bias_shift_s2_minus_s1_raw"]=paired.bias_raw_s2-paired.bias_raw_s1
    paired["rmse_shift_s2_minus_s1_raw"]=paired.rmse_raw_s2-paired.rmse_raw_s1
    score=pd.read_csv(ROOT/"metrics.csv")
    grade=pd.read_csv(ROOT/"grades.csv")
    comparison=score.loc[score.support.eq("strict") & score.phase.isin(["loading","hold"]) &
        score["slice"].isin([f"template:{session}:{family}" for session in names for family in ("E1","E2","E3","E4")])]
    out=ROOT/"hold_analysis"
    out.mkdir()
    for name,t in (("trial_hold_windows.csv",raw),("hold_windows_by_session.csv",by_family),
                   ("matched_session_hold_cells.csv",paired),("strict_phases_by_session_template.csv",comparison)):
        t.to_csv(out/name,index=False,encoding="utf-8-sig")
    print("OFFICIAL")
    print(grade[["slice","phase","rmse","mae","p95","bias","grade"]].to_string(index=False))
    print("HOLD WINDOWS")
    print(by_family[["session","family","window_s","trials","bias_raw","rmse_raw","p95_by_trial_mean_raw",
                    "positive_trial_bias_count","negative_trial_bias_count"]].round(2).to_string(index=False))
    print("MATCHED LATE LOW SPEED")
    for _,r in paired.loc[paired.family.isin(["E3","E4"]) & paired.window_s.eq("2–6")].iterrows():
        print(r.family,int(r.arrival_direction),int(r.target_pulse),round(r.bias_raw_s1,2),round(r.bias_raw_s2,2),
              round(r.bias_shift_s2_minus_s1_raw,2),int(r.trials_s1),int(r.trials_s2))
    print("STRICT PHASES")
    print(comparison[["slice","phase","rows","rmse","p95","bias"]].round(2).to_string(index=False))


if __name__=="__main__":
    save()
