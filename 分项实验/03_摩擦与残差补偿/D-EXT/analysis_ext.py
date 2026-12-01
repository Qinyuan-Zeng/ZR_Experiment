"""Fixed 5 ms HOLD-window statistics and cross-session anchor contrasts."""
from pathlib import Path
import numpy as np
import pandas as pd

from a0_replay import MODEL
from a_formal import load
from b1_run import fields

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
OUT=HERE/"results"/"Z-D-EXT-01"
WINDOWS=((0,.2),(.2,1),(1,2),(.2,2),(2,4),(4,6))


def summarize(known):
    if not known:
        return
    ip=load(MODEL)
    rows=[]
    for trial in known.values():
        csv_path=ROOT/next(k for k in trial["inputs"] if k.endswith(".csv") and not k.endswith((".sdk.csv",".batches.csv")))
        data=pd.read_csv(csv_path)
        meta=fields(csv_path.with_suffix(".txt"))
        first=int(data.card_tick_raw.iloc[0])
        arrival=(int(meta["approach_settled_tick"])-first)%2**32
        end=(int(meta["hold_end_tick"])-first)%2**32
        grid=data.iloc[((arrival+99)//100)*100:end+1:100]
        t=(grid.frame.to_numpy()-arrival)*.00005
        x=grid.encoder_position_raw.to_numpy()
        i=grid.current_feedback_raw.to_numpy()
        valid=(x>=ip["range_pulse"][0]) & (x<=ip["range_pulse"][1]) & (abs(x-trial["target"])<=10)
        r=i-np.interp(x,ip["node_pulse"],ip["current_raw"])
        for left,right in WINDOWS:
            use=(t>=left-1e-9)&(t<right-1e-9)&valid
            y=r[use]
            expected=round((right-left)/.005)
            row={k:trial[k] for k in ("id","session","target","speed","role","measured_speed_mm_s","arrival_pulse","field_session")}
            row.update(window=f"{left:g}-{right:g}s",expected=expected,valid=len(y),coverage=len(y)/expected)
            if len(y):
                row.update(mean_raw=np.mean(y), rmse_raw=np.sqrt(np.mean(y*y)),mae_raw=np.mean(abs(y)),
                           p95_raw=np.quantile(abs(y),.95),max_abs_raw=max(abs(y)),within_sd_raw=np.std(y))
            rows.append(row)
    data=pd.DataFrame(rows)
    OUT.mkdir(parents=True,exist_ok=True)
    data.to_csv(OUT/"逐试次分窗.csv",index=False)
    complete=data.loc[data.valid.eq(data.expected)]
    group=complete.groupby(["target","speed","role","window"],as_index=False)
    group.agg(repeats=("id","count"),sessions=("session","nunique"),mean_raw=("mean_raw","mean"),
              repeat_sd_raw=("mean_raw","std"),minimum_raw=("mean_raw","min"),maximum_raw=("mean_raw","max"),
              actual_speed_mean=("measured_speed_mm_s","mean")).to_csv(OUT/"工况汇总.csv",index=False)
    anchors=complete.loc[complete.role.eq("anchor")].pivot(index=["target","window"],columns="session",values="mean_raw")
    anchors=anchors.reindex(columns=[1,2]).rename(columns={1:"S1",2:"S2"})
    anchors["S2_minus_S1"]=anchors.S2-anchors.S1
    historical=ROOT/"联合建模_v1/joint_samples.csv.gz"
    if historical.exists():
        columns=["cohort","trace","phase","direction","hold_age_s","x_pulse","candidate","current_raw","m1_raw"]
        old=pd.read_csv(historical,usecols=columns)
        old=old.loc[old.cohort.eq("D") & old.phase.eq("hold") & old.direction.eq(1) & old.candidate].copy()
        old["target"]=np.rint(old.x_pulse/500).astype(int)*500
        old["residual"]=old.current_raw-old.m1_raw
        comparisons=[]
        for left,right in WINDOWS:
            q=old.loc[old.hold_age_s.ge(left-1e-9)&old.hold_age_s.lt(right-1e-9)]
            counts=q.groupby(["target","trace"]).residual.count()
            means=q.groupby(["target","trace"]).residual.mean().loc[counts.eq(round((right-left)/.005))]
            for target, values in means.groupby(level=0):
                comparisons.append((target,f"{left:g}-{right:g}s",len(values),values.mean(),values.std()))
        prior=pd.DataFrame(comparisons,columns=["target","window","orig_D_n","orig_D_mean_raw","orig_D_sd_raw"])
        anchors=anchors.join(prior.set_index(["target","window"]))
        anchors["S1_minus_orig_D"]=anchors.S1-anchors.orig_D_mean_raw
        anchors["S2_minus_orig_D"]=anchors.S2-anchors.orig_D_mean_raw
    anchors.to_csv(OUT/"锚点对照.csv")

