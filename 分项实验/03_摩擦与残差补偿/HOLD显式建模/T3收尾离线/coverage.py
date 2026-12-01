"""Audit frozen movement support and the native arrival event offline."""
from pathlib import Path
import numpy as np
import pandas as pd


def shift_near_arrival(g):
    result=pd.Series(False,index=g.index)
    for _,q in g.groupby("trace"):
        hold=q.phase.eq("hold")
        first=hold & ~hold.shift(fill_value=False)
        for age in q.loc[first,"time_s"]:
            result.loc[q.index] |= q.time_s.ge(age-.100001)&q.time_s.lt(age)
    return result


def motion_audit(data,out,frozen,measure,c):
    rows=[]
    count=[]
    metric=[]
    for label,g in data.items():
        g=g.copy().reset_index(drop=True)
        shaped,y,supported=frozen(g,"T1")
        if "T1_native" in g:
            assert np.nanmax(abs(g.T1-y))<1e-5
            assert np.array_equal(g.T1_native,supported)
            assert np.array_equal(g.T1_strict,g.candidate&supported)
        g["prediction"]=y
        g["native"]=supported
        g["strict"]=g.candidate&supported
        g["stop_100ms"]=shift_near_arrival(g)
        moving=g.phase.isin(("accelerate","cruise","brake","near_zero","startup"))
        # E grading treats the first three named phases as "loading".
        g["official_loading"]=g.phase.isin(("accelerate","cruise","brake"))
        v=g.v_pulse_s
        fitted_v=shaped.v_pulse_s
        dt=g.groupby("trace").card_tick_raw.diff().mod(2**32)
        w7=[]
        for i,q in g.groupby("trace",sort=False):
            x=q.x_pulse.to_numpy()
            v7,a7=c.prep.derivative(x,7)
            w7.append(pd.DataFrame(dict(v7=v7,a7=a7),index=q.index))
        alt=pd.concat(w7).reindex(g.index)
        # Match the frozen replay's F1-difference and derivative-consistency gates.
        speed_abs=v.abs()
        speed_alt=alt.v7.abs()
        f1_model=c.read(c.prep.FRICTION)["models"]["F1"]
        def f1(velocity):
            ans=np.full(len(g),np.nan)
            for sign in (1,-1):
                a,b=f1_model[str(sign)]
                u=velocity*sign
                m=u.between(2000,40000)&g.f1_position_valid
                ans[m]=a+b*u[m]/1000
            return ans
        consistency=(g.a_pulse_s2-alt.a7).abs().le(
            np.maximum(30000,.2*np.maximum(g.a_pulse_s2.abs(),alt.a7.abs()))) & (abs(f1(v)-f1(alt.v7))<5)
        alpha=lambda a:a.abs().lt(30000)|a.abs().between(390000,610000)
        flags=pd.DataFrame(dict(clock_or_derivative=~dt.eq(100)|~np.isfinite(v)|~np.isfinite(g.a_pulse_s2),
                                outside_F1_position=~g.f1_position_valid,
                                startup_or_near_zero=g.phase.isin(("startup","near_zero")) & speed_abs.lt(2000),
                                outside_F1_speed=~speed_abs.between(2000,40000),
                                short_ramp=g.short_ramp,
                                acceleration_baseline=~alpha(g.a_pulse_s2),
                                dual_window_inconsistent=~consistency,
                                S2_missing_history=~g.history_known|~np.isfinite(shaped.v_history)|~np.isfinite(shaped.still_history)
                                                   |~np.isfinite(shaped.time_since_stop),
                                S2_outside_F1_speed=~fitted_v.abs().between(2000,40000),
                                S2_acceleration=~alpha(shaped.a_pulse_s2),
                                replay_quality_gate=~g.candidate,
                                joint_support_unclassified=~g.strict),index=g.index)
        reasons=list(flags.columns)
        g["cause"]=np.select([~g.strict & flags[r] for r in reasons],reasons,default="valid")
        assert (g.loc[moving,"cause"].eq("valid")==g.loc[moving,"strict"]).all()
        g["edge_segment"]=np.where(g.stop_100ms,"stop_100ms",g.phase)
        g["position_program"]=np.rint(g.groupby("trace").x_pulse.transform("first")/500).astype(int)*500
        for label_scope,mask in (("motion",moving),("official_loading",g.official_loading)):
            q=g.loc[mask]
            groups=[("all",q),*((f"family:{k}",p) for k,p in q.groupby("family")),
                    *((f"phase:{k}",p) for k,p in q.groupby("phase"))]
            if label=="D-EXT":
                groups.extend((f"start:{k}",p) for k,p in q.groupby("position_program"))
                groups.extend((f"start:{k}:phase:{j}",p) for (k,j),p in q.groupby(["position_program","phase"]))
            for group,sub in groups:
                invalid=~sub.strict
                record=dict(dataset=label,scope=label_scope,group=group,total=len(sub),strict=int(sub.strict.sum()),
                            native=int(sub.native.sum()),invalid=int(invalid.sum()))
                rows.append(record)
                unique=sub.cause.value_counts()
                assert sum(int(unique.get(r,0)) for r in reasons)==record["invalid"]
                for reason in reasons:
                    count.append(dict(record,reason=reason,exclusive=int(unique.get(reason,0)),
                                      overlapping=int((flags.loc[sub.index,reason]&invalid).sum())))
        for phase,sub in [("all",g.loc[moving]),*((k,q) for k,q in g.loc[moving].groupby("phase")),
                          ("stop_100ms",g.loc[moving & g.stop_100ms])]:
            for model,y0 in (("mechanism",sub.m1_raw),("mechanism_S2",shaped.loc[sub.index,"m1_raw"]),("T1",sub.prediction)):
                metric.append(dict(dataset=label,phase=phase,model=model,**measure(sub,y0,sub.strict)))
    pd.DataFrame(rows).to_csv(out/"T3-2运动覆盖.csv",index=False)
    pd.DataFrame(count).to_csv(out/"T3-2失效归因.csv",index=False)
    pd.DataFrame(metric).to_csv(out/"T3-2同域分段误差.csv",index=False)


