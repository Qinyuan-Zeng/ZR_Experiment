"""Run the frozen SB-2 comparison and preserve its diagnostic-only captures."""
import argparse
from pathlib import Path
import subprocess
from uuid import uuid4

import turn_probe as t
import turn_diagnostic as d

np, pd = t.np, t.pd
ID = "Z-TURN-SB2-AB01"
FOLDER = t.HERE / "turn_diagnostics" / ID
EXE = t.ROOT / "bin/x64/Release/turn_probe_variants/ZRFrictionCurrent.exe"
SOURCE = t.ROOT / "src/turn_probe_variants.cpp"
ROUTES = dict(LONG=(18000, 15000, 18000, 400),
              SHIFT=(18000, 16000, 18000, 400),
              SOFT=(17000, 15000, 17000, 300))
LIMITS = dict(lo=0, hi=37000, reserve=4000, follow=500, stop=.99, response=50)
TABLE = 1


def code():
    include = t.ROOT.parent / "02_等效惯性电流辨识/include"
    paths = (EXE, EXE.with_name("gts.dll"), SOURCE, Path(__file__),
             t.ROOT / "src/turn_probe_diag.cpp", Path(t.__file__), Path(d.__file__),
             *(include / f for f in ("matched_batch.hpp", "matched_motion.hpp", "watch_capture.hpp")))
    return {p.name: t.sha(p) for p in paths}


def preview():
    answer = {}
    for name, (start, apex, end, accel) in ROUTES.items():
        result = subprocess.check_output([str(EXE), "--plan", name], text=True)
        k = np.loadtxt(result.splitlines(), delimiter=",", skiprows=1)
        t.require(k.shape == (7, 3) and np.isfinite(k).all(), "Invalid point table")
        np.testing.assert_array_equal(k[::3, 1], [start, apex, end])
        np.testing.assert_array_equal(k[:, 2], [0, -10, -10, 0, 10, 10, 0])
        dt = np.diff(k[:, 0])
        t.require(k[0, 0] == 0 and np.all(dt > 0), "Noncontinuous point table")
        np.testing.assert_allclose(np.diff(k[:, 2]) / dt * 1000,
                                   [-accel, 0, accel, accel, 0, -accel])
        np.testing.assert_allclose(np.diff(k[:, 1]), dt * (k[1:, 2] + k[:-1, 2]) / 2)
        l = LIMITS
        clearance = min(apex - l["lo"], l["hi"] - start)
        need = l["reserve"] + l["follow"] + 10 + 50*l["response"] + 2500/(2*l["stop"])
        t.require(clearance >= need, "Insufficient PVT clearance")
        answer[name] = dict(knots=k.tolist(), remaining_stop_margin_pulse=clearance-need)
    return answer


def verify_frames(x, plan, velocity, start, arrive, target, knots):
    center = start + round(knots[3][0] * 20)
    window = np.arange(center - 1600, center + 1601)
    t.require(window[0] >= start and window[-1] < arrive, "Turn observation incomplete")
    i = int(window[np.argmin(plan[window])])
    j = int(window[np.argmin(x[window])])
    t.require(abs(plan[i] - target) <= 1 and i > window[0] and i < window[-1] and
              np.any(velocity[i-50:i] < 0) and np.any(velocity[i+1:i+51] > 0),
              "Planner apex or sign reversal missing")
    sample = np.arange(start+100, arrive-100, 100)
    speed = (x[sample+100]-x[sample-100])/10
    enter = (sample < j) & (speed <= -.6)
    leave = (sample > j) & (speed >= .6)
    incoming = sample[1:][enter[:-1] & enter[1:]]
    outgoing = sample[:-1][leave[:-1] & leave[1:]]
    t.require(len(incoming) > 0 and len(outgoing) > 0, "No sustained encoder reversal")
    peaks = [float(np.quantile(-speed[sample < j], .95)), float(np.quantile(speed[sample > j], .95))]
    t.require(min(peaks) >= 9 and np.max(np.abs(speed)) <= 50, "Speed envelope failed")
    return dict(planner_min_pulse=float(plan[i]), encoder_min_pulse=float(x[j]),
                offset_pulse=float(x[j]-target), encoder_at_planner_apex_pulse=float(x[i]),
                planner_at_encoder_apex_pulse=float(plan[j]), encoder_apex_ms=(j-start)*.05,
                measured_p95_speed_mm_s=peaks,
                sign_bracket_ms=(int(outgoing[0])-int(incoming[-1]))*.05)


