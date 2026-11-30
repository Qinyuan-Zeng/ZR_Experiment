"""Recheck an E02 post-state without reopening a completed TRAP trial."""
import sys
import time

import run_closeout_e02 as e
from resume_closeout_s02 import state as recheck_state

c=e.c


def recover(attempt):
    p=e.frozen()
    file=e.ROOT/"protocol.json"
    c.require(c.sha(file)==file.with_suffix(".sha256").read_text().strip() and c.c.read(file)==p,"E02 seal changed")
    a=e.ROOT/"attempts"/c.identifier(attempt)
    req=c.c.read(a/"request.json")
    slot=req["slot"]
    target=slot["positions"][-1]
    c.require(slot in p["trials"] and slot["family"]!="E2" and
              req["protocol_sha256"]==c.sha(file) and c.c.read(a/"exit.json")["returncode"]==0,"Incomplete trial")
    known,_=e.ledger(e.ROOT,p)
    c.require(slot["id"] not in known and not (e.ROOT/"score_started.json").exists(),"Trial already closed")
    bad=e.q.fields(a/"post.txt")
    c.require(bad["reason"]=="not_idle_or_not_aligned" and abs(float(bad["velocity_pulse_s"]))==20000 and
              abs(float(bad["position_pulse"])-target)<=2 and
              all(bad[k]=="0" for k in ("fault","moving","limit_plus","limit_minus","planner","planned_velocity_pulse_s")) and
              bad["mode"]=="2" and bad["enabled"]=="1","Not the isolated speed readback case")
    raw=c.HERE/"E/data/raw"/p["id"]/a.name/slot["id"]
    c.capture(raw,slot)
    checked=[]
    for i in range(3):
        time.sleep(.25)
        f=a/f"post_recovery_{i+1}.txt"
        c.require(not f.exists(),"Recheck evidence already exists")
        x=recheck_state(c.executable("E"),f,p["limits"])
        c.require(abs(x-target)<=2,"Stopped position disagrees with trial endpoint")
        checked.append(x)
    c.require(max(checked)-min(checked)<=2,"Position changed during independent recheck")
    inputs=[raw.with_suffix(ext) for ext in (".csv",".txt",".sdk.csv",".batches.csv")]
    inputs.extend([raw.parent/"guard.csv",*(f for f in a.iterdir() if f.is_file())])
    c.write_new(a/"accepted.json",dict(id=slot["id"],session=req["session"],prefix=str(raw),
                inputs={str(f):c.sha(f) for f in inputs},recovery="Prior native success, frozen waveform replay, and three independent stationary state rechecks. No additional trial motion."))
    print(slot["id"],"accepted without repeat",flush=True)


if __name__=="__main__":
    with c.locked(e.ROOT),c.locked(c.ROOT/"manifest/formal_a","hardware.lock"):
        recover(sys.argv[1])
