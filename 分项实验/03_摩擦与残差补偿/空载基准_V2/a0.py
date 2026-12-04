"""V2.0 A0 only. Start via Codex or the interactive launcher."""
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "scripts"))
from a0_replay import digest, require
from a_formal import locked
from b1_run import fields, read_state
from quality import check_trial

ID = "Z-V2-A0-01"
DIR = HERE / "manifest" / ID
EXE = ROOT / "bin/x64/Release/v2_a0/ZRFrictionCurrent.exe"
LIMITS = dict(lo=0, hi=37000, reserve=4000, follow=500, stop=.99, response=50)
PLAN = []
for speed in (2, 10, 20):
    for stroke in (4000, 8000):
        for sign in (1, -1):
            target = 16000 + sign * stroke // 2
            PLAN.append(dict(id=f"A0-{'P' if sign == 1 else 'N'}{stroke//1000}-V{speed}",
                             start=target-sign*stroke, target=target, sign=sign, speed=speed,
                             stroke=stroke, hold_ms=1000))


def write(path, obj):
    with path.open("x", encoding="utf8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)


def definition():
    source = ROOT.parent / "02_等效惯性电流辨识/include"
    files = [Path(__file__), HERE/"quality.py", HERE/"方案原文.docx", EXE,
             EXE.with_name("gts.dll"), ROOT/"src/v2_a0_capture.cpp", ROOT/"src/e_scan.cpp",
             *[ROOT/"scripts"/n for n in ("a0_replay.py","a_formal.py","b1_run.py")],
             *[source/n for n in ("matched_batch.hpp","matched_motion.hpp","watch_capture.hpp")]]
    return dict(id=ID, slots=PLAN, limits=LIMITS, acc_mm_s2=400, transfer_mm_s=2,
                transfer_acc_mm_s2=20, transfer_guard_mm_s=5, measurement_guard_mm_s=25,
                scale_pulse_mm=1000, raw_mA=1.2, watch_us=50, grid_ms=5,
                files={str(p.relative_to(ROOT.parent)):digest(p) for p in files})


def metrics(raw, t):
    m = fields(raw / (t["id"] + ".txt"))
    df = pd.read_csv(raw / (t["id"] + ".csv"))
    tick0 = int(df.card_tick_raw.iloc[0])
    x = df.encoder_position_raw.to_numpy(dtype=float)
    current = df.current_feedback_raw.to_numpy(dtype=float)
    def at(event):
        return (int(m[event+"_tick"]) - tick0) % 2**32
    def grid(begin, end):
        return np.arange(at(begin), at(end)+1, 100)
    quiet = grid("setup_hold_begin", "setup_hold_end")
    noise = np.abs(np.diff(x[quiet])/5)
    idx = grid("approach_after", "approach_settled")
    v = t["sign"] * np.diff(x[idx])/5
    idx = idx[1:]
    close = np.abs(v-t["speed"]) <= .1*t["speed"]
    valid = close & (v >= 2)
    runs = np.diff(np.r_[False, valid, False].astype(int))
    lengths = np.flatnonzero(runs == -1) - np.flatnonzero(runs == 1)
    reached = np.flatnonzero(close)
    require(len(reached) > 0, "No nominal speed observed")
    # Common central 1 mm, shared by both stroke lengths and directions.
    central = close & (np.abs(x[idx]-16000) <= 500)
    require(central.any(), "No common-position cruise samples")
    return dict(noise_p95_mm_s=float(np.percentile(noise,95)), noise_max_mm_s=float(noise.max()),
                longest_eligible_points=int(max(lengths, default=0)),
                first_speed_band_distance_mm=float(abs(x[idx[reached[0]]]-t["start"])/1000),
                last_speed_band_to_target_mm=float(abs(x[idx[reached[-1]]]-t["target"])/1000),
                cruise_current_raw=float(np.median(current[idx[central]])),
                passed=bool(max(lengths, default=0)>=5 and noise.max()<2))


def read_card(path):
    p = subprocess.run([EXE,"--state"],capture_output=True)
    path.write_bytes(p.stdout+p.stderr)
    require(p.returncode == 0,"Independent card read failed")
    return read_state(path,LIMITS)


def capture():
    DIR.mkdir(parents=True,exist_ok=True)
    spec = definition()
    protocol = DIR/"protocol.json"
    with locked(DIR):
        if protocol.exists():
            require(json.loads(protocol.read_text(encoding="utf8")) == spec,"Frozen inputs differ")
        answer = input("核实 1000 pulse/mm、1 raw=1.2 mA及电流通道极性，Z停稳、R固定、全路径空载、限位急停抱闸可用、现场有人。确认上列点表和保护后输入协议 ID，回车取消：")
        require(answer.strip() == ID,"Cancelled")
        if not protocol.exists():
            write(protocol,spec)
        run = datetime.now().astimezone().strftime("%Y%m%dT%H%M%S")+"-"+uuid4().hex[:8]
        accepted = {}
        for f in sorted(DIR.glob("attempts/*/accepted.json")):
            row = json.loads(f.read_text(encoding="utf8"))
            require(row["id"] not in accepted and row["protocol_sha256"] == digest(protocol) and
                    all(digest(ROOT/p)==h for p,h in row["quality"]["inputs"].items()),
                    "Accepted data changed or duplicated")
            accepted[row["id"]] = row
        for t in PLAN:
            if t["id"] in accepted:
                continue
            name = run+"-"+t["id"]
            attempt = DIR/"attempts"/name
            attempt.mkdir(parents=True)
            write(attempt/"binding.json",dict(session=run, authorization=answer, trial=t,
                  protocol_sha256=digest(protocol), time=datetime.now().astimezone().isoformat()))
            with locked(ROOT/"manifest/formal_a","hardware.lock"):
                read_card(attempt/"pre.txt")
                args = [*LIMITS.values(),1,t["id"],t["target"],t["sign"],t["speed"],1000,t["stroke"]]
                (attempt/"request.txt").write_text(" ".join(map(str,args)),encoding="ascii")
                try:
                    with (attempt/"console.txt").open("wb") as log:
                        p=subprocess.run([EXE,"--run-batch",ID,name],input=b"START\n",
                                         stdout=log,stderr=subprocess.STDOUT)
                finally:
                    read_card(attempt/"post.txt")
            require(p.returncode == 0, f"Acquisition stopped: {name}")
            raw = HERE/"data/raw"/ID/name
            q = check_trial(raw,t,LIMITS)
            m = metrics(raw,t)
            write(attempt/"metrics.json",m)
            require(m["passed"],f"Insufficient anchor or excessive quiet noise: {name}")
            row = dict(id=t["id"],session=run,quality=q,metrics=m,protocol_sha256=digest(protocol))
            write(attempt/"accepted.json",row)
            accepted[t["id"]] = row
        for t in PLAN[::2]:
            pos = accepted[t["id"]]["metrics"]["cruise_current_raw"]
            neg = accepted[t["id"].replace("-P","-N")]["metrics"]["cruise_current_raw"]
            require(pos > neg, f"Paired current polarity inconsistent: {t['id']}")
        print("12/12 预检通过。正负向中心区巡航电流差符号与冻结摩擦项一致。")


def preview():
    print(ID, "A0 预检候选。加减速 400 mm/s²，前后各稳定 1 s，转场 2 mm/s、20 mm/s²。")
    print("保护 0～37000 pulse，余量 4000，跟随误差 500 pulse，最低停减速 0.99 pulse/ms²，响应 50 ms；转场/测量速度保护 5/25 mm/s。")
    for t in PLAN:
        print(t["id"],t["start"],"→",t["target"],"pulse,",t["speed"],"mm/s")


if __name__ == "__main__":
    preview()
    if "--preview" not in sys.argv and input("输入 A0 进入现场确认，回车退出：").strip()=="A0":
        capture()


