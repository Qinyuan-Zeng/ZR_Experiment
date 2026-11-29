"""Replay an existing probe when the Watch writer uses its legacy mismatched header."""
import csv
from pathlib import Path
import sys
from unittest.mock import patch

import turn_probe as t


def recover(route, attempt):
    directory=t.PROBE/t.identifier(route)
    with t.locked(directory):
        p=t.approved(directory)
        a=directory/"attempts"/t.identifier(attempt)
        fields=dict(line.split("=",1) for line in (a/"native.txt").read_text().splitlines() if "=" in line)
        assert t.c.read(a/"exit.json")["returncode"]==0
        t.read_state(a/"pre.txt",p["limits"])
        t.read_state(a/"post.txt",p["limits"])
        with (a/"watch_batches.csv").open(newline="") as f:
            header,*rows=list(csv.reader(f))
        assert header==["column","type","host_begin_us","host_end_us","rc","capacity","count"]
        assert len(rows)==3 and [int(r[0]) for r in rows]==[1,2,3]
        assert all(len(r)==7 and r[6]=="unavailable" and int(r[5])==0 and
                   int(r[2])<=int(r[3]) and int(r[4])==int(fields["stopped.time"]) and
                   fields[f"column{r[0]}.GTN_ReadWatch.rc"]=="0" for r in rows)
        normalized=t.pd.DataFrame([dict(column=int(r[0]),type=int(r[1]),host_begin_us=int(r[2]),
                                      host_end_us=int(r[3]),count=int(r[4]),rc=int(r[5])) for r in rows])
        original=t.pd.read_csv
        def read(file,*args,**kwargs):
            if isinstance(file,(str,Path)) and Path(file)==a/"watch_batches.csv":
                return normalized.copy()
            return original(file,*args,**kwargs)
        with patch.object(t.pd,"read_csv",side_effect=read):
            result=t.check_capture(a,route)
        files=("native.txt","watch.csv","sdk_velocity.csv","watch_batches.csv","pre.txt","post.txt","exit.json","limits.txt")
        assert not (a/"analysis.json").exists()
        t.save(a/"analysis.json",dict(result,inputs={name:t.sha(a/name) for name in files},
            recovery_script_sha256=t.sha(Path(__file__)),
            recovery="Shared Watch writer serialized count, rc, unavailable under legacy rc, capacity, count header. "
            "Fields verified against native GTN_ReadWatch return codes and stopped.time. Native files unchanged."))
        return result


if __name__=="__main__":
    print(recover(*sys.argv[1:]))
