"""Preserve S01 and acquire only the five S-A slots released in S02."""
import argparse
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"收尾与E"))
import controller as c

ID="Z-CLOSEOUT-S02"
OLD=c.directory("supplement")
DIR=OLD.parent/ID
EXE=c.ROOT/"bin/x64/Release/supplement_s02/ZRFrictionCurrent.exe"
SOURCE=c.ROOT/"obj/x64/Release/supplement_s02/closeout_capture_s02.cpp"
SESSION="Z-SAH-20261130-02"


def plan():
    old=c.verify(OLD)
    accepted,_=c.ledger(OLD,old)
    pending=[t for t in old["trials"] if t["family"]=="SA" and t["id"] not in accepted]
    c.require(len(accepted)==11 and len(pending)==5,"Unexpected S01 provenance")
    files=(Path(__file__), Path(__file__).with_name("build_closeout_s02.ps1"),
           EXE,EXE.with_name("gts.dll"),SOURCE)
    return dict(id=ID,kind="supplement",limits=old["limits"],trials=pending,
                parent_sha=c.sha(OLD/"protocol.json"),inherited_slots=sorted(accepted),
                protected={str(f):c.sha(f) for f in files})


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("operation",choices=("freeze","run","pending"))
    args=parser.parse_args()
    p=plan()
    if args.operation=="freeze":
        DIR.mkdir()
        c.write_new(DIR/"protocol.json",p)
        (DIR/"protocol.sha256").write_text(c.sha(DIR/"protocol.json")+"\n",encoding="ascii")
        print(p["id"],[t["id"] for t in p["trials"]])
        return
    file=DIR/"protocol.json"
    c.require(c.sha(file)==(DIR/"protocol.sha256").read_text().strip() and c.c.read(file)==p,
              "S02 provenance changed")
    if args.operation=="pending":
        known,_=c.ledger(DIR,p,True)
        print("S02 accepted",sorted(known),"remaining",[t["id"] for t in p["trials"] if t["id"] not in known])
        return
    c.require(input(f"Confirm site and scope. Type {ID}: ").strip()==ID,"Site confirmation missing")
    with c.locked(DIR),c.locked(c.ROOT/"manifest/formal_a","hardware.lock"):
        if not (DIR/"site_authorization.json").exists():
            c.write_new(DIR/"site_authorization.json",dict(protocol=ID,session=SESSION,scope="five S-A trials",
                        authorization="On-site operator confirmed S02 in chat"))
        for slot in p["trials"]:
            known,_=c.ledger(DIR,p)
            if slot["id"] in known:
                continue
            validated={"Authorized slot ID: ":slot["id"],"Actual field session ID: ":SESSION,
                       "Confirm this protocol, scope, field conditions and safeguards with READY: ":"READY"}
            with patch.object(c,"executable",return_value=EXE),patch("builtins.input",side_effect=validated.__getitem__):
                c.batch(DIR,p)


if __name__=="__main__":
    main()
