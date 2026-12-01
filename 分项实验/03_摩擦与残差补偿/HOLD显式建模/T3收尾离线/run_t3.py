"""Execute T3-1 and T3-2 against hash-verified frozen inputs, without device calls."""
import argparse
import json
import sys
from pathlib import Path

import pandas as pd

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path.insert(0,str(HERE.parent/"D-EXT最终辨识"))
import run_final as archive
import models
from frozen_replay import predict as frozen, sha, weight, c
from b1_run import fields
from coverage import motion_audit,boundary_audit
from relaxation import evaluate

OUT=HERE/"results"
STAGE_ALT=Path("E:/A_ZQY/ZR_Experiment")/ROOT.relative_to(ROOT.parents[1])
E02=ROOT/"收尾与E/E/manifest/Z-CLOSEOUT-E02"
APP="应用导向E/results/Z-E-APP-01/S1-recapture/waveforms.csv.gz"


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--app-waveforms",type=Path)
    parser.add_argument("part",nargs="?",choices=("all","fit","coverage"),default="all")
    args=parser.parse_args()
    OUT.mkdir(exist_ok=True)
    source_keys=[c.prep.POSITION,c.prep.ALPHA,c.prep.FRICTION,weight("T1"),archive.ext.DIR/"protocol.json",
                 *sorted((archive.ext.DIR/"attempts").glob("*/acceptance.json")),
                 E02/"grade.json",*sorted(HERE.glob("*.py"))]
    data=archive.load_grid()
    if args.part!="coverage":
        choice=evaluate(data,OUT,archive,models.spatial,archive.measure)
        print("T3-1 choice",choice,flush=True)
    if args.part!="fit":
        app=next(p for p in (args.app_waveforms,ROOT/APP,STAGE_ALT/APP) if p and p.is_file())
        paths={"E02":E02/"waveforms.csv.gz","APP-01":app}
        extra={k:pd.read_csv(p) for k,p in paths.items()}
        assert extra["E02"].unit.nunique()==24 and extra["APP-01"].unit.nunique()==12
        source_keys.extend(paths.values())
        use=data.loc[data.role.ne("boundary")]
        motion_audit({"D-EXT":use,"D-EXT 4mm/s诊断":data.loc[data.role.eq("boundary")],**extra},OUT,frozen,archive.measure,c)
        shaped,_,_=frozen(data,"T1")
        data["T1_v"]=shaped.v_pulse_s
        boundary_audit(archive.ext,data,OUT,fields)
    manifest={str(p.resolve()):sha(p) for p in source_keys}
    (OUT/f"输入哈希_{args.part}.json").write_text(json.dumps(manifest,indent=2,ensure_ascii=False),encoding="utf-8")
    print(args.part,"complete",flush=True)


if __name__=="__main__":
    main()

