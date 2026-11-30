"""Export the locally sealed fit parameters and input hashes as lightweight CSVs."""
import json
from pathlib import Path
import pandas as pd

root = Path(__file__).resolve().parent / "结果"
seal = json.loads((root / "开发封存.json").read_text(encoding="utf-8"))
diagnostic = json.loads((root / "诊断来源.json").read_text(encoding="utf-8"))
rows = []
splits = {"D_all": seal["parameters"], "D_12k_20k": seal["edge_fit"]}
splits.update({f"D_leave_round_{k}": v for k, v in seal["folds"].items()})
for split, candidates in splits.items():
    for name, model in candidates.items():
        if name == "H3":
            for direction, nodes in model["nodes"].items():
                for target, (time, residual) in nodes.items():
                    for t, y in zip(time, residual):
                        rows.append(dict(split=split, model=name, direction=direction,
                                         target=target, time_s=t, coefficient="node", raw=y))
        else:
            for direction, coefficients in model["coefficients"].items():
                for term, y in zip(("C", "A", "position_slope"), coefficients):
                    rows.append(dict(split=split, model=name, direction=direction,
                                     coefficient=term, raw=y, tau_s=model["tau_s"]))
pd.DataFrame(rows).to_csv(root/"辨识参数.csv",index=False)
sources = {**seal["source_hashes"], **seal["mechanism_hashes"], "T1":seal["t1_sha256"]}
sources.update({name:v["sha256"] for name,v in diagnostic.items()})
pd.DataFrame(sources.items(),columns=["source","sha256"]).to_csv(root/"输入哈希.csv",index=False)
pd.DataFrame(seal["decisions"]).to_csv(root/"升级判定.csv",index=False)
