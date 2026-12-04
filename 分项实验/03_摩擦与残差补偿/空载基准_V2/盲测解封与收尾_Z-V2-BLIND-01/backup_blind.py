"""Copy blind records and generated outputs to the designated Drive, then verify by reading them back."""
import argparse
from datetime import datetime
from pathlib import Path
import shutil

from prepare_blind import (HERE, V2, ROOT, OUT, FIG, LOCK, RAW_AUDIT, CLOUD_PRE, INTERNAL_REPORT,
                           PROTOCOL, b, d, frozen)

DRIVE = Path("F:/GoogleDrive/ZR_实验工作区")
STAGE = V2.parent.name
BACKUP = DRIVE / "01_实验结果备份" / STAGE / b.ID
INTERNAL = DRIVE / "03_内部分析与决策" / STAGE
SPEC = V2 / "第四阶段交接规格书_Z-V2-MODEL-01_20261203.md"
STATE = "已写入 F 盘并完成 SHA-256 回读核验，远端同步待核实"


def put(source, target, expected, overwrite=False):
    assert d.digest(source) == expected, f"Source digest changed: {source}"
    assert target.resolve().is_relative_to(DRIVE.resolve())
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        with source.open("rb") as inp, target.open("xb") as out:
            shutil.copyfileobj(inp, out, 1024 * 1024)
    elif overwrite and d.digest(target) != expected:
        tmp = target.with_suffix(target.suffix + ".tmp")
        with source.open("rb") as inp, tmp.open("xb") as out:
            shutil.copyfileobj(inp, out, 1024 * 1024)
        tmp.replace(target)
    size = source.stat().st_size
    assert target.stat().st_size == size and d.digest(target) == expected, f"Drive readback mismatch: {target}"
    return dict(source=str(source), drive_path=target.relative_to(DRIVE).as_posix(), sha256=expected, bytes=size)


def write_with_receipt(path, files, overwrite=False):
    assert len({row["drive_path"] for row in files}) == len(files)
    payload = dict(status=STATE, root=str(DRIVE), checked_at=datetime.now().astimezone().isoformat(),
                   files=sorted(files, key=lambda row: row["drive_path"]), count=len(files),
                   bytes=sum(row["bytes"] for row in files))
    if overwrite and path.exists():
        tmp = path.with_suffix(path.suffix + ".tmp")
        d.save(tmp, payload)
        tmp.replace(path)
    else:
        d.save(path, payload)
    put(path, BACKUP / "verification" / path.name, d.digest(path), overwrite=overwrite)


def raw():
    assert DRIVE.is_dir() and not CLOUD_PRE.exists()
    evidence = d.load(RAW_AUDIT)
    files = []
    for rel, expected in sorted(evidence["raw_sha256"].items()):
        source = ROOT / rel
        relative = source.relative_to(b.MANIFEST)
        if relative.parts[0] in b.SESSIONS:
            session = evidence["readiness"]["sessions"][relative.parts[0]]["identity"]["actual_session_id"]
            dest = BACKUP / session / "manifest" / b.ID / relative
        else:
            dest = BACKUP / "manifest" / b.ID / relative
        files.append(put(source, dest, expected))
    _, _, _, seal, protected = frozen()
    for path in sorted(protected - {PROTOCOL}):
        relative = path.relative_to(ROOT)
        expected = evidence["protected_and_source_sha256"][relative.as_posix()]
        if path == b.SEAL:
            dest = BACKUP / "freeze" / path.name
        else:
            dest = BACKUP / "sealed_package" / relative
        files.append(put(path, dest, expected))
    files.append(put(RAW_AUDIT, BACKUP / "verification" / RAW_AUDIT.name, d.digest(RAW_AUDIT)))
    write_with_receipt(CLOUD_PRE, files)
    print(f"Raw and sealed inputs: {len(files)} verified, {sum(q['bytes'] for q in files)} bytes", flush=True)


def verify_raw():
    assert DRIVE.is_dir()
    receipt = d.load(CLOUD_PRE)
    assert receipt["status"] == STATE and receipt["root"] == str(DRIVE)
    assert receipt["count"] == len(receipt["files"])
    for item in receipt["files"]:
        dest = DRIVE / item["drive_path"]
        assert dest.stat().st_size == item["bytes"] and d.digest(dest) == item["sha256"], dest
    return receipt["files"]


def results(refresh_closeout: bool = False):
    report = OUT / INTERNAL_REPORT
    assert report.is_file() and FIG.is_dir() and SPEC.is_file()
    check = OUT / "cloud_verification.json"
    assert refresh_closeout or not check.exists()
    refreshable_out = {INTERNAL_REPORT, "closeout_selfcheck.json", "cloud_verification.json"}
    files = verify_raw()
    for directory in (OUT, FIG):
        for path in sorted(directory.rglob("*")):
            if path.is_file():
                if path == check and refresh_closeout:
                    continue
                allow_ow = refresh_closeout and (directory == FIG or path.name in refreshable_out)
                files.append(put(path, BACKUP / path.relative_to(V2), d.digest(path), overwrite=allow_ow))
    files.append(put(LOCK, BACKUP / LOCK.relative_to(V2), d.digest(LOCK)))
    files.append(put(CLOUD_PRE, BACKUP / "verification" / CLOUD_PRE.name, d.digest(CLOUD_PRE)))
    files.append(put(SPEC, BACKUP / SPEC.relative_to(V2), d.digest(SPEC), overwrite=refresh_closeout))
    for path in (report, SPEC):
        files.append(put(path, INTERNAL / path.name, d.digest(path), overwrite=refresh_closeout))
    for path in sorted(HERE.glob("*.py")):
        files.append(put(path, BACKUP / "reproduction" / path.name, d.digest(path), overwrite=refresh_closeout))
    write_with_receipt(check, files, overwrite=refresh_closeout)
    print(f"Full readback: {len(files)} verified, {sum(q['bytes'] for q in files)} bytes", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("raw", "results"))
    parser.add_argument("--refresh-closeout", action="store_true")
    args = parser.parse_args()
    if args.phase == "raw":
        raw()
    else:
        results(refresh_closeout=args.refresh_closeout)

