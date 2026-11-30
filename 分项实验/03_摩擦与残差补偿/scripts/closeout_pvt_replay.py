"""Convert a five-channel continuous PVT capture to closeout replay legs."""
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"收尾与E"))
from replay import np, pd, require


def capture_pvt(folder, slot, route, knots):
    """Use one contiguous trace; the reversal is a boundary with no synthetic HOLD."""
    folder=Path(folder)
    require(slot["family"] in ("SB","E2") and len(slot["positions"])==3 and
            slot["hold_ms"][0]==0,"Not a supported continuous turn")
    m=dict(line.split("=",1) for line in (folder/"native.txt").read_text().splitlines() if "=" in line)
    require(m["route"]==route and all(m[k]=="1" for k in ("watch_contiguous","trap_restored","pvt_loop"))
            and m["outcome"]=="complete","Native PVT capture incomplete")
    expected=np.asarray(knots,dtype=float)
    np.testing.assert_allclose([list(map(float,m[f"knot_{i}"].split(","))) for i in range(7)],expected)
    np.testing.assert_allclose(expected[::3,1],slot["positions"])
    require(np.all(np.diff(expected[:,0])>0),"PVT knots must increase")
    w=pd.read_csv(folder/"watch.csv")
    frames=np.arange(len(w))
    tick=w.card_tick_raw.to_numpy(dtype=np.int64)
    require(len(tick)>40000 and np.array_equal(w.frame,frames) and
            np.array_equal((tick-tick[0])%2**32,frames) and np.isfinite(w.to_numpy(float)).all(),
            "Incomplete Watch trace")
    b=pd.read_csv(folder/"watch_batches.csv")
    require(b.column.to_list()==[1,2,3,4,5] and b.rc.eq(0).all() and b["count"].eq(len(w)).all(),
            "Watch columns disagree")
    sdk=pd.read_csv(folder/"sdk_velocity.csv")
    require(len(sdk)>2 and sdk.rc_velocity.eq(0).all() and sdk.host_begin_us.diff().dropna().gt(0).all(),
            "SDK availability trace incomplete")

    def event(name):
        i=(int(m[name+"_tick"])-int(tick[0]))%2**32
        require(i<len(tick),"PVT event outside trace")
        return i

    pre, pre_end, before, start, arrive, tail, end=(event(name) for name in
        ("initial_hold_begin","initial_hold_end","start_before","start_after","arrival",
         "terminal_hold_begin","terminal_hold_end"))
    require(pre<pre_end<=before<=start<arrive<=tail<end,"PVT events out of order")
    x=w.encoder_position_raw.to_numpy()
    p=w.planner_position_watch.to_numpy()
    vp=w.planner_velocity_watch.to_numpy()
    first,target,last=slot["positions"]
    for begin,finish,point,duration in ((pre,pre_end,first,1000),(tail,end,last,slot["hold_ms"][-1])):
        z=x[begin:finish+1]
        require(len(z)>=20*duration and np.max(np.abs(z-point))<=10 and np.ptp(z)<=10 and
                np.max(np.abs(p[begin:finish+1]-point))<=2,"PVT endpoint or stable HOLD failed")
    require(np.max(np.abs(x[arrive:end+1]-last))<=10,"Final arrival lost tolerance")
    sign=1 if target>first else -1
    center=start+round(expected[3,0]*20)
    local=np.arange(center-1600,center+1601)
    require(local[0]>start and local[-1]<arrive,"Turn window incomplete")
    plan_apex=int(local[np.argmax(sign*p[local])])
    apex=int(local[np.argmax(sign*x[local])])
    require(abs(p[plan_apex]-target)<=1 and np.any(sign*vp[plan_apex-50:plan_apex]>0) and
            np.any(sign*vp[plan_apex+1:plan_apex+51]<0),"Card planning failed zero crossing")
    tolerance=15 if slot["family"]=="SB" else 10
    require(abs(x[apex]-target)<=tolerance and
            x.min()>=min(slot["positions"])-10 and x.max()<=max(slot["positions"])+10,
            "Measured position outside declared criterion")
    sample=np.arange(start+100,arrive-100,100)
    v=(x[sample+100]-x[sample-100])/10
    require(np.max(np.abs(v))<=50,"Velocity envelope exceeded")
    parts=(sign*v[sample<apex],-sign*v[sample>apex])
    require(all(len(a)>2 and np.any((a[:-1]>=.6)&(a[1:]>=.6)) and np.quantile(a,.95)>=.9*goal
                for a,goal in zip(parts,slot["speed"])),"Missing actual two-leg reversal or speed")
    legs=[]
    for i,(direction,begin,command,finish,h0,h1) in enumerate(
            ((sign,start,before,apex,apex,apex),(-sign,apex,apex,arrive,tail,end))):
        legs.append(dict(index=i+1,start=begin,pre_command=command,settled=finish,
                         hold_start=h0,hold_end=h1,direction=direction,peak=slot["speed"][i],
                         acc=slot["acc"][i],dec=slot["dec"][i],target=slot["positions"][i+1],
                         name=f"leg{i+1}"))
    return w,legs
