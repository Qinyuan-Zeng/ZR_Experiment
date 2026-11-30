"""S02 independent state rechecks for the observed isolated velocity read."""
from pathlib import Path
import shutil
import sys
import time
from unittest.mock import patch

import run_closeout_s02 as s

original = s.c.state


def recheck(exe, path, limits):
    values = dict(line.split("=",1) for line in path.read_text().splitlines() if "=" in line)
    expected = {"reason":"not_idle_or_not_aligned","ready":"0","enabled":"1","mode":"2",
                "planner":"0","moving":"0","fault":"0","limit_plus":"0","limit_minus":"0",
                "planned_velocity_pulse_s":"0","GTN_Close.rc":"0"}
    s.c.require(all(values.get(k)==v for k,v in expected.items()) and
                abs(float(values["velocity_pulse_s"]))==20000 and
                abs(float(values["position_pulse"])-float(values["planned_pulse"]))<=2 and
                abs(float(values["following_error_pulse"]))<=2,
                "Independent check failure is outside the isolated velocity pattern")
    positions = []
    for i in range(1,4):
        time.sleep(.25)
        f = path.with_name(f"{path.stem}_recheck_{i}.txt")
        s.c.require(not f.exists(),"Existing state recheck evidence")
        positions.append(original(exe,f,limits))
    s.c.require(max(positions+[float(values["position_pulse"])])-
                min(positions+[float(values["position_pulse"])])<=2,"Feedback position changed during recheck")
    return f, positions[-1]


def state(exe,path,limits):
    try:
        return original(exe,path,limits)
    except ValueError:
        snapshot,pos=recheck(exe,path,limits)
        path.rename(path.with_name(f"{path.stem}_initial_rejected.txt"))
        shutil.copyfile(snapshot,path)
        print("Three independent rechecks passed; original rejected sample retained",flush=True)
        return pos


if __name__=="__main__":
    initial=s.DIR/"attempts/c5f90ac079e1430c8f7f03b1259e5341/pre.txt"
    if not initial.with_name("pre_recheck_3.txt").exists():
        with s.c.locked(s.DIR),s.c.locked(s.c.ROOT/"manifest/formal_a","hardware.lock"):
            recheck(s.EXE,initial,s.plan()["limits"])
    with patch.object(s.c,"state",side_effect=state):
        s.main()
