"""Offline acquisition regression. Never starts card or motion."""
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import pandas as pd

import dev_capture as d
from dev_plan import make_plan


def synthetic(folder, trial):
    pre,end_pre,when,start,arrive,tail,end=100,20100,20110,20111,32111,32211,52211
    n=end+100
    x=np.r_[np.full(start,trial["start"]),np.round(np.linspace(trial["start"],trial["target"],arrive-start+1)),
            np.full(n-arrive-1,trial["target"])]
    frames=np.arange(n)
    data=pd.DataFrame(dict(zip(d.RAW_COLUMNS,[frames,(2**32-1000+frames)%2**32,x,
                                                 np.full(n,40),x,np.zeros(n)])))
    data.to_csv(folder/"watch.csv",index=False)
    pd.DataFrame(dict(column=range(1,6),count=n,rc=0)).to_csv(folder/"watch_batches.csv",index=False)
    meta=dict(schema="v2_dev_watch_v1",slot_id=trial["id"],backend="TRAP",watch_contiguous=1,
              motion_complete=1,cleanup_ok=1,pvt_mode_unrestored=0,core_period_ns=50000,
              preceding_transfer_direction=1,start_pulse=trial["start"],target_pulse=trial["target"],
              hold_ms=1000,approach_target_readback_pulse=trial["target"],
              approach_speed_readback_pulse_ms=trial["speed"])
    meta["GTN_Close.rc"]=0
    keys=("setup_hold_begin","setup_hold_end","approach_before","approach_after",
          "approach_settled","hold_begin","hold_end")
    for name,i in zip(keys,(pre,end_pre,when,start,arrive,tail,end)):
        meta[name+"_tick"]=(2**32-1000+i)%2**32
    (folder/"native.txt").write_text("\n".join(f"{k}={v}" for k,v in meta.items()),encoding="ascii")
    result=d.check_watch(folder,trial)
    assert result["frames"]==n and result["event_frames"]["hold_end"]==end
    data.loc[start,"card_tick_raw"]-=1
    data.to_csv(folder/"watch.csv",index=False)
    try:
        d.check_watch(folder,trial)
    except ValueError as e:
        assert "tick gap" in str(e)
    else:
        raise AssertionError("Missing tick must reject capture")


def resume_test(folder, rows):
    call_order=[]
    rests=[]
    def one(directory, trial, ph, launch, prior, uid):
        key=trial["id"]
        call_order.append(key)
        accepted=key!=rows[1]["id"] or call_order.count(key)>1
        attempt=directory/"attempts"/f"attempt-{len(call_order):04d}"
        attempt.mkdir(parents=True)
        r=dict(trial_id=key,group=trial["group"],role=trial["role"],session=trial["session"],
               accepted=accepted,protocol_sha256=ph,attempt=attempt.name,files={},
               actual_session_id=uid,launch_id=launch,
               metrics=dict(frames=1,measured_peak_mm_s=2,hold_span_pulse=0,flags=[]))
        d.save(attempt/"verdict.json",r)
        return r,None
    with patch.object(d,"MANIFEST",folder/"manifest"),patch.object(d,"HARDWARE",folder), \
         patch.object(d,"preview"),patch.object(d,"one_trial",side_effect=one), \
         patch.object(d,"interblock_rest",side_effect=lambda *args:rests.append(True)):
        spec=dict(sessions={"S1":rows})
        d.run_session("S1",spec)
        expected=[t["id"] for t in rows]
        assert set(call_order)==set(expected)
        assert call_order[:3]==expected[:3] and call_order[3:5]==[expected[1],expected[3]]
        assert call_order.count(expected[1])==2 and len(rests)==1
        count=len(call_order)
        d.run_session("S1",spec)
        assert len(call_order)==count and len(rests)==1


def main():
    plan=make_plan()
    rows=[t for slots in plan.values() for t in slots]
    assert [len(r) for r in plan.values()]==[58,58,57,57,40]
    assert all(t["role"]==("tune" if t["session"]=="S5" else "fit") for t in rows)
    a=[t for t in rows if t["group"]=="A"]
    assert Counter(t["target"] for t in a)=={10000:10,22000:60}
    b=[t for t in rows if t["group"]=="B"]
    cells=Counter((t["target"],t["speed"],t["target"]>t["start"]) for t in b)
    assert len(cells)==48 and all(n==(3 if k[2] else 2) for k,n in cells.items())
    assert Counter(t["condition"] for t in plan["S5"])=={f"D1-{i:02d}":5 for i in range(1,9)}
    assert all(t["target"] not in (12000,16000,19500) and t["speed"] not in (7.5,12.5,17.5) for t in rows)
    assert len({tuple(tuple(k) for k in t["knots"]) for t in rows if t["group"]=="C1"})==25
    for slots in plan.values():
        for block in (1,2):
            sub=[t for t in slots if t["block"]==block]
            assert sub[0]["anchor"]=="start" and sub[-1]["anchor"]=="end"
    with TemporaryDirectory() as tmp:
        folder=Path(tmp)
        synthetic(folder,a[0])
        slots=plan["S1"]
        resume_test(folder,slots[:3]+[t for t in slots if t["block"]==1][-1:]+
                    [t for t in slots if t["block"]==2][::sum(t["block"]==2 for t in slots)-1])
    print("Matrix, 32-bit Watch clock wrap, missing frames, offline quality retry and resume passed.")


if __name__=="__main__":
    main()

