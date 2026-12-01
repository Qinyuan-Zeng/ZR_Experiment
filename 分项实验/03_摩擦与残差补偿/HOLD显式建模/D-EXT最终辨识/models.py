"""Four fixed-complexity HOLD estimators on the D-EXT design."""
import numpy as np
import pandas as pd

NODES = np.array([0,.05,.1,.2,.35,.5,.75,1,1.5,2,3,4,5,5.995])
HATS = np.array([0,.2,1,2,4,5.995])
NAMES = ("B0","LIN","EXP","SPL")


def spatial(x, v):
    x = (np.asarray(x)-16000)/4000
    v = (np.asarray(v)-7.5)/2.5
    return np.column_stack([np.ones(len(x)),x,v,x*v])


def basis(g, name, tau=None):
    q = spatial(g.target,g.actual_v)
    t = g.hold_age_s.to_numpy()
    if name == "EXP":
        h = np.column_stack([np.ones(len(t)),np.exp(-t/tau)])
    else:
        h = np.column_stack([np.interp(t,HATS,v) for v in np.eye(len(HATS))])
    return (q[:,:,None]*h[:,None,:]).reshape(len(t),q.shape[1]*h.shape[1])


def fit(g, name):
    g = g.loc[g.hold_zero & g.hold_age_s.between(0,NODES[-1])].copy()
    g["residual"] = g.current_raw-g.ip_raw
    # All inputs are complete traces. Estimate one value per trace per node before averaging.
    model=dict(name=name, targets=sorted(map(int,g.target.unique())),
               speeds=sorted(map(float,g.speed.unique())))
    if name in ("B0","LIN"):
        keys=["target"] if name=="B0" else ["target","speed"]
        table=[]
        for key, sub in g.groupby(keys):
            # Linear time interpolation inside the observed 5 ms trace, with a single-bin
            # endpoint estimate for the acquisition grid offset.
            curves=[np.interp(NODES,q.hold_age_s,q.residual) for _,q in sub.groupby("trace")]
            item=dict(target=int(sub.target.iloc[0]),curve=np.mean(curves,axis=0).tolist())
            if name=="LIN":
                item["speed"]=float(sub.speed.iloc[0])
                item["actual_v"]=float(sub.drop_duplicates("trace").actual_v.mean())
            table.append(item)
        return dict(model, table=table)

    weights=np.sqrt(1/g.groupby("trace").trace.transform("size").to_numpy())
    y=g.residual.to_numpy()*weights
    solutions=[]
    for tau in ([.25,.5,1.,2.,4.] if name=="EXP" else [None]):
        a=basis(g,name,tau)*weights[:,None]
        coef=np.linalg.lstsq(a,y,rcond=None)[0]
        solutions.append((np.sum((a@coef-y)**2),tau,coef.tolist()))
    _,tau,coef=min(solutions,key=lambda z:z[0])
    return dict(model, tau=tau,coef=coef,hat_times=HATS.tolist())


def predict(g, model):
    lo,hi=min(model["targets"]),max(model["targets"])
    vlo,vhi=min(model["speeds"]),max(model["speeds"])
    allowed=g.hold_zero & g.direction.eq(1) & g.target.between(lo,hi) &         g.actual_v.between(vlo,vhi) & g.hold_age_s.between(0,NODES[-1])
    result=pd.Series(np.nan,index=g.index)
    sub=g.loc[allowed]
    name=model["name"]
    if name in ("EXP","SPL"):
        result.loc[sub.index]=basis(sub,name,model["tau"])@model["coef"]
        return result
    for (target,v), q in sub.groupby(["target","actual_v"]):
        left=max(x for x in model["targets"] if x<=target)
        right=min(x for x in model["targets"] if x>=target)
        curves=[]
        for x in (left,right):
            cells=[r for r in model["table"] if r["target"]==x]
            if name=="B0":
                curves.append(np.array(cells[0]["curve"]))
                continue
            speeds=[r["actual_v"] for r in cells]
            # Every retained position must bracket the actual measured speed.
            if not min(speeds)<=v<=max(speeds):
                break
            curves.append(np.array([np.interp(v,speeds,ys) for ys in np.array([r["curve"] for r in cells]).T]))
        if len(curves)<2:
            continue
        frac=0 if left==right else (target-left)/(right-left)
        result.loc[q.index]=np.interp(q.hold_age_s,NODES,curves[0]+frac*(curves[1]-curves[0]))
    return result

