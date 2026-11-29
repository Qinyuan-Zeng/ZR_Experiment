"""Repeat the qualified diagnostic route under a new scope."""
import argparse
from pathlib import Path
import subprocess
from uuid import uuid4

import run_sb2_variants as prior

t = prior.t
ID = "Z-TURN-SB2-R300-01"
ROOT = prior.FOLDER.parent / ID
N = 3


def inputs():
    source = prior.FOLDER / "protocol.json"
    baseline = t.c.read(source)
    digest = t.sha(source)
    t.require(digest == (prior.FOLDER / "protocol.sha256").read_text().strip() and
              baseline["code"] == prior.code() and baseline["routes"] == prior.preview() and
              baseline["limits"] == prior.LIMITS and baseline["table"] == prior.TABLE,
              "AB01 provenance mismatch")
    return dict(id=ID, baseline_sha=digest, runner_sha=t.sha(Path(__file__)),
                route=baseline["routes"]["SOFT"], limits=baseline["limits"],
                table=baseline["table"], repeats=N, tolerance_pulse=10,
                scope="same-session diagnostic only; exact 17000 pulse start, no transfer")


def state(folder, label):
    result = subprocess.run([str(prior.EXE), "--state"], capture_output=True,
                            text=True, encoding="ascii", errors="replace")
    path = folder / (label + ".txt")
    path.write_text(result.stdout + result.stderr, encoding="utf-8")
    t.require(result.returncode == 0, "Independent state check failed")
    position = t.read_state(path, prior.LIMITS)
    info = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    t.require(abs(position-17000) <= 2 and abs(float(info["planned_pulse"])-17000) <= 1,
              "Stationary position differs from protocol start")
    return position


def run():
    file = ROOT / "protocol.json"
    protocol = t.c.read(file)
    t.require(t.sha(file) == (ROOT / "protocol.sha256").read_text().strip() and
              protocol == inputs(), "Repeat protocol changed")
    with t.locked(ROOT), t.locked(t.ROOT / "manifest/formal_a", "hardware.lock"):
        t.require(not (ROOT / "session.json").exists(), "Repeat session already attempted")
        t.require(input(f"Confirm site and scope. Type {ID}: ").strip() == ID,
                  "Site confirmation required")
        session = uuid4().hex
        t.save(ROOT / "session.json", dict(id=session, protocol=ID))
        results = []
        for i in range(1, N + 1):
            folder = ROOT / "attempts" / session / str(i)
            folder.mkdir(parents=True)
            (folder / "limits.txt").write_text(
                " ".join(str(x) for x in (*prior.LIMITS.values(), prior.TABLE)) + "\n", encoding="ascii")
            state(folder, "pre")
            rc = None
            try:
                rc = subprocess.call([str(prior.EXE), "--capture", "SOFT", str(folder)])
            finally:
                t.save(folder / "exit.json", dict(returncode=rc))
                post = state(folder, "post")
            t.require(rc == 0, "Native capture incomplete")
            output = prior.inspect(folder, "SOFT", protocol["route"])
            output.update(repeat=i, post_pulse=post)
            t.save(folder / "analysis.json", dict(output, evidence={p.name:t.sha(p) for p in folder.iterdir()}))
            results.append(output)
            print(output, flush=True)
        t.save(ROOT / "results.json", dict(trials=results, all_within_tolerance=all(
            result["position_within_10_pulse"] for result in results)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("freeze", "run"))
    if parser.parse_args().operation == "run":
        run()
    else:
        protocol = inputs()
        session = t.c.read(prior.FOLDER / "session.json")["id"]
        historical = prior.FOLDER / "attempts" / t.identifier(session) / "SOFT"
        t.require(prior.inspect(historical, "SOFT", protocol["route"])["offset_pulse"] == 7,
                  "AB01 SOFT replay mismatch")
        ROOT.mkdir()
        file = ROOT / "protocol.json"
        t.save(file, protocol)
        file.with_suffix(".sha256").write_text(t.sha(file) + "\n", encoding="ascii")
        print(protocol)


if __name__ == "__main__":
    main()
