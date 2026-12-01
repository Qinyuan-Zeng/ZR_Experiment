"""Fold-local low-dimensional relaxation fits and fixed SPL comparison."""
from itertools import combinations
import json
import numpy as np
import pandas as pd

TAUS=(.10,.18,.32,.56,1.,1.8,3.2,5.6)
RIDGE=1e-4
AMPLITUDE=150.
PEAK_SUM=250.
COND_MAX=1e4
NAMES=("R1","R2","R3")
CORE="0.2-2s"
WEAK=("20000:5","20000:7.5")
WINDOWS=((0,.2),(.2,1),(1,2),(.2,2),(2,4),(4,6))


def nodes(name):
    return ([q for q in combinations(TAUS,2) if q[1]/q[0]>=2] if name=="R2"
            else [(x,) for x in TAUS])


def time_basis(t,name,taus):
    terms=[np.ones(len(t))]
    for tau in taus:
        u=t/tau
        terms.append(np.exp(-u)*(1+u if name=="R3" else 1))
    return np.column_stack(terms)


def design(g,name,taus,spatial):
    q=spatial(g.target,g.actual_v)
    h=time_basis(g.hold_age_s.to_numpy(),name,taus)
    return (q[:,:,None]*h[:,None,:]).reshape(len(g),q.shape[1]*h.shape[1])


def fit(g,name,spatial):
    g=g.loc[g.hold_zero & g.hold_age_s.between(0,5.995)]
    weights=np.sqrt(1/g.groupby("trace").trace.transform("size").to_numpy())
    y=(g.current_raw-g.ip_raw).to_numpy()*weights
    xs=(int(g.target.min()),int(g.target.max()))
    vs=(float(g.speed.min()),float(g.speed.max()))
    corners=np.array([[x,v] for x in xs for v in vs])
    corners=spatial(corners[:,0],corners[:,1])
    fits=[]
    for taus in nodes(name):
        a=design(g,name,taus,spatial)*weights[:,None]
        scale=np.linalg.norm(a,axis=0)
        z=a/scale
        gram=z.T@z
        condition=np.linalg.cond(z)
        if not np.isfinite(condition) or condition>COND_MAX:
            continue
        coef=np.linalg.solve(gram+RIDGE*np.eye(len(scale)),z.T@y)/scale
        amplitude=corners@coef.reshape(4,-1)
        if np.max(np.abs(amplitude))>AMPLITUDE or np.max(np.abs(amplitude).sum(axis=1))>PEAK_SUM:
            continue
        mse=float(np.sum((a@coef-y)**2)/np.sum(weights**2))
        max_corr=float(np.max(np.abs((gram-np.eye(len(scale))))))
        fits.append((mse,dict(name=name,tau_s=list(taus),coefficients=coef.tolist(),x_bounds=xs,
                              v_bounds=vs,training_rmse=np.sqrt(mse),condition_scaled=float(condition),
                              condition_raw=float(np.linalg.cond(a)),max_column_cosine=max_corr,
                              maximum_corner_amplitude=float(np.abs(amplitude).max()),
                              maximum_corner_abs_sum=float(np.abs(amplitude).sum(axis=1).max()))))
    if not fits:
        raise ValueError(f"No feasible {name} fit")
    model=min(fits,key=lambda a:a[0])[1]
    model["feasible_tau_sets"]=len(fits)
    return model


def predict(g,model,spatial):
    use=g.hold_zero & g.direction.eq(1) & g.target.between(*model["x_bounds"]) & \
        g.actual_v.between(*model["v_bounds"]) & g.hold_age_s.between(0,5.995)
    out=pd.Series(np.nan,index=g.index)
    q=g.loc[use]
    out.loc[q.index]=design(q,model["name"],model["tau_s"],spatial)@model["coefficients"]
    return out


