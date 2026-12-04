"""Read-only verification and staging of the two approved development backups."""
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
V2 = HERE.parent
sys.path.insert(0,str(V2))
import dev_capture as d
import dev_repeat as r
import pandas as pd

for pid,sid,n in (("Z-V2-DEV-01","S4",57),("Z-V2-DEV-02","S1",58)):
    source=V2/"manifest"/pid
    protocol=source/"protocol.json"
    session=source/sid
    spec=d.load(protocol)
    assert spec==(d.definition() if pid.endswith("01") else r.repeat_spec())
    ph=d.digest(protocol)
    binding=d.load(session/"session_binding.json")
    assert binding["protocol_sha256"]==ph and binding["planned_session"]==sid
    plan={t["id"]:t for t in spec["sessions"][sid]}
    rows,_=d.accepted_ledger(session,set(plan),ph)
    assert len(rows)==n and set(rows)==set(plan)
    summary=pd.read_csv(session/"accepted_trials.csv")
    assert len(summary)==n and set(summary.trial_id)==set(plan) and summary.trial_id.is_unique
    launched={"".join(p.stem):d.load(p) for p in (session/"launches").glob("*.json")}
    audits=[]
    for t in summary.itertuples(index=False):
        rec=rows[t.trial_id]
        a=session/"attempts"/rec["attempt"]
        assert t.attempt==rec["attempt"] and t.launch_id==rec["launch_id"]
        assert t.actual_session_id==rec["actual_session_id"]==binding["actual_session_id"]
        assert d.load(a/"binding.json")["trial"]==plan[t.trial_id]
        assert d.check_watch(a,plan[t.trial_id])==rec["metrics"]
        assert t.frames==rec["metrics"]["frames"]
        audits.append(dict(trial=t.trial_id,attempt=t.attempt,watch_sha256=rec["files"]["watch.csv"],
                           verdict_sha256=d.digest(a/"verdict.json")))
    assert set(summary.launch_id)<=launched.keys()
    # The stored launch records expressly do not establish an independent boot.
    attest={k:v.get("independent_device_start","not_verified") for k,v in launched.items()}
    assert all(state=="not_verified" for state in attest.values())
    uid=binding["actual_session_id"]
    target=HERE/"results"/"backup_staging"/pid/uid
    report=target/"analysis/session_audit.json"
    report.parent.mkdir(parents=True,exist_ok=True)
    if not report.exists():
        d.save(report,dict(protocol=pid,id=uid,accepted=n,protocol_sha256=ph,
                            acceptance_sha256=d.digest(session/"accepted_trials.csv"),
                            session_binding_sha256=d.digest(session/"session_binding.json"),
                            independent_device_start="not_verified",recorded_launches=attest,
                            trials=audits))
    files={protocol:protocol.relative_to(V2).as_posix(),V2/"development_point_table.csv":"program/development_point_table.csv"}
    for f in session.rglob("*"):
        if f.is_file():
            files[f]=f.relative_to(V2).as_posix()
    manifest=[]
    for file,name in sorted(files.items(),key=lambda kv:kv[1]):
        out=target/name
        out.parent.mkdir(parents=True,exist_ok=True)
        if not out.exists():
            shutil.copyfile(file,out)
        h=d.digest(file)
        assert h==d.digest(out),name
        manifest.append(dict(path=name,source=file.relative_to(V2).as_posix(),bytes=file.stat().st_size,sha256=h))
    manifest.append(dict(path=report.relative_to(target).as_posix(),
                         source=report.relative_to(V2).as_posix(),bytes=report.stat().st_size,sha256=d.digest(report)))
    meta=target/"backup_manifest.json"
    if not meta.exists():
        d.save(meta,dict(protocol=pid,session=uid,files=manifest,accepted=n,
                         source_files=len(manifest),source_bytes=sum(x["bytes"] for x in manifest)))
    assert d.load(meta)["files"]==manifest
    print(pid,sid,uid,n,len(manifest)+1,"not_verified",flush=True)

