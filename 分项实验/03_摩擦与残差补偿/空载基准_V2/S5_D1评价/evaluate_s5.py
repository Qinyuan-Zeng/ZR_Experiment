"""Read-only D1/S5 replay of S1–S4 candidates."""
from pathlib import Path
import sys
import pandas as pd
import numpy as np

HERE=Path(__file__).resolve().parent
BUILD=HERE.parent/"开发集建模_S1_S4"
sys.path.insert(0,str(BUILD))
import build_development as b
d=b.d
protocol=HERE.parent/"manifest"/d.ID/"protocol.json"
config=d.load(BUILD/"results/development_config.json")
assert config["protocol_sha256"]==d.digest(protocol)
assert config["script_sha256"]==d.digest(BUILD/"build_development.py")
for file,h in config["code_inputs"].items():
    assert h==d.digest(HERE.parent/file),file
models_file=BUILD/"results/full_development_candidates.json"
models=d.load(models_file)["models"]
for c in b.CANDIDATES:
    assert models[c.name]["fit_sessions"]==list(b.SESSIONS)
    models[c.name]["coefficient"]=np.asarray(models[c.name]["coefficient"])
b.SESSIONS["S5"]=40
spec=d.load(protocol)
mechanism,_=b.old.inputs()
s=b.Session("S5",protocol,spec,mechanism)
by_id={t["id"]:t["condition"] for t in spec["sessions"]["S5"]}
s.table["condition"]=s.table.trial.map(by_id)
assert s.table.groupby("condition").trial.nunique().eq(5).all()
raw=protocol.parent/"S5"
for row in s.inventory:
    attempt=raw/"attempts"/row["attempt"]
    verdict=d.load(attempt/"verdict.json")
    slot=next(t for t in spec["sessions"]["S5"] if t["id"]==row["trial"])
    assert d.check_watch(attempt,slot)==verdict["metrics"]
    row["condition"]=by_id[row["trial"]]

def sub(q):
    yield from b.condition_slices(q)
    for key,rows in q.groupby("condition"):
        yield "condition",key,rows

o=b.predict(s,models)
out=HERE/"results"
out.mkdir(exist_ok=True)
pd.DataFrame(s.inventory).to_csv(out/"trial_inventory.csv",index=False,encoding="utf-8-sig")
for name,fn in (("metrics",b.all_slice),("subgroups",sub),("by_trial",b.trial_slice)):
    pd.DataFrame(b.evaluate(o,"S5_D1",fn)).to_csv(out/(name+".csv"),index=False,encoding="utf-8-sig")
o.to_csv(out/"predictions_5ms.csv.gz",index=False)
b.ab.dump(out/"provenance.json",dict(role="D1_tuning_only",audit=s.audit,session_binding=s.binding,
    protocol_sha256=d.digest(protocol),candidate_sha256=d.digest(models_file),
    training_config_sha256=d.digest(BUILD/"results/development_config.json"),
    replay_script_sha256=d.digest(Path(__file__)),states="read-only records, independent power-on unverified"))
print(s.audit)
print(pd.read_csv(out/"metrics.csv").query("window in ['loading','arrival_0_0.2','hold_core_0.2_2','hold_C1_2mms']")[["window","model","valid_points","expected_points","rmse","p95","bias"]].round(3).to_string(index=False))

