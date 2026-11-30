"""Compute engineering selection from the 18 accepted supplement records only."""
import json

from run_closeout_pvt import c, s, ROOT, SESSION, ORDER, captures, capture_pvt, select


def main():
    file = ROOT/"protocol.json"
    c.require(c.sha(file)==file.with_suffix(".sha256").read_text().strip(),"PVT protocol changed")
    p = c.c.read(file)
    c.require(all(c.sha(f)==v for f,v in p["protected"].items()),"Frozen contents changed")
    records = []
    for path, trial_plan in ((s.OLD,c.verify(s.OLD)),(s.DIR,s.plan())):
        _,batch = c.ledger(path,trial_plan,True)
        records.extend(batch)
    for name in ORDER[:2]:
        spec = p["routes"][name]
        folder = captures(p)[name]
        w,legs = capture_pvt(folder,spec["slot"],name,spec["knots"])
        records.append((spec["slot"],SESSION,w,legs))
    c.require(len(records)==18,"Supplement incomplete")
    report,metrics,waves,events,timing = select(records)
    # The frozen evaluator emits NumPy integer counts. Convert their JSON representation only.
    report = json.loads(json.dumps(report,default=lambda v:v.item(),allow_nan=False))
    folder = ROOT/"supplement_selection"
    folder.mkdir(exist_ok=True)
    c.require(not (folder/"selection.json").exists(),"Selection already finalized")
    for name,frame in (("selection_metrics.csv",metrics),("selection_waves.csv.gz",waves),
                       ("selection_false_signs.csv",events),("selection_reversal_timing.csv",timing)):
        path=folder/name
        if not path.exists():
            frame.to_csv(path,index=False)
    c.write_new(folder/"selection.json",report)
    print(report)


if __name__=="__main__":
    main()
