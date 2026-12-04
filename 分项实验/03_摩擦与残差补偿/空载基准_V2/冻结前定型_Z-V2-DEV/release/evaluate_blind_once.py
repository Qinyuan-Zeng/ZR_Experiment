"""One-shot offline blind evaluator. --dry-run reads DEV-01/S5 only."""
from argparse import ArgumentParser
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd

RELEASE=Path(__file__).resolve().parent
PREFREEZE=RELEASE.parent
sys.path.insert(0,str(PREFREEZE))
import prefreeze_replay as r

d=r.d
V2=r.V2
ROOT=V2.parents[1]
MODEL=RELEASE/"Z-V2-MODEL-01_frozen_model.json"
CRITERIA=RELEASE/"Z-V2-BLIND-01_冻结评分标准_20261203.json"
INFERENCE=RELEASE/"v2_frozen_inference.py"
SUPPORT=PREFREEZE/"prefreeze_replay.py"
WINDOWS=("Loading","Arrival","Hold")


def limits_pass(by_window,limits):
    for window,keys in limits.items():
        m=by_window.get(window)
        if not m or m["points"]==0:
            return False
        for key,bound in keys.items():
            value=abs(m["bias"]) if key=="abs_bias" else m[key]
            if value is None or value>bound:
                return False
    return True


def write_once(destination,runs,model,criteria,provenance):
    destination.mkdir(parents=True,exist_ok=False)
    combined=[]
    for run in runs:
        anchored,bias,strict,known=run.prediction(model)
        off,*_=run.prediction(model,tau=0)
        q=run.table.copy()
        q["I0_hat"]=anchored
        q["I0_hat_anchor_off"]=off
        q["anchor_bias"]=bias
        q["strict_speed"]=strict
        q["strict_domain"]=q.strict_position&q.strict_speed
        q["history_known"]=known
        combined.append(q)
    table=pd.concat(combined,ignore_index=True)
    assert table.trial.nunique()==sum(q.trial.nunique() for q in combined)
    summaries,groups,trials=[],[],[]
    strata={k:table.group.eq(k) for k in ("D2","E")}
    strata.update({f"E_{s}":strata["E"] & table.subset.eq(s) for s in ("single","dual")})
    for mode,col in (("selected","I0_hat"),("anchor_off","I0_hat_anchor_off")):
        pred=table[col].to_numpy()
        assert np.isfinite(pred).all()
        for subset,mask in strata.items():
            summaries.extend(dict(subset=subset,model=mode,**x) for x in r.score(table,pred,mask))
            group=table.loc[mask]
            for field in ("session","condition","target_pulse","commanded_speed","direction","low_speed"):
                for val,q in group.groupby(field):
                    groups.extend(dict(subset=subset,model=mode,field=field,level=val,**x)
                                  for x in r.score(table,pred,table.index.isin(q.index)))
            for trial,q in group.groupby("trial"):
                trials.extend(dict(subset=subset,model=mode,trial=trial,session=q.session.iloc[0],**x)
                              for x in r.score(table,pred,table.index.isin(q.index)))
    decisions={}
    for scope in ("D2","E"):
        q={s["window"]:s for s in summaries if s["subset"]==scope and
           s["model"]=="selected" and s["mode"]==criteria["primary_mode"]}
        all_valid=all(s["coverage"]==1 for s in summaries if s["subset"]==scope and
                      s["model"]=="selected" and s["mode"]=="A")
        decisions[scope]=dict(all_required_windows_covered=all_valid,mode=criteria["primary_mode"],
            target_pass=all_valid and limits_pass(q,criteria["targets"]),
            extreme_pass=all_valid and limits_pass(q,criteria["extreme"]))
    for file,rows in (("metrics.csv",summaries),("subgroups.csv",groups),("by_trial.csv",trials)):
        pd.DataFrame(rows).to_csv(destination/file,index=False,encoding="utf-8-sig")
    table.to_csv(destination/"predictions_5ms.csv.gz",index=False)
    d.save(destination/"evaluation.json",dict(provenance=provenance,decisions=decisions,
                                            blind_gap_ms=0,all_finite=True))


def audited_boot(folder,identity):
    """The record supplied after acquisition must cite verifiable device evidence."""
    file=folder/"independent_device_start.json"
    d.require(file.is_file(),f"{folder.name} 缺独立开机核验证据")
    boot=d.load(file)
    d.require(boot.get("status")=="verified" and boot.get("actual_session_id")==identity["actual_session_id"]
              and isinstance(boot.get("device_boot_record_id"),str) and bool(boot["device_boot_record_id"].strip()),
              f"{folder.name} 独立开机记录无效")
    time=datetime.fromisoformat(boot["device_timestamp"])
    d.require(time.tzinfo is not None,f"{folder.name} 设备记录缺时区")
    sources=boot.get("device_evidence")
    d.require(isinstance(sources,dict) and bool(sources),f"{folder.name} 未附设备原始证据")
    for relative,h in sources.items():
        path=(folder/relative).resolve()
        d.require(path.is_relative_to(folder.resolve()) and path!=file.resolve() and path.is_file(),
                  f"{folder.name} 设备证据路径无效")
        d.require(d.digest(path)==h,f"{folder.name} 设备证据哈希不符")
    return boot


