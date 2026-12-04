"""No-parameter operator interface for the frozen V2.0 A0 controller."""
import csv
import ctypes
import json
import sys
import math
import time

import a0


def can_retry_stationary(attempt, native, metadata):
    """Recognize a single non-idle velocity read before any motion."""
    if native.get("GTN_Close.rc") != "0" or native.get("outcome") != "incomplete":
        return False
    info = a0.fields(metadata)
    if info.get("outcome") != "incomplete" or any(
        key.endswith("_tick") for key in info
    ):
        return False
    pre = attempt / "pre.txt"
    post = attempt / "post.txt"
    x = a0.read_state(pre, a0.LIMITS)
    if a0.read_state(post, a0.LIMITS) != x:
        return False
    for path in (pre, post):
        state = a0.fields(path)
        if any(state.get(key) != value for key, value in (
            ("enabled", "1"), ("moving", "0"), ("fault", "0"),
            ("limit_plus", "0"), ("limit_minus", "0"), ("mode", "2"),
        )):
            return False
    with metadata.with_suffix(".sdk.csv").open(newline="", encoding="utf8") as f:
        samples = list(csv.DictReader(f))
    if len(samples) != 1:
        return False
    sample = samples[0]
    return (
        sample["phase"] == "transfer" and float(sample["encoder_pulse"]) == x
        and abs(float(sample["planner_pulse"]) - x) <= 10
        and abs(float(sample["planner_vel_pulse_ms"])) <= .05
        and abs(float(sample["velocity_pulse_ms"])) > .05
        and not int(sample["status"]) & (1 << 10)
        and all(value == "0" for key, value in sample.items() if key.startswith("rc_"))
    )


def capture_with_retry():
    for retry_used in (False, True):
        try:
            a0.capture()
            return
        except ValueError as error:
            if not str(error).startswith("Acquisition stopped: "):
                raise
            attempt = a0.DIR / "attempts" / str(error).split(": ", 1)[1]
            native_path = attempt / "native.txt"
            native = a0.fields(native_path) if native_path.is_file() else {}
            reason = native.get("reason", "")
            metadata = None
            if not reason:
                raw = a0.HERE / "data/raw" / a0.ID / attempt.name
                binding = json.loads((attempt / "binding.json").read_text(encoding="utf8"))
                metadata = raw / (binding["trial"]["id"] + ".txt")
                if metadata.is_file():
                    reason = a0.fields(metadata).get("reason", "")
            if reason == "D_transfer_initial_state_not_idle":
                if not retry_used and can_retry_stationary(attempt, native, metadata):
                    with (attempt / "retry_decision.txt").open("x", encoding="utf8") as f:
                        f.write("发令前单帧测速异常，批前批后停稳且位置一致。重新独立读卡后最多续采一次。\n")
                    print("发令前单帧测速异常。已保存记录，重新独立读卡后尝试续采一次。", flush=True)
                    continue
                print("已停止：本条尚未发令，起始停稳检查未通过。请核对设备状态。")
            elif reason == "D_stopping_clearance_failed":
                position = a0.fields(attempt / "pre.txt")["position_pulse"]
                print(f"已停止：停车余量不足。批前 Z = {position} pulse。")
            else:
                raise
            print(f"诊断记录：{attempt}")
            sys.exit(1)


def read_card_with_retry(reader, path):
    reference = None
    for retry in range(4):
        try:
            position = reader(path)
        except ValueError as error:
            if str(error) != "Independent card read failed":
                raise
            state = a0.fields(path)
            expected = dict(reason="not_idle_or_not_aligned", moving="0", fault="0",
                            enabled="1", limit_plus="0", limit_minus="0",
                            core="2", axis="1", ready="0", mode="2", planner="0")
            if retry == 3 or state.get("GTN_Close.rc") != "0" or any(
                state.get(k) != v for k, v in expected.items()
            ):
                raise SystemExit(f"独立读卡未通过。记录：{path}") from None
            x, plan, v, pv, follow = (float(state.get(k, "nan")) for k in (
                "position_pulse", "planned_pulse", "velocity_pulse_s",
                "planned_velocity_pulse_s", "following_error_pulse"))
            if not (all(map(math.isfinite, (x, plan, v, pv, follow)))
                    and 0 <= x <= 32000 and abs(x-plan) <= 10 and abs(pv) <= 50
                    and abs(follow) <= a0.LIMITS["follow"] and abs(v) > 50
                    and (reference is None or abs(x-reference) <= 10)):
                raise SystemExit(f"停稳或位置复核未通过。记录：{path}") from None
            if reference is None:
                reference = x
            path.rename(path.with_name(f"{path.stem}-read-retry-{retry+1}.txt"))
            print(f"{path.stem} 短时测速超差，保留原读数并重新检查连续停稳。", flush=True)
            time.sleep(.2)
        else:
            if reference is not None and abs(position-reference) > 10:
                raise SystemExit(f"复核位置发生变化。记录：{path}")
            return position


def run(ask):
    print("第三阶段 V2.0｜A0 短行程预检")
    print("目的：检查短行程达速、制动距离、静置测速噪声、双向电流极性和巡航锚定样本。")
    print("运动：Z 轴空载自动转场，沿 4/8 mm 行程逐条执行正反向 TRAP 接近。")
    print("参数：2/10/20 mm/s，共 12 条，Watch 50 μs，评价网格 5 ms。")
    a0.preview()
    print("起点提示：自动转场前需满足停车余量。若 Z 在 0 pulse，请先由现场将轴移到已确认安全的起始位置（如 5,500 pulse）。")
    sys.stdout.flush()
    if not ask():
        return
    # The sealed controller expects one protocol-ID response. Supply it only
    # after the operator has accepted the displayed protocol and site conditions.
    def confirmed_protocol(prompt):
        if "输入协议 ID" not in prompt:
            raise RuntimeError("Unexpected prompt from sealed A0 controller")
        return a0.ID

    reader = a0.read_card
    a0.read_card = lambda path: read_card_with_retry(reader, path)
    a0.input = confirmed_protocol
    try:
        capture_with_retry()
    finally:
        a0.read_card = reader
        del a0.input


def confirm():
    message = (
        f"确认执行屏幕所示 {a0.ID} 的 A0 点表及保护设置？\n\n"
        "Z 已停稳，R 已固定，转场及测量路径空载无接触。\n"
        "限位、急停和抱闸可用，现场有人可以中止。\n"
        "已核对 1000 pulse/mm、1 raw = 1.2 mA 和电流通道极性。\n\n"
        "选“是”开始，选“否”退出。"
    )
    # MB_YESNO | MB_ICONQUESTION | MB_DEFBUTTON2. Only IDYES starts capture.
    return ctypes.windll.user32.MessageBoxW(
        None, message, "V2.0 A0 实机确认", 0x124
    ) == 6


if __name__ == "__main__":
    if sys.argv[1:] == ["--preview"]:
        run(lambda: False)
    elif not sys.argv[1:]:
        run(confirm)
    else:
        sys.exit("Unsupported A0 launcher option")
