"""Run the blocked matched HOLD history diagnostic outside the formal E dataset."""
import argparse
from pathlib import Path
import subprocess
from unittest.mock import patch
from uuid import uuid4

import run_closeout_e02 as e
from closeout_pvt_replay import np, pd
from replay import candidate_tables, grid_trace

c,q=e.c,e.q
ID="Z-HOLD-PAIR-02"
ROOT=c.HERE/"hold_pair_diagnostic"/ID
EXE=c.ROOT/"bin/x64/Release/hold_pair_pvt_r02/ZRFrictionCurrent.exe"
ORDER=(("DP","CN","CP","DN"),("CP","DN","DP","CN"),("DN","CP","CN","DP"))
ROUTES={"DP":[11500,16500],"CP":[21500,11500,16500],
        "DN":[21500,16500],"CN":[11500,21500,16500]}
WINDOWS=((0,.2),(.2,1),(1,2),(2,3))


def specification():
    ep=e.ROOT/"protocol.json"
    p=c.c.read(ep)
    c.require(c.sha(ep)==ep.with_suffix(".sha256").read_text().strip() and p["candidate"]=="T1" and
              p["candidate_sha256"]==c.sha(c.weight("T1")) and
              all(c.sha(f)==h for f,h in p["protected"].items()),"E02 or T1 freeze changed")
    routes={}
    for name,pos in ROUTES.items():
        text=subprocess.check_output([str(EXE),"--plan",name],text=True)
        k=np.loadtxt(text.splitlines(),delimiter=",",skiprows=1)
        d=np.sign(pos[-1]-pos[-2])
        n=len(pos)-1
        c.require(k.shape==(3*n+1,3) and np.isfinite(k).all() and k[0,0]==0 and
                  np.all(np.diff(k[:,0])>0),"Invalid PVT program")
        np.testing.assert_array_equal(k[::3,1],pos)
        np.testing.assert_array_equal(k[::3,2],0)
        np.testing.assert_allclose(np.diff(k[:,1]),np.diff(k[:,0])*(k[1:,2]+k[:-1,2])/2,atol=1e-8)
        np.testing.assert_allclose(k[-4:,2],[0,d*12,d*12,0])
        np.testing.assert_allclose(np.diff(k[-4:,2])/np.diff(k[-4:,0])*1000,[d*400,0,-d*400])
        if n==2:
            np.testing.assert_allclose(k[1:3,2],[-d*38,-d*38])
            np.testing.assert_allclose(np.diff(k[:4,2])/np.diff(k[:4,0])*1000,[-d*600,0,d*600])
        routes[name]=dict(positions=pos,knots=k.tolist(),direction=int(d),history="continuous" if n==2 else "direct")
    for direct,turn in (("DP","CP"),("DN","CN")):
        a=np.asarray(routes[direct]["knots"])
        b=np.asarray(routes[turn]["knots"])[-4:].copy()
        b[:,0]-=b[0,0]
        np.testing.assert_allclose(a,b,rtol=0,atol=1e-9)
    files=[Path(__file__),Path(__file__).with_name("build_hold_pair_pvt_r02.ps1"),
           EXE,EXE.with_name("gts.dll"),ep,e.SELECT,
           *(c.ROOT/"obj/x64/Release/hold_pair_pvt_r02"/f for f in ("hold_pair_pvt.cpp","pair_backend.cpp"))]
    o=p["limits"]
    need=o["reserve"]+o["follow"]+10+50*o["response"]+50**2/(2*o["stop"])
    c.require(min(11500-o["lo"],o["hi"]-21500)>=need,"Stopping margin invalid")
    table=[dict(id=f"R{i}-{name}",block=i,route=name) for i,row in enumerate(ORDER,1) for name in row]
    return dict(id=ID,limits=o,table=p["table"],routes=routes,trials=table,candidate="T1", terminal_hold_extra_wait_ms=1800,
                protected={str(f):c.sha(f) for f in files})


