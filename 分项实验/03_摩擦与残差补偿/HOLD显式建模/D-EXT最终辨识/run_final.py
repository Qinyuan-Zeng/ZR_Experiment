"""Fit HOLD models, replay immutable T1, and report D-EXT fold evidence offline."""
from pathlib import Path
import json
import sys
import numpy as np
import pandas as pd

from models import fit,predict,NAMES,NODES

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
for directory in ("D-EXT","收尾与E","HOLD显式建模"):
    sys.path.insert(0,str(ROOT/directory))
import run_ext as ext
from b1_run import fields
from frozen_replay import predict as predict_t1, sha, weight
from replay import grid_trace, c
from identify import measure

OUT=HERE/"结果"
WINDOWS=[(0,.1),(0,.2),(.2,1),(1,2),(.2,2),(2,4),(4,6),(0,6)]


def load_grid():
    ext.verify()
    known=ext.ledger()
    assert len(known)==27
    rows=[]
    for slot in ext.plan():
        r=known[slot["id"]]
        raw=ROOT/next(k for k in r["inputs"] if k.endswith(".csv") and not k.endswith((".batches.csv",".sdk.csv")))
        m=fields(raw.with_suffix(".txt"))
        w=pd.read_csv(raw)
        tick=int(w.card_tick_raw.iloc[0])
        def index(event):
            return (int(m[event+"_tick"])-tick)%2**32
        assert index("approach_settled")<=index("hold_begin")<index("hold_end")
        leg=dict(start=index("approach_after"),settled=index("approach_settled"),hold_end=index("hold_end"),
                 target=r["target"],direction=1,peak=r["speed"],acc=400,dec=400,name="approach")
        g,_=grid_trace(w,dict(id=r["id"],family="DEXT"),r["session"],[leg])
        g["target"]=r["target"]
        g["actual_arrival_x"]=r["arrival_pulse"]
        g["actual_v"]=r["measured_speed_mm_s"]
        g["role"]=r["role"]
        g["speed"]=r["speed"]
        rows.append(g)
    g=pd.concat(rows,ignore_index=True)
    assert (g.actual_arrival_x-g.target).abs().le(10).all()
    shaped, y, valid=predict_t1(g,"T1")
    g["mechanism_s2"]=shaped.ip_raw+shaped.ia_raw+shaped.if_raw
    g["T1"]=pd.Series(y,index=g.index).where(valid)
    g["T1_strict"]=g.T1.where(g.candidate)
    g["mechanism_orig"]=g.m1_raw.where(g.candidate)
    return g


def splits(g):
    for trace in g.trace.unique():
        yield "trial",trace,g.trace.eq(trace)
    yield "speed","7.5",g.speed.eq(7.5)
    yield "position","16000",g.target.eq(16000)
    for session in (1,2):
        yield "session",str(session),g.session.eq(session)


def annotate(g, sub):
    w=(g.hold_age_s.fillna(0)/.1).clip(0,1)
    w=w*w*(3-2*w)
    delta=g.T1-g.mechanism_s2
    explicit=g.mechanism_orig+sub
    blended=g.mechanism_s2+(1-w)*delta.where(w.lt(1),0)+w*sub.where(w.gt(0),0)
    hold=g.phase.eq("hold")
    return pd.DataFrame(dict(M0=g.mechanism_orig,M1=g.T1,
                             M2=g.mechanism_orig.where(~hold,explicit),
                             M3=g.T1.where(~hold,blended.where(g.hold_zero)),
                             M1_strict=g.T1_strict))


def slices(g):
    yield "motion",g.index[g.phase.isin(("accelerate","cruise","brake","near_zero","startup"))]
    for lo,hi in WINDOWS:
        yield f"{lo:g}-{hi:g}s",g.index[g.hold_age_s.ge(lo-1e-9)&g.hold_age_s.lt(hi-1e-9)]


def stat(q,pred,labels):
    common=pred.notna().all(axis=1)
    for name,y in pred.items():
        for scope in ("common","own"):
            mask=common if scope=="common" else y.notna()
            yield dict(labels,model=name,support=scope,**measure(q,y,mask))


def hold_test(g,pred,fold,group,results):
    for window,index in slices(g):
        if window=="motion":
            continue
        q=g.loc[index]
        y=pred.loc[index].add(q.ip_raw,axis=0)
        results.extend(stat(q,y,dict(fold=fold,group=group,window=window)))


def fixed_selection(metrics):
    core=metrics.query("window == '0.2-2s' and support == 'common' and group == 'all'")
    matrix=core.set_index(["fold","model"])
    chosen="B0"
    decisions=[]
    for name in NAMES[1:]:
        baseline=matrix.xs(chosen,level="model")
        trial=matrix.xs(name,level="model")
        # Equal weight across the four validation designs; no single easy split dominates.
        gain=1-trial.rmse.mean()/baseline.rmse.mean()
        p95=(trial.p95-baseline.p95).max()
        worst_rmse=(trial.rmse-baseline.rmse).max()
        go=bool(gain>=.05 and p95<=1 and worst_rmse<=1)
        decisions.append(dict(candidate=name,reference=chosen,mean_rmse_gain=float(gain),
                              max_p95_increase=float(p95),max_rmse_increase=float(worst_rmse),upgrade=go))
        if go:
            chosen=name
    return chosen,decisions


