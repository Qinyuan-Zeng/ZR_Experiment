"""R02: preserve isolated state glitches and recover fully captured trials."""
from pathlib import Path
import shutil
import sys
import time
from unittest.mock import patch

import resume_hold_pair_r02 as fix

h=fix.h
c=h.c


def evidence(file):
    f=h.q.fields(file)
    c.require(f.get("reason")=="not_idle_or_not_aligned" and abs(float(f["velocity_pulse_s"]))==20000 and
              f["enabled"]=="1" and f["mode"]=="2" and
              all(f[k]=="0" for k in ("fault","moving","limit_plus","limit_minus","planner","planned_velocity_pulse_s")) and
              abs(float(f["position_pulse"])-float(f["planned_pulse"]))<=2 and
              abs(float(f["following_error_pulse"]))<=2,"Non-isolated axis state failure")
    return float(f["position_pulse"])


def stable(folder,label,limits,original):
    x0=evidence(original)
    valid=[]
    positions=[x0]
    for i in range(1,11):
        time.sleep(.25)
        f=folder/f"{label}_verified_{i}.txt"
        c.require(not f.exists(),"Prior state verification files exist")
        try:
            x=c.state(h.EXE,f,limits)
        except ValueError:
            x=evidence(f)
            valid=[]
        else:
            valid.append((f,x))
        positions.append(x)
        c.require(max(positions)-min(positions)<=2,"Independent readback moved during rechecks")
        if len(valid)==3:
            return valid[-1]
    raise ValueError("Three independently ready snapshots unavailable")


def snapshot(folder,label,limits):
    file=folder/(label+".txt")
    try:
        x=c.state(h.EXE,file,limits)
    except ValueError:
        final,x=stable(folder,label,limits,file)
        file.rename(folder/(label+"_initial_rejected.txt"))
        shutil.copyfile(final,file)
        print(label,"stationary rechecks passed",flush=True)
    c.require(10490<=x<=21510,"Position outside transfer envelope")
    return x,float(h.q.fields(file)["planned_pulse"])


def recover(a):
    p=h.specification()
    f=h.ROOT/"protocol.json"
    c.require(c.c.read(f)==p and c.sha(f)==f.with_suffix(".sha256").read_text().strip(),"Seal changed")
    req=c.c.read(a/"request.json")
    item=next(t for t in p["trials"] if t["id"]==req["id"] and t["route"]==req["route"])
    c.require(req["protocol_sha"]==c.sha(f) and item["id"] not in h.ledger(p) and
              c.c.read(a/"exit.json")["returncode"]==0,"Original capture incomplete")
    *_,detail=h.quality(a,item["route"],p["routes"][item["route"]],item)
    _,x=stable(a,"post_recovery",p["limits"],a/"post.txt")
    c.require(abs(x-16500)<=2,"Wrong postcheck endpoint")
    c.write_new(a/"accepted.json",dict(id=item["id"],**detail,unit_fix_sha=c.sha(Path(fix.__file__)),
                hashes={f.name:c.sha(f) for f in a.iterdir()},
                recovery="Three stationary checks passed; original native capture and rejected snapshot retained"))
    print(item["id"],"accepted without repeat",detail,flush=True)


if __name__=="__main__":
    fix.install_quality()
    if sys.argv[1]=="recover":
        with c.locked(h.ROOT),c.locked(c.ROOT/"manifest/formal_a","hardware.lock"):
            recover(h.ROOT/"attempts"/c.identifier(sys.argv[2]))
    else:
        with patch.object(h.q,"snapshot",side_effect=snapshot):
            h.main()