def quality(folder, name, spec, trial):
    m=q.fields(folder/"native.txt")
    c.require(m["route"]==name and m["outcome"]=="complete" and
              all(m[key]=="1" for key in ("watch_contiguous","trap_restored","pvt_loop")),
              "PVT acquisition incomplete")
    k=np.asarray(spec["knots"])
    np.testing.assert_allclose([list(map(float,m[f"knot_{i}"].split(","))) for i in range(len(k))],k)
    w=pd.read_csv(folder/"watch.csv")
    frames=np.arange(len(w))
    ticks=w.card_tick_raw.to_numpy(dtype=np.int64)
    c.require(len(w)>80000 and np.isfinite(w.to_numpy(float)).all() and np.array_equal(w.frame,frames)
              and np.array_equal((ticks-ticks[0])%2**32,frames),"Watch incomplete")
    b=pd.read_csv(folder/"watch_batches.csv")
    c.require(b.column.to_list()==[1,2,3,4,5] and b.rc.eq(0).all() and b["count"].eq(len(w)).all(),
              "Watch batch columns disagree")
    def ev(key):
        n=(int(m[key+"_tick"])-int(ticks[0]))%2**32
        c.require(n<len(w),"Event outside Watch")
        return n
    pre,pre_end,before,start,arrival,tail,end=(ev(key) for key in
        ("initial_hold_begin","initial_hold_end","start_before","start_after","arrival",
         "terminal_hold_begin","terminal_hold_end"))
    c.require(pre<pre_end<=before<=start<arrival<=tail<end,"Events out of order")
    x=w.encoder_position_raw.to_numpy()
    z=w.planner_position_watch.to_numpy()
    p=spec["positions"]
    c.require(x.min()>=min(p)-10 and x.max()<=max(p)+10,"Feedback outside route")
    for a,b,point,n in ((pre,pre_end,p[0],20000),(tail,end,16500,60000)):
        c.require(b-a+1>=n and np.ptp(x[a:b+1])<=10 and np.max(np.abs(x[a:b+1]-point))<=10 and
                  np.max(np.abs(z[a:b+1]-point))<=2,"HOLD qualification failed")
    d=spec["direction"]
    apex=None
    starts=[start]
    speeds=[12]
    acc=[400]
    if len(p)==3:
        middle=start+round(k[3,0]*20)
        region=np.arange(middle-1600,middle+1601)
        i=int(region[np.argmin(d*x[region])])
        j=int(region[np.argmin(d*z[region])])
        v=w.planner_velocity_watch.to_numpy()
        c.require(abs(x[i]-p[1])<=40 and abs(z[j]-p[1])<=1 and
                  np.any(d*v[j-50:j]<0) and np.any(d*v[j+1:j+51]>0),"Continuous turn qualification failed")
        apex=float(x[i])
        starts.append(i)
        speeds.insert(0,38)
        acc.insert(0,600)
    ends=starts[1:]+[arrival]
    legs=[]
    peaks=[]
    for i,(a,b,speed,rate) in enumerate(zip(starts,ends,speeds,acc)):
        sign=d if i==len(starts)-1 else -d
        grid=np.arange(a+100,b-100,100)
        native=(x[grid+100]-x[grid-100])/10
        planned=w.planner_velocity_watch.to_numpy()[grid]
        stable=sign*planned>=speed-.02
        c.require(stable.sum()>5 and np.max(np.abs(native))<=50 and
                  np.quantile(sign*native[stable],.95)>=.9*speed,"Leg speed qualification failed")
        peaks.append(float(np.median(sign*native[stable])))
        legs.append(dict(index=i+1,start=a,pre_command=before if i==0 else a,settled=b,
                         hold_start=tail if b==arrival else b,hold_end=end if b==arrival else b,
                         direction=sign,peak=speed,acc=rate,dec=rate,target=p[i+1],name=f"leg{i+1}"))
    slot=dict(id=trial["id"],family="E2")
    return w,legs,slot,dict(terminal_speed_median=peaks[-1],apex_pulse=apex,frames=len(w),
                            terminal_travel_pulse=abs(float(x[starts[-1]])-16500))


def ledger(plan):
    valid={}
    for file in ROOT.glob("attempts/*/accepted.json"):
        a=c.c.read(file)
        c.require(a["id"] not in valid and all(c.sha(file.parent/k)==v for k,v in a["hashes"].items()),
                  "Duplicate or altered data")
        valid[a["id"]]=file.parent
    c.require(set(valid)<={t["id"] for t in plan["trials"]},"Wrong trial ID")
    return valid


def run(p):
    c.require(input(f"Confirm site and scope. Type {ID}: ").strip()==ID,"Site confirmation missing")
    with c.locked(ROOT),c.locked(c.ROOT/"manifest/formal_a","hardware.lock"),patch.object(q,"EXE",EXE):
        done=ledger(p)
        if not (ROOT/"authorization.json").exists():
            c.write_new(ROOT/"authorization.json",dict(protocol=ID,session=ID,confirmed_site_in_chat=True))
        for item in p["trials"]:
            if item["id"] in done:
                continue
            name=item["route"]
            spec=p["routes"][name]
            folder=ROOT/"attempts"/uuid4().hex
            folder.mkdir(parents=True)
            c.write_new(folder/"request.json",dict(**item,protocol_sha=c.sha(ROOT/"protocol.json")))
            o=p["limits"]
            (folder/"limits.txt").write_text(" ".join(map(str,[*(o[k] for k in ("lo","hi","reserve","follow","stop","response")),p["table"]]))+"\n",encoding="ascii")
            target=spec["positions"][0]
            x,z=q.snapshot(folder,"before_transfer",o)
            if abs(x-target)>2 or abs(z-target)>1:
                rc=None
                try:
                    rc=subprocess.call([str(EXE),"--transfer",name,str(folder)])
                finally:
                    c.write_new(folder/"transfer_exit.json",dict(returncode=rc))
                    q.snapshot(folder,"after_transfer",o)
                c.require(rc==0,"Transfer failed")
            x,z=q.snapshot(folder,"pre",o)
            c.require(abs(x-target)<=2 and abs(z-target)<=1,"First PVT knot not ready")
            rc=None
            try:
                rc=subprocess.call([str(EXE),"--capture",name,str(folder)])
            finally:
                c.write_new(folder/"exit.json",dict(returncode=rc))
                x,z=q.snapshot(folder,"post",o)
            c.require(rc==0 and abs(x-16500)<=10,"Native capture or stationary endpoint failed")
            *_,details=quality(folder,name,spec,item)
            c.write_new(folder/"accepted.json",dict(id=item["id"],**details,
                         hashes={f.name:c.sha(f) for f in folder.iterdir()}))
            print(item["id"],details,flush=True)


