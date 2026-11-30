"""Offline PVT preview and continuity checks, with no controller connection."""
from pathlib import Path
import subprocess
import tempfile

from closeout_pvt_replay import capture_pvt, np, pd
from evaluate import reconstruct
from turn_probe import planned, route, ROUTES

exe = Path(__file__).resolve().parents[1] / "bin/x64/Release/closeout_pvt/ZRFrictionCurrent.exe"


def test(name):
    text = subprocess.check_output([str(exe), "--plan", name], text=True)
    k = np.loadtxt(text.splitlines(), delimiter=",", skiprows=1)
    np.testing.assert_allclose(k, planned(name), rtol=0, atol=1e-9)
    slot = route(name)
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp)
        start, first, last = 20100, slot["positions"][0], slot["positions"][-1]
        q = np.minimum(np.arange(int(np.ceil(k[-1,0]*20))+1)*.05,k[-1,0])
        i = np.searchsorted(k[:,0],q,side="right").clip(1,6)-1
        dt = q-k[i,0]
        a = np.diff(k[:,2])/np.diff(k[:,0])
        x = k[i,1]+dt*k[i,2]+.5*a[i]*dt**2
        v = k[i,2]+a[i]*dt
        arrive = start+len(q)+100
        end = arrive+20*slot["hold_ms"][-1]
        x = np.r_[np.full(start,first),x,np.full(end+1-start-len(q),last)]
        v = np.r_[np.zeros(start),v,np.zeros(end+1-start-len(q))]
        n = np.arange(len(x))
        ticker = 2**32-73
        raw = pd.DataFrame(dict(frame=n,card_tick_raw=(ticker+n)%2**32,encoder_position_raw=np.rint(x),
                               current_feedback_raw=500,planner_position_watch=x,planner_velocity_watch=v))
        raw.to_csv(p/"watch.csv",index=False)
        pd.DataFrame(dict(column=np.arange(1,6),rc=0,count=len(x))).to_csv(p/"watch_batches.csv",index=False)
        pd.DataFrame(dict(host_begin_us=np.arange(4),rc_velocity=0)).to_csv(p/"sdk_velocity.csv",index=False)
        events = dict(initial_hold_begin=0,initial_hold_end=20000,start_before=start-1,start_after=start,
                      arrival=arrive,terminal_hold_begin=arrive,terminal_hold_end=end)
        m = dict(route=name,outcome="complete",trap_restored=1,watch_contiguous=1,pvt_loop=1)
        m.update({key+"_tick":(val+ticker)%2**32 for key,val in events.items()})
        m.update({f"knot_{idx}":",".join(map(str,val)) for idx,val in enumerate(k)})
        (p/"native.txt").write_text("".join(f"{key}={val}\n" for key,val in m.items()))
        watch,legs = capture_pvt(p,slot,name,k)
        assert legs[0]["hold_end"]==legs[1]["start"]
        t,_ = reconstruct([(slot,"synthetic",watch,legs)])
        assert len(t)>0
        raw.drop(index=start+30).to_csv(p/"watch.csv",index=False)
        try:
            capture_pvt(p,slot,name,k)
        except ValueError as exc:
            assert str(exc)=="Incomplete Watch trace"
        else:
            raise AssertionError("Dropped frame accepted")
        print(name,len(t),"end-to-end continuity passed; missing frame rejected")


if __name__=="__main__":
    for route_name in ROUTES:
        test(route_name)
