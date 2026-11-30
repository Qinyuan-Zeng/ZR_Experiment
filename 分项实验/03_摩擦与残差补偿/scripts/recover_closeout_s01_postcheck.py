"""Recover a completed S01 S-A/H capture after an isolated postcheck velocity sample."""
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "收尾与E"))
import controller as c


def recover(name):
    path = c.directory("supplement")
    a = path / "attempts" / c.identifier(name)
    with c.locked(path), c.locked(c.ROOT/"manifest/formal_a", "hardware.lock"):
        p = c.verify(path)
        known, _ = c.ledger(path,p)
        request = c.c.read(a/"request.json")
        slot = request["slot"]
        c.require(slot in p["trials"] and slot["family"] in ("SA","H") and slot["id"] not in known and
                  request["protocol_sha256"] == c.sha(path/"protocol.json") and
                  request["session"] == c.c.read(path/"site_authorization.json")["session"],
                  "Recovery scope mismatch")
        c.require(c.c.read(a/"exit.json")["returncode"]==0,"Original capture incomplete")
        f=a/"post.txt"
        fields=dict(line.split("=",1) for line in f.read_text().splitlines() if "=" in line)
        target=slot["positions"][-1]
        c.require(fields["reason"]=="not_idle_or_not_aligned" and fields["ready"]=="0" and
                  fields["enabled"]=="1" and fields["mode"]=="2" and
                  all(fields[k]=="0" for k in ("moving","fault","limit_plus","limit_minus","planner","planned_velocity_pulse_s")) and
                  abs(float(fields["position_pulse"])-target)<=10 and
                  abs(float(fields["planned_pulse"])-target)<=1 and float(fields["velocity_pulse_s"])!=0,
                  "Postcheck was not an isolated velocity gate")
        raw=c.HERE/"supplement/data/raw"/p["id"]/a.name/slot["id"]
        c.capture(raw,slot)
        checks=[]
        for i in range(3):
            time.sleep(.25)
            f=a/f"post_recheck_{i+1}.txt"
            c.require(not f.exists(),"Prior recovery evidence exists")
            position=c.state(c.executable("supplement"),f,p["limits"])
            c.require(abs(position-target)<=10,"Recheck failed terminal position")
            checks.append((f,position))
        vals=[position for _,position in checks]
        c.require(max(vals)-min(vals)<=2,"Recheck positions are unstable")
        paths=[raw.with_suffix(ext) for ext in (".csv",".txt",".sdk.csv",".batches.csv")]
        paths.extend([raw.parent/"guard.csv",a/"pre.txt",a/"post.txt",a/"request.json",
                      a/"request.txt",a/"exit.json",a/"native.txt",*(f for f,_ in checks)])
        c.write_new(a/"accepted.json",dict(id=slot["id"],session=request["session"],
            prefix=str(raw),inputs={str(f):c.sha(f) for f in paths},
            recovery_script_sha=c.sha(Path(__file__)),
            recovery="Original sweep passed frozen replay. The original postcheck is retained; three independent subsequent postchecks passed the same readiness criteria. No intervening commanded motion."))
        print(f"{len(known)+1}/{len(p['trials'])} accepted after independent postcheck recovery",flush=True)


if __name__=="__main__":
    recover(sys.argv[1])