def evaluate(g,out,base,spatial,measure):
    g=g.loc[g.role.ne("boundary")]
    assert g.trace.nunique()==24
    rows=[]
    params={}
    oof={}
    for scheme,key,mask in base.splits(g):
        train,test=g.loc[~mask],g.loc[mask]
        assert set(train.trace).isdisjoint(test.trace)
        models={k:fit(train,k,spatial) for k in NAMES}
        spl=base.fit(train,"SPL")
        params[f"{scheme}:{key}"]=dict(train=sorted(train.trace.unique()),test=sorted(test.trace.unique()),
                                       models=models, SPL=spl)
        predictions={k:predict(test,m,spatial) for k,m in models.items()}
        predictions["SPL"]=base.predict(test,spl)
        oof.setdefault(scheme,[]).append(pd.DataFrame(predictions).assign(split_key=key))
    for scheme,parts in oof.items():
        pred=pd.concat(parts)
        q=g.loc[pred.index]
        groups=[("all",q),*((f"test:{k}",t) for k,t in q.groupby(pred.split_key)),
                *((f"{x}:{v:g}",t) for (x,v),t in q.groupby(["target","speed"]) if f"{x}:{v:g}" in WEAK),
                *((f"cell:{s}:{x}:{v:g}",t) for (s,x,v),t in q.groupby(["session","target","speed"])
                  if f"{x}:{v:g}" in WEAK)]
        for group,t in groups:
            for a,b in WINDOWS:
                z=t.loc[t.hold_age_s.ge(a-1e-9)&t.hold_age_s.lt(b-1e-9)]
                y=pred.loc[z.index,list(NAMES)+["SPL"]].add(z.ip_raw,axis=0)
                common=y.notna().all(axis=1)
                for model in y:
                    for scope,valid in (("common",common),("own",y[model].notna())):
                        rows.append(dict(scheme=scheme,group=group,window=f"{a:g}-{b:g}s",
                                         model=model,support=scope,**measure(z,y[model],valid)))
    table=pd.DataFrame(rows)
    table.to_csv(out/"T3-1分窗与弱格.csv",index=False)
    ref=table.query("window==@CORE and support=='common' and model=='SPL'")
    keys=["scheme","group"]
    main=ref.group.eq("all")
    decisions=[]
    for name in NAMES:
        sub=table.query("window==@CORE and support=='common' and model==@name").set_index(keys)
        comparison=ref.set_index(keys)[["rmse","p95"]]
        dif=sub[["rmse","p95"]]-comparison
        all_dif=dif.loc[(slice(None),"all"),:]
        weak=dif.loc[dif.index.get_level_values("group").isin(WEAK) |
                     dif.index.get_level_values("group").str.startswith("cell:")]
        # The same non-inferiority tolerances apply to every main design and each weak subgroup.
        session_direction=dif.loc[(dif.index.get_level_values("scheme")=="session") &
                                  dif.index.get_level_values("group").str.startswith("test:")]
        worst=pd.concat([all_dif,weak,session_direction]).max()
        own=table.query("window==@CORE and support=='own'").pivot(index=keys,columns="model",values="valid")
        drops=int((own.SPL-own[name]).clip(lower=0).max())
        r=all_dif.mean()
        decisions.append(dict(model=name,mean_rmse_delta=r.rmse,mean_p95_delta=r.p95,
                              worst_design_or_weak_rmse_delta=worst.rmse,worst_design_or_weak_p95_delta=worst.p95,
                              max_missing_vs_spl=drops, passes=bool(worst.rmse<=.5 and worst.p95<=1 and drops==0)))
    chosen=next((r["model"] for r in decisions if r["passes"]),"SPL")
    pd.DataFrame(decisions).to_csv(out/"T3-1选型.csv",index=False)
    summary=[dict(fold=k,model=n,tau_s=";".join(map(str,m["tau_s"])),
                  **{v:m[v] for v in ("condition_scaled","condition_raw","max_column_cosine",
                    "maximum_corner_amplitude","maximum_corner_abs_sum","feasible_tau_sets")})
             for k,p in params.items() for n,m in p["models"].items()]
    pd.DataFrame(summary).to_csv(out/"T3-1参数诊断.csv",index=False)
    payload=dict(selected=chosen,tau_grid_s=list(TAUS),minimum_tau_ratio=2,ridge=RIDGE,
                 max_corner_raw=AMPLITUDE,max_corner_sum_raw=PEAK_SUM,condition_cap=COND_MAX,
                 folds=params,full={**{n:fit(g,n,spatial) for n in NAMES},"SPL":base.fit(g,"SPL")})
    (out/"T3-1参数和划分.json").write_text(json.dumps(payload,indent=2,ensure_ascii=False),encoding="utf-8")
    return chosen