def main():
    OUT.mkdir(exist_ok=True)
    whole=load_grid()
    data=whole.loc[whole.role.ne("boundary")]
    assert data.trace.nunique()==24
    oof={}
    folds={}
    for name,key,mask in splits(data):
        train,test=data.loc[~mask],data.loc[mask]
        assert not set(train.trace)&set(test.trace)
        models={k:fit(train,k) for k in NAMES}
        pred=pd.DataFrame({k:predict(test,m) for k,m in models.items()})
        oof.setdefault(name,[]).append(pred.assign(fold_key=key))
        folds[f"{name}:{key}"]=dict(train=sorted(train.trace.unique()),test=sorted(test.trace.unique()),models=models)
    results=[]
    for scheme,frames in oof.items():
        p=pd.concat(frames)
        q=data.loc[p.index]
        hold_test(q,p[list(NAMES)],scheme,"all",results)
        for key,test in q.groupby(p.fold_key):
            hold_test(test,p.loc[test.index,list(NAMES)],scheme,f"test:{key}",results)
    metrics=pd.DataFrame(results)
    model,decisions=fixed_selection(metrics)
    metrics.to_csv(OUT/"四种留出评价.csv",index=False)
    pd.DataFrame(decisions).to_csv(OUT/"升级门槛.csv",index=False)

    abl=[]
    transition=[]
    coverage=[]
    for scheme,frames in oof.items():
        p=pd.concat(frames)
        q=data.loc[p.index].sort_index()
        m=annotate(q,p[model])
        for group,sub in [("all",q),*((f"session:{s}",g) for s,g in q.groupby("session")),
                          *((f"{x}:{v:g}",g) for (x,v),g in q.groupby(["target","speed"])),
                          *((f"cell:{ss}:{x}:{v:g}",g) for (ss,x,v),g in q.groupby(["session","target","speed"]))]:
            for window,ix in slices(sub):
                if len(ix)==0:
                    continue
                y=m.loc[ix,["M0","M1","M2","M3"]]
                abl.extend(stat(q.loc[ix],y,dict(fold=scheme,group=group,window=window)))
                common=y[["M1","M3"]].notna().all(axis=1)
                for scope,valid in (("pair",common),("pair_strict",common & q.loc[ix,"candidate"])):
                    for k in ("M1","M3"):
                        abl.append(dict(fold=scheme,group=group,window=window,model=k,support=scope,
                                        **measure(q.loc[ix],y[k],valid)))
        for trace,sub in q.groupby("trace"):
            motion=sub.phase.isin(("accelerate","cruise","brake","near_zero","startup"))
            one=m.loc[sub.index]
            assert one.loc[motion,"M1"].equals(one.loc[motion,"M3"])
            onset=sub.index[sub.phase.eq("hold")][0]
            age=(sub.frame-sub.loc[onset,"frame"])*.00005
            use=age.between(-.100001,.100001)
            joint=one.M1.notna()&one.M3.notna()
            for name in ("M1","M3"):
                y=one[name]
                for scope,valid in (("own",y.notna()),("pair",joint)):
                    pairs=valid & valid.shift(fill_value=False) & use & use.shift(fill_value=False)
                    jump=y.diff().abs().loc[pairs]
                    transition.append(dict(fold=scheme,trace=trace,model=name,support=scope,
                                           expected_pairs=int(use.sum())-1,pairs=int(pairs.sum()),
                                           onset_pair=bool(pairs.loc[onset]),max_jump_raw=jump.max(),
                                           max_observed_jump_raw=sub.current_raw.diff().abs().loc[pairs].max()))
            coverage.append(dict(fold=scheme,trace=trace,actual_v=sub.actual_v.iloc[0],
                                 measured_arrival=sub.actual_arrival_x.iloc[0], motion_expected=int(motion.sum()),
                                 T1_native_motion=int(one.loc[motion,"M1"].notna().sum()),
                                 T1_strict_motion=int(one.loc[motion,"M1_strict"].notna().sum())))

    full={k:fit(data,k) for k in NAMES}
    boundary=whole.loc[whole.role.eq("boundary")]
    diag=[]
    for window,ix in slices(boundary):
        q=boundary.loc[ix]
        for k,y in (("T1",q.T1),(model,q.ip_raw+predict(q,full[model]))):
            diag.append(dict(window=window,model=k,**measure(q,y,y.notna())))
    pd.DataFrame(diag).to_csv(OUT/"4mmps边界.csv",index=False)
    pd.DataFrame(abl).to_csv(OUT/"整体消融.csv",index=False)
    pd.DataFrame(transition).to_csv(OUT/"切换连续性.csv",index=False)
    pd.DataFrame(coverage).to_csv(OUT/"运动域覆盖.csv",index=False)
    p=ROOT/"D-EXT/results/Z-D-EXT-01/锚点对照.csv"
    pd.read_csv(p).to_csv(OUT/"原D及会话锚点.csv",index=False)
    meta=dict(development_choice=model, transition_ms=100,
              full_development_models=full, folds=folds,
              frozen_hashes={str(p.relative_to(ROOT)):sha(p) for p in
                             (weight("T1"), ext.DIR/"protocol.json",Path(__file__),HERE/"models.py")},
              acceptance_hashes={p.parent.name:sha(p) for p in sorted((ext.DIR/"attempts").glob("*/acceptance.json"))},
              candidate_is_development_only=True)
    (OUT/"开发封存快照.json").write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding="utf-8")
    print(model,len(folds),"folds")


if __name__=="__main__":
    main()

