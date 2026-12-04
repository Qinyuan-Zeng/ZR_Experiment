"""Verify sealed source hashes, one-shot protection, metrics, figures and Drive readback."""
import argparse
import subprocess
import sys
from xml.etree import ElementTree

import numpy as np
import pandas as pd
from PIL import Image

from backup_blind import BACKUP, DRIVE, INTERNAL, SPEC, STATE
from blind_diagnostics import read_data
from prepare_blind import CLOUD_PRE, FIG, HERE, INTERNAL_REPORT, LOCK, OUT, RAW_AUDIT, ROOT, V2, d, frozen, r

CORE = ("metrics.csv","subgroups.csv","by_trial.csv","predictions_5ms.csv.gz","evaluation.json")
SUPPLEMENT = ("extended_comparison_raw_mA.csv","session_and_direction_breakdown.csv","trial_anchor_events.csv",
              "diagnostic_predictions_5ms.csv.gz","session_readiness_audit.json",INTERNAL_REPORT)
STEMS = ("model-comparison","condition-bias-rmse","continuous-waveforms")


def save_json(path, obj, refresh: bool):
    if refresh:
        tmp = path.with_suffix(path.suffix + ".tmp")
        d.save(tmp, obj)
        tmp.replace(path)
    else:
        d.save(path, obj)


def local(refresh_closeout: bool = False):
    frozen()
    source = d.load(RAW_AUDIT)
    for rel, expected in source["protected_and_source_sha256"].items():
        assert d.digest(ROOT / rel) == expected, rel
    assert all((OUT / name).is_file() for name in CORE + SUPPLEMENT) and SPEC.is_file()
    assert d.load(LOCK)["seal_sha256"] == source["seal_sha256"]
    first = {name:d.digest(OUT / name) for name in CORE}
    guard = subprocess.run([sys.executable,"-X","utf8","-B",str(HERE/"run_formal_blind_unseal.py")],
                           capture_output=True, text=True, encoding="utf-8", check=False)
    assert guard.returncode != 0 and "独占锁已存在，拒绝重复解封" in guard.stderr
    assert first == {name:d.digest(OUT/name) for name in CORE}
    evidence = d.load(OUT/"evaluation.json")
    assert evidence["blind_gap_ms"]==0 and evidence["all_finite"]
    assert evidence["provenance"]["independent_device_start"] == "not_verified"
    report = pd.read_csv(OUT/"metrics.csv")
    main = report[report.model.eq("selected") & report["mode"].eq("A") &
                  report.window.isin(["Loading","Arrival","Hold"])]
    assert len(main)==12 and main.coverage.eq(1).all() and main.points.eq(main.expected).all()
    g = read_data()
    assert g.groupby("trial").elapsed_s.first().eq(0).all()
    assert np.isfinite(g[["current_raw","I0_hat","I0_hat_anchor_off","R0","I0_hat_session_anchor"]]).all().all()
    assert g.groupby("trial").first().group.value_counts().to_dict()=={"D2":40,"E":50}
    assert g.groupby(["session","trial"]).ngroups==90
    score = pd.read_csv(OUT/"extended_comparison_raw_mA.csv")
    for metric in ("rmse","mae","p95","bias"):
        assert np.allclose(1.2*score[f"{metric}_raw"],score[f"{metric}_mA"],equal_nan=True)
    for model,name in (("selected","C0_base_clamped"),("anchor_off","C0_anchor_off")):
        keys = ["window","mode"]
        a = report.loc[report.model.eq(model)].rename(columns={"subset":"scope"}).set_index(["scope",*keys]).sort_index()
        b = score.loc[score.model.eq(name)].set_index(["scope",*keys]).sort_index()
        assert a.index.equals(b.index)
        for metric in ("coverage","rmse","mae","p95","bias"):
            suffix = "" if metric=="coverage" else "_raw"
            assert np.allclose(a[metric],b[metric+suffix],equal_nan=True)
    sizes = {}
    for stem in STEMS:
        svg = FIG / f"Z-V2-BLIND-01_B1-B2_{stem}.svg"
        picture = svg.with_suffix(".png")
        root = ElementTree.parse(svg).getroot()
        assert root.tag.endswith("}svg") and len(root.findall(".//{http://www.w3.org/2000/svg}path"))>30
        with Image.open(picture) as im:
            assert min(im.size)>1800 and all(abs(v-300)<.1 for v in im.info["dpi"])
            sizes[stem] = {"width_px":im.width,"height_px":im.height,"dpi":list(im.info["dpi"]),
                           "svg_sha256":d.digest(svg),"png_sha256":d.digest(picture)}
    docs = [ROOT.parent/"README.md",ROOT/"README.md",V2.parent/"README.md",V2/"README.md",V2.parent/"方案/README.md"]
    for path in docs:
        work = path.read_text(encoding="utf-8-sig")
        assert INTERNAL_REPORT in work and SPEC.name in work and "14.41 raw" in work
    save_json(OUT/"closeout_selfcheck.json",dict(seal_sha256=source["seal_sha256"],
        verified_original_sha256_count=len(source["protected_and_source_sha256"]),
        accepted=90, prediction_5ms_points=len(g), core_windows_coverage_A=1,
        repeat_guard="rejected before reading/scoring; formal output hashes unchanged",
        formal_outputs_sha256=first, figures=sizes, navigation=[str(p) for p in docs]),
        refresh=refresh_closeout)
    print(f"Local self-check: {len(g)} grid points; SHA-256 and repeat guard passed", flush=True)


def cloud():
    result = OUT/"cloud_verification.json"
    receipt = d.load(result)
    assert receipt["status"]==STATE and receipt["root"]==str(DRIVE)
    paths = {x["drive_path"]:x for x in receipt["files"]}
    assert receipt["count"]==len(paths) and receipt["bytes"]==sum(q["bytes"] for q in paths.values())
    for left in d.load(CLOUD_PRE)["files"]:
        assert paths[left["drive_path"]]==left
    for q in paths.values():
        path = DRIVE / q["drive_path"]
        assert path.stat().st_size==q["bytes"] and d.digest(path)==q["sha256"], path
    for source,target in ((OUT/INTERNAL_REPORT,INTERNAL/INTERNAL_REPORT),(SPEC,INTERNAL/SPEC.name),
                          (result,BACKUP/"verification"/result.name)):
        assert d.digest(source)==d.digest(target)
    print(f"Drive readback: {receipt['count']} inventory files; receipt verified",flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("phase",choices=("local","cloud"))
    parser.add_argument("--refresh-closeout", action="store_true")
    args = parser.parse_args()
    if args.phase == "local":
        local(refresh_closeout=args.refresh_closeout)
    else:
        cloud()

