"""Integrity-only checks for B1/B2. This module does not score the experiment."""
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
V2=HERE.parent
ROOT=V2.parents[1]
PREFREEZE=V2/"冻结前定型_Z-V2-DEV"
RELEASE=PREFREEZE/"release"
for place in (V2,PREFREEZE,RELEASE):
    sys.path.insert(0,str(place))

import blind_capture as b
import prefreeze_replay as r
import evaluate_blind_once as sealed_evaluator

d=b.d
PROTOCOL=b.MANIFEST/"protocol.json"
SEALED_HASH="0b222aabb847e384e6cb6eb0253cda73889dce1b1e12ec553c3185b6998c8587"
PROTOCOL_HASH="2190291e92b2d5563caf6f45b51f9c812b26ec97ebd3db8fc420f0ce8023622d"
OUT=V2/"results"/b.ID
FIG=V2/"data/figures"/b.ID
LOCK=OUT.with_name(OUT.name+".evaluation_started")
RAW_AUDIT=HERE/"source_integrity.json"
CLOUD_PRE=HERE/"raw_cloud_verification.json"
INTERNAL_REPORT=f"{b.ID}_B1-B2_独立盲测评价报告_20261203.md"


def frozen():
    sh=b.verify_seal()
    assert sh==SEALED_HASH and d.digest(PROTOCOL)==PROTOCOL_HASH
    seal=d.load(b.SEAL)
    assert len(seal["files"])==7
    required=(sealed_evaluator.MODEL,sealed_evaluator.CRITERIA,sealed_evaluator.INFERENCE,
              Path(sealed_evaluator.__file__),sealed_evaluator.SUPPORT)
    assert all(seal["files"].get(p.relative_to(ROOT).as_posix())==d.digest(p) for p in required)
    plan=d.load(PROTOCOL)
    assert plan==b.definition() and plan["seal_sha256"]==sh
    model=d.load(sealed_evaluator.MODEL)
    criteria=d.load(sealed_evaluator.CRITERIA)
    assert model["id"]=="Z-V2-MODEL-01" and model["candidate"]==criteria["selected_candidate"]=="C0_base_clamped"
    assert criteria["primary_mode"]=="A" and criteria["eligible_for_seal_review"] is True and criteria["user_approval"]
    # Confirm historical definitions independently, including the second round's own launcher hashes.
    import dev_repeat
    assert d.load(d.MANIFEST/"protocol.json")==d.definition()
    assert d.load(dev_repeat.SECOND/"protocol.json")==dev_repeat.repeat_spec()
    files={b.SEAL,PROTOCOL,d.MANIFEST/"protocol.json",dev_repeat.SECOND/"protocol.json"}
    files.update(ROOT/p for p in seal["files"])
    files.update(ROOT/p for p in plan["files"])
    for item in model["mechanism_references"].values():
        path=ROOT/item["path"]
        assert d.digest(path)==item["sha256"]
        files.add(path)
    return plan,model,criteria,seal,files


def proof(path,record):
    native=d.fields(path/"native.txt")
    assert native["calibration_start.GTN_GetClock.rc"]=="0"
    assert native["calibration_start.GTN_GetClockHighPrecision.rc"]=="0"
    before=d.fields(path/"pre.txt")
    after=d.fields(path/"post.txt")
    for q in (before,after):
        assert q["ready"]=="1" and q["moving"]==q["fault"]==q["limit_plus"]==q["limit_minus"]=="0"
    return dict(attempt=path.name,trial=record["trial_id"],binding_at=d.load(path/"binding.json")["at"],
                clock_ms=int(native["calibration_start.clock_ms"]),
                clock_tick=int(native["calibration_start.clock_tick"]),
                hold_end_host_us=int(native["hold_end_host_us"]),
                setup_hold_begin_host_us=int(native["setup_hold_begin_host_us"]),
                pre_position_pulse=float(before["position_pulse"]),post_position_pulse=float(after["position_pulse"]),
                sha256={f:d.digest(path/f) for f in ("pre.txt","post.txt","native.txt")})