def boundary_audit(ext,g,out,fields):
    rows=[]
    pairs=[]
    g=g.loc[g.role.ne("boundary")]
    for trace,r in ext.ledger().items():
        if r["role"]=="boundary":
            continue
        path=ext.ROOT/next(k for k in r["inputs"] if k.endswith(".csv") and not k.endswith((".sdk.csv",".batches.csv")))
        w=pd.read_csv(path)
        meta=fields(path.with_suffix(".txt"))
        stamp=int(meta["approach_settled_tick"])
        first=int(w.card_tick_raw.iloc[0])
        arrival=(stamp-first)%2**32
        before=(int(meta["approach_after_tick"])-first)%2**32
        hod=(int(meta["hold_begin_tick"])-first)%2**32
        q=g.loc[g.trace.eq(trace)]
        idx=q.index[q.phase.eq("hold")][0]
        b,a=q.loc[idx-1],q.loc[idx]
        assert b.frame<arrival<=a.frame and b.frame+100==a.frame
        dt=(w.card_tick_raw.diff().dropna()%2**32)
        ix=np.arange(max(0,arrival-2100),min(len(w),arrival+2101))
        speed20=(w.encoder_position_raw-w.encoder_position_raw.shift(400))/20
        sampled=[]
        for step in (1,20,100):
            pre=((arrival-1)//step)*step
            post=((arrival+step-1)//step)*step
            assert pre<arrival<=post
            x=w.encoder_position_raw
            y=w.current_feedback_raw
            sampled.append(dict(trace=trace,resolution_us=step*50,pre_tick=int(pre),post_tick=int(post),
                                pre_ms=(pre-arrival)*.05,post_ms=(post-arrival)*.05,
                                position_before=x.iloc[pre],position_after=x.iloc[post],
                                current_before_raw=y.iloc[pre],current_after_raw=y.iloc[post],
                                delta_i_raw=y.iloc[post]-y.iloc[pre],
                                velocity_before_20ms_pulse_ms=speed20.iloc[pre],velocity_after_20ms_pulse_ms=speed20.iloc[post]))
        pairs.extend(sampled)
        nearest=q.loc[q.T1_strict.notna() & q.frame.lt(arrival),"frame"]
        first_hold=q.loc[q.T1_strict.notna() & q.frame.ge(arrival),"frame"]
        rows.append(dict(trace=trace,target=r["target"],speed=r["speed"],arrival_offset_tick=arrival,
                         commanded_to_arrival_ms=(arrival-before)*.05,
                         arrival_to_stable_begin_ms=(hod-arrival)*.05,
                         native_gaps=int((dt!=1).sum()),pre_phase=b.phase,post_phase=a.phase,
                         pre_original_v_pulse_s=b.v_pulse_s,post_original_v_pulse_s=a.v_pulse_s,
                         pre_s2_v_pulse_s=b.T1_v if "T1_v" in b else np.nan,
                         pre_original_a=b.a_pulse_s2,pre_short=bool(b.short_ramp),
                         pre_strict=bool(pd.notna(b.T1_strict)),post_strict=bool(pd.notna(a.T1_strict)),
                         post_static=bool(a.hold_zero),
                         last_valid_before_ms=(nearest.max()-arrival)*.05 if len(nearest) else None,
                         first_strict_hold_ms=(first_hold.min()-arrival)*.05 if len(first_hold) else None,
                         local_encoder_span_pulse=np.ptp(w.encoder_position_raw.iloc[ix])))
    pd.DataFrame(rows).to_csv(out/"T3-2到位跨界.csv",index=False)
    pd.DataFrame(pairs).to_csv(out/"T3-2原生及1ms5ms邻点.csv",index=False)