def analysis(p):
    data=ledger(p)
    c.require(len(data)==12,"All twelve distinct trial records required")
    frames=[]
    stats=[]
    native=[]
    for trial in p["trials"]:
        name=trial["route"]
        spec=p["routes"][name]
        w,legs,slot,details=quality(data[trial["id"]],name,spec,trial)
        t,_=grid_trace(w,slot,ID,legs)
        t=candidate_tables(t,["T1"])
        t=t.loc[t.phase.eq("hold")].copy()
        t["measured_minus_ip_raw"]=t.current_raw-t.ip_raw
        t["nn_raw"]=t.T1-t.m1_raw
        t["error_raw"]=t.current_raw-t.T1
        meta=dict(trial=trial["id"],block=trial["block"],route=name,direction=spec["direction"],history=spec["history"])
        native.append(dict(**meta,**details))
        for key,v in meta.items():
            t[key]=v
        frames.append(t)
        for lo,hi in WINDOWS:
            g=t[t.hold_age_s.ge(lo)&t.hold_age_s.lt(hi)]
            v=g[g.T1_strict]
            c.require(len(v)>0,"Empty frozen T1 HOLD window")
            c.require(np.allclose(v.ip_raw,v.m1_raw),"Unexpected non-position mechanism on supported HOLD")
            stats.append(dict(**meta,start_s=lo,end_s=hi,frames=len(g),strict_frames=len(v),
                measured_minus_ip_raw=v.measured_minus_ip_raw.mean(),nn_raw=v.nn_raw.mean(),
                error_raw=v.error_raw.mean(),rmse_raw=np.sqrt(np.mean(v.error_raw**2)),
                p95_raw=np.quantile(np.abs(v.error_raw),.95)))
    table=pd.DataFrame(stats)
    metrics=["measured_minus_ip_raw","nn_raw","error_raw","rmse_raw","p95_raw"]
    group=table.groupby(["direction","history","start_s","end_s"])[metrics].agg(["mean","std"])
    group.columns=["_".join(x) for x in group.columns]
    piv=table.pivot(index=["block","direction","start_s","end_s"],columns="history",values=metrics[:3])
    paired=pd.DataFrame({k:piv[k]["continuous"]-piv[k]["direct"] for k in metrics[:3]}).reset_index()
    pairs=paired.groupby(["direction","start_s","end_s"])[metrics[:3]].agg(["mean","std"])
    pairs.columns=["_".join(x) for x in pairs.columns]
    dest=ROOT/"analysis"
    dest.mkdir()
    for name,frame in (("per_trial_windows.csv",table),("group_repeatability.csv",group.reset_index()),
                       ("paired_differences.csv",paired),("paired_summary.csv",pairs.reset_index()),
                       ("motion_match.csv",pd.DataFrame(native)),("hold_waveforms.csv.gz",pd.concat(frames,ignore_index=True))):
        frame.to_csv(dest/name,index=False,encoding="utf-8-sig")
    print(pairs.round(3).to_string())


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("op",choices=("freeze","run","pending","analyze"))
    args=parser.parse_args()
    p=specification()
    f=ROOT/"protocol.json"
    if args.op=="freeze":
        ROOT.mkdir(parents=True)
        c.write_new(f,p)
        f.with_suffix(".sha256").write_text(c.sha(f)+"\n",encoding="ascii")
        print(ID,p["routes"])
        return
    c.require(c.c.read(f)==p and c.sha(f)==f.with_suffix(".sha256").read_text().strip(),"Diagnostic seal changed")
    if args.op=="run":
        run(p)
    elif args.op=="analyze":
        analysis(p)
    else:
        print("Accepted",sorted(ledger(p)))


if __name__=="__main__":
    main()