def run_formal():
    import blind_capture as b

    output=V2/"results"/b.ID
    d.require(not output.exists(),"正式盲测结果已存在，拒绝覆盖")
    verified=b.verify_seal()
    sealed=d.load(b.SEAL)
    expected_files=(MODEL,CRITERIA,INFERENCE,Path(__file__),SUPPORT)
    for file in expected_files:
        key=file.relative_to(ROOT).as_posix()
        d.require(sealed["files"].get(key)==d.digest(file),f"正式封条未绑定本版文件：{file.name}")
    model,criteria=d.load(MODEL),d.load(CRITERIA)
    d.require(model.get("eligible_for_seal_review") and criteria.get("eligible_for_seal_review"),
              "冻结前数值门槛未通过")
    for ref in model["mechanism_references"].values():
        file=(ROOT/ref["path"]).resolve()
        d.require(file.is_relative_to(ROOT) and d.digest(file)==ref["sha256"],"冻结机理哈希不符")
    protocol=b.MANIFEST/"protocol.json"
    d.require(protocol.is_file(),"缺少盲测采集协议")
    plan=d.load(protocol)
    d.require(plan==b.definition() and plan["seal_sha256"]==verified,"盲测协议、采集定义或封条不符")
    boot=[]
    # Validate both ledgers before inspecting any waveform.
    for session in b.SESSIONS:
        folder,identity,slots,known=r.load_sessions_manifest(protocol,session,45)
        boot.append(audited_boot(folder,identity))
        for record in known.values():
            attempt=folder/"attempts"/record["attempt"]
            d.require({f.name for f in attempt.iterdir() if f.is_file()}-{"verdict.json"}
                      ==set(record["files"]),f"试次文件清单不符：{attempt.name}")
    d.require(len({x["actual_session_id"] for x in boot})==2 and
              len({x["device_boot_record_id"] for x in boot})==2 and
              len({x["device_timestamp"] for x in boot})==2,"B1/B2 独立开机证据相同")
    slots=[t for batch in plan["sessions"].values() for t in batch]
    d.require(Counter(t["group"] for t in slots)=={"D2":40,"E":50} and
              Counter(t.get("subset") for t in slots if t["group"]=="E")=={"single":36,"dual":14},
              "D2/E 整数矩阵不符")
    # Exclusive reservation prevents a second unsealing even if the first run is interrupted.
    lock=output.with_name(output.name+".evaluation_started")
    with lock.open("x",encoding="utf8") as f:
        json.dump(dict(seal_sha256=verified,started_at=datetime.now().astimezone().isoformat()),f)
    runs=[r.Replay(protocol,session,45,session,full_check=True) for session in b.SESSIONS]
    write_once(output,runs,model,criteria,
               dict(seal_sha256=verified,audits=[q.audit for q in runs],independent_device_boot=boot))
    print(f"正式评价完成：{output}")


def dry_run():
    model,criteria=d.load(MODEL),d.load(CRITERIA)
    path=V2/"manifest/Z-V2-DEV-01/protocol.json"
    run=r.Replay(path,"S5",40,"S5_dry_run")
    # Assign mock groups on the development-only copy to exercise both reporting branches.
    g=run.table
    g["group"]=np.where(g.ordinal>20,"E","D2")
    g["subset"]=np.where(g.subset.eq("dual_speed"),"dual","single")
    with TemporaryDirectory() as tmp:
        dest=Path(tmp)/"mock_report"
        write_once(dest,[run],model,criteria,dict(mode="dry_run",input="DEV-01/S5 only"))
        m=pd.read_csv(dest/"metrics.csv")
        assert set(m["mode"])=={"A","B"}
        assert set(m.subset)=={"D2","E","E_single","E_dual"}
        assert set(m.window)=={"Loading","Arrival","Hold","Hold_0_4","Startup"}
        assert set(m.model)=={"selected","anchor_off"} and m.loc[m["mode"]=="A","coverage"].eq(1).all()
        assert set(d.load(dest/"evaluation.json")["decisions"])=={"D2","E"}
        try:
            write_once(dest,[run],model,criteria,{})
        except FileExistsError:
            pass
        else:
            raise AssertionError("overwrite guard missing")
    print("S5 模拟路径干跑通过：双口径、D2/E 分表、逐试次、全程有限输出、拒绝覆盖")


if __name__=="__main__":
    p=ArgumentParser()
    a=p.add_mutually_exclusive_group(required=True)
    a.add_argument("--dry-run",action="store_true")
    a.add_argument("--evaluate",action="store_true")
    if p.parse_args().dry_run:
        dry_run()
    else:
        run_formal()
