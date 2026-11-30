"""Correct Watch velocity units and resume the frozen 02 acquisition."""
import argparse
import inspect
from pathlib import Path
from unittest.mock import patch

import run_hold_pair_pvt_r02 as h

OLD='        planned=w.planner_velocity_watch.to_numpy()[grid]'
NEW='''        # Native Watch PRF_VEL is pulse per 50 us controller cycle.
        planned=w.planner_velocity_watch.to_numpy()[grid]*20
        displacement_rate=(z[grid+100]-z[grid-100])/10
        plateau=(sign*planned>=speed-.02)&(sign*displacement_rate>=speed-.1)
        c.require(plateau.sum()>5 and np.median(np.abs(planned[plateau]-displacement_rate[plateau]))<.1,
                  "Watch velocity scale failed independent planner-position verification")'''


def install_quality():
    source=inspect.getsource(h.quality)
    h.c.require(source.count(OLD)==1,"Frozen replay source mismatch")
    exec(compile(source.replace(OLD,NEW),str(Path(__file__)),"exec"),h.__dict__)


def recover(attempt):
    c=h.c
    p=h.specification()
    f=h.ROOT/"protocol.json"
    c.require(c.c.read(f)==p and c.sha(f)==f.with_suffix(".sha256").read_text().strip(),"Protocol changed")
    a=h.ROOT/"attempts"/c.identifier(attempt)
    req=c.c.read(a/"request.json")
    t=next(x for x in p["trials"] if x["id"]==req["id"] and x["route"]==req["route"])
    c.require(req["protocol_sha"]==c.sha(f) and c.c.read(a/"exit.json")["returncode"]==0 and
              req["id"] not in h.ledger(p),"Invalid existing capture")
    c.require(h.q.fields(a/"post.txt")["ready"]=="1","Missing independent postcheck")
    _,_,_,details=h.quality(a,t["route"],p["routes"][t["route"]],t)
    c.write_new(a/"accepted.json",dict(id=t["id"],**details,unit_fix_sha=c.sha(Path(__file__)),
                hashes={f.name:c.sha(f) for f in a.iterdir()}))
    print(t["id"],details,"accepted without repeated motion",flush=True)


if __name__=="__main__":
    install_quality()
    import sys
    if sys.argv[1]=="recover":
        with h.c.locked(h.ROOT):
            recover(sys.argv[2])
    else:
        h.main()