def source_audit():
    assert not OUT.exists() and not LOCK.exists()
    plan,_,_,seal,protected=frozen()
    groups=Counter()
    subsets=Counter()
    sessions={}
    for session in b.SESSIONS:
        folder,identity,slots,accepted=r.load_sessions_manifest(PROTOCOL,session,45)
        valid={q["attempt"] for q in accepted.values()}
        attempts=sorted((folder/"attempts").iterdir())
        assert all(p.is_dir() for p in attempts)
        for trial,rec in accepted.items():
            path=folder/"attempts"/rec["attempt"]
            assert set(rec["files"])=={x.name for x in path.iterdir() if x.is_file()}-{"verdict.json"}
            ready=d.check_watch(path,slots[trial])
            assert ready==rec["metrics"]
            groups[slots[trial]["group"]]+=1
            if slots[trial]["group"]=="E":
                subsets[slots[trial]["subset"]]+=1
        ordered=sorted(accepted.values(),key=lambda q:q["attempt"])
        not_used=[]
        for path in attempts:
            if path.name in valid:
                continue
            post=d.fields(path/"post.txt") if (path/"post.txt").is_file() else {}
            native=d.fields(path/"native.txt") if (path/"native.txt").is_file() else {}
            not_used.append(dict(attempt=path.name,post_reason=post.get("reason"),
                                 position_pulse=post.get("position_pulse"),
                                 feedback_speed_pulse_s=post.get("velocity_pulse_s"),
                                 planned_speed_pulse_s=post.get("planned_velocity_pulse_s"),
                                 watch_contiguous=native.get("watch_contiguous"),
                                 exit_code=d.load(path/"exit.json").get("returncode") if (path/"exit.json").is_file() else None))
        launches={q["launch_id"]:[] for q in ordered}
        for q in ordered:
            launches[q["launch_id"]].append(q["trial_id"])
        sessions[session]=dict(identity=identity,accepted=len(accepted),attempts=len(attempts),launches=launches,
            omitted_attempts=not_used,first=proof(folder/"attempts"/ordered[0]["attempt"],ordered[0]),
            last=proof(folder/"attempts"/ordered[-1]["attempt"],ordered[-1]),
            native_frames=sum(q["metrics"]["frames"] for q in ordered),
            hold_quality_flag_trials=[q["trial_id"] for q in ordered if "holding_position_quality" in q["metrics"]["flags"]])
    assert groups=={"D2":40,"E":50} and subsets=={"single":36,"dual":14}
    prev,after=sessions["B1"]["last"],sessions["B2"]["first"]
    delta=after["clock_ms"]-prev["clock_ms"]
    ticks=after["clock_tick"]-prev["clock_tick"]
    assert delta>0 and ticks>0 and abs(ticks/20-delta)<=max(10,.001*delta)
    # Positive, mutually consistent counters are evidence of continuity, not independent power-on.
    readiness=dict(independent_device_start="not_verified",
        reason="PCIe 卡时钟连续递增；B1/B2 存在独立的时间戳就绪记录；无控制卡重新上电证据。",
        card_calibration_gap_s=delta/1000,high_precision_gap_s=ticks/20000,
        host_B1_last_hold_end_to_B2_first_setup_hold_s=(after["setup_hold_begin_host_us"]-prev["hold_end_host_us"])/1e6,
        session_start_gap_s=(datetime.fromisoformat(sessions["B2"]["identity"]["created_at"])-
                            datetime.fromisoformat(sessions["B1"]["identity"]["created_at"])).total_seconds(),
        sessions=sessions)
    assert readiness["host_B1_last_hold_end_to_B2_first_setup_hold_s"]>0
    source_paths={p for p in b.MANIFEST.rglob("*") if p.is_file()}
    source_paths.update(protected)
    hashes={p.relative_to(ROOT).as_posix():d.digest(p) for p in sorted(source_paths)}
    raw_stash={p.relative_to(ROOT).as_posix():hashes[p.relative_to(ROOT).as_posix()]
               for p in source_paths if p.is_relative_to(b.MANIFEST)}
    metadata=dict(seal_sha256=SEALED_HASH,protocol_sha256=PROTOCOL_HASH,readiness=readiness,
                  protected_and_source_sha256=hashes,raw_sha256=raw_stash,groups=dict(groups),E_subsets=dict(subsets))
    d.save(RAW_AUDIT,metadata)
    print(json.dumps({"sessions":{s:{k:q[k] for k in ("accepted","attempts","native_frames","launches")}
                                 for s,q in sessions.items()},
                      "source_count":len(raw_stash),"card_gap_s":delta/1000},ensure_ascii=False),flush=True)


if __name__=="__main__":
    source_audit()