def inspect(folder, name, route):
    read = lambda suffix: pd.read_csv(folder/suffix)
    m = dict(line.split("=", 1) for line in (folder/"native.txt").read_text().splitlines() if "=" in line)
    t.require(m.get("route") == name and m.get("outcome") == "complete" and
              m.get("watch_contiguous") == "1" and m.get("trap_restored") == "1", "Native capture incomplete")
    plan = route["knots"]
    np.testing.assert_allclose([list(map(float, m[f"knot_{k}"].split(","))) for k in range(7)], plan)
    w = read("watch.csv")
    frames = np.arange(len(w))
    tick = w.card_tick_raw.to_numpy(dtype=np.int64)
    t.require(len(w) > 40000 and np.isfinite(w.to_numpy(dtype=float)).all() and
              np.array_equal(w.frame, frames) and np.array_equal((tick-tick[0]) % 2**32, frames),
              "Watch frame gap or nonfinite value")
    batch = read("watch_batches.csv")
    t.require(batch.column.to_list() == [1, 2, 3, 4, 5] and batch.rc.eq(0).all() and
              batch["count"].eq(len(w)).all(), "Watch column integrity failed")
    def event(key):
        n = (int(m[key+"_tick"])-int(tick[0])) % 2**32
        t.require(n < len(w), "Event outside capture")
        return n

    pre, pre_end, start, arrive, tail, tail_end = (event(key) for key in
        ("initial_hold_begin", "initial_hold_end", "start_after", "arrival",
         "terminal_hold_begin", "terminal_hold_end"))
    t.require(pre < pre_end <= start < arrive <= tail < tail_end, "Event order invalid")
    x = w.encoder_position_raw.to_numpy()
    p = w.planner_position_watch.to_numpy()
    first, target, last, _ = ROUTES[name]
    for a, b, point in ((pre, pre_end, first), (tail, tail_end, last)):
        values = x[a:b+1]
        t.require(len(values) >= 20000 and np.max(np.abs(values-point)) <= 10 and
                  np.ptp(values) <= 10 and np.max(np.abs(p[a:b+1]-point)) <= 2, "HOLD verification failed")
    result = verify_frames(x, p, w.planner_velocity_watch.to_numpy(), start, arrive, target, plan)
    result.update(route=name, target_pulse=target, frames=len(w), state="diagnostic_only",
                  position_within_10_pulse=abs(result["offset_pulse"]) <= 10)
    return result


def run():
    p = t.c.read(FOLDER/"protocol.json")
    t.require(p["id"] == ID and p["code"] == code() and p["routes"] == preview() and
              p["limits"] == LIMITS and p["table"] == TABLE and
              t.sha(FOLDER/"protocol.json") == (FOLDER/"protocol.sha256").read_text().strip(), "Seal mismatch")
    with t.locked(FOLDER), t.locked(t.ROOT/"manifest/formal_a", "hardware.lock"):
        t.require(not (FOLDER/"session.json").exists(), "Session already attempted")
        t.require(input(f"Confirm site and scope. Type {ID}: ").strip() == ID, "Approval missing")
        session = uuid4().hex
        t.save(FOLDER/"session.json", dict(id=session, protocol=ID, code=p["code"]))
        results = []
        for name, route in p["routes"].items():
            if name == "SOFT" and not all(r["offset_pulse"] >= 10 for r in results):
                break
            folder = FOLDER/"attempts"/session/name
            folder.mkdir(parents=True)
            def state(out):
                f = folder/(out+".txt")
                readback = subprocess.run([str(EXE), "--state"], capture_output=True, text=True)
                f.write_text(readback.stdout+readback.stderr, encoding="utf-8")
                t.require(readback.returncode == 0, "Independent check failed: "+str(f))
                return t.read_state(f, LIMITS), dict(
                    line.split("=", 1) for line in f.read_text().splitlines() if "=" in line)
            (folder/"limits.txt").write_text(" ".join(str(x) for x in (*LIMITS.values(), TABLE))+"\n", encoding="ascii")
            x, fields = state("before_transfer")
            wanted = ROUTES[name][0]
            t.require(16990 <= x <= 18010, "Site position outside current authorization")
            if abs(x-wanted) > 2 or abs(float(fields["planned_pulse"])-wanted) > 1:
                try:
                    rc = subprocess.call([str(EXE), "--transfer", name, str(folder)])
                finally:
                    state("after_transfer")
                t.require(rc == 0, "Transfer failed; stop session")
            x, fields = state("pre")
            t.require(abs(x-wanted) <= 2 and abs(float(fields["planned_pulse"])-wanted) <= 1, "First knot not ready")
            try:
                rc = subprocess.call([str(EXE), "--capture", name, str(folder)])
            finally:
                state("post")
            t.require(rc == 0, "Capture failed; stop session")
            result = inspect(folder, name, route)
            t.save(folder/"analysis.json", dict(result, inputs={f.name:t.sha(f) for f in folder.iterdir()}))
            results.append(result)
            print(result, flush=True)
        t.save(FOLDER/"results.json", results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("freeze", "run"))
    args = parser.parse_args()
    if args.operation == "run":
        run()
    else:
        p = dict(id=ID, limits=LIMITS, table=TABLE, transfer_mm_s=2, transfer_cap_mm_s=5,
                 scope="LONG and SHIFT; SOFT if both offsets >=10 pulse", routes=preview(), code=code())
        FOLDER.mkdir()
        t.save(FOLDER/"protocol.json", p)
        (FOLDER/"protocol.sha256").write_text(t.sha(FOLDER/"protocol.json")+"\n", encoding="ascii")
        print(p["id"], p["scope"], p["routes"])


if __name__ == "__main__":
    main()
