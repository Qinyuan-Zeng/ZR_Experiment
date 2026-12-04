"""Section 5 offline acceptance, using temporary files and native --plan only."""
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import blind_capture as b
import dev_plan
from blind_plan import E_TARGETS, E_SPEEDS, SESSIONS, make_blind_plan
from check_dev_capture import resume_test


def check_matrix(plan):
    assert list(plan) == list(SESSIONS)
    assert [len(v) for v in plan.values()] == [45, 45]
    assert plan == make_blind_plan()
    rows = [t for slots in plan.values() for t in slots]
    assert len({t["id"] for t in rows}) == 90
    assert all(t["role"] == "blind" and t["hold_ms"] == 4000 for t in rows)
    assert Counter(t["group"] for t in rows) == {"D2": 40, "E": 50}
    assert Counter(t["subset"] for t in rows if t["group"] == "E") == {"single": 36, "dual": 14}
    assert Counter(t["condition"] for t in rows if t["group"] == "D2") == {
        f"D2-{i:02d}": 5 for i in range(1, 9)}
    references = {f"D2-{i+1:02d}": t for i, t in enumerate(dev_plan.matrix()[4])}
    for t in (t for t in rows if t["group"] == "D2"):
        for key in ("backend", "start", "target", "speed", "acc", "hold_ms", "knots"):
            assert t[key] == references[t["condition"]][key], t["id"]

    for session, slots in plan.items():
        assert Counter(t["group"] for t in slots) == {"D2": 20, "E": 25}
        assert Counter(t["subset"] for t in slots if t["group"] == "E") == {"single": 18, "dual": 7}
        dual = [t for t in slots if t.get("subset") == "dual"]
        for key, levels in (("speed", {12.5, 17.5}), ("low_speed", {3, 5}),
                            ("soft_distance_pulse", {1500, 2100})):
            bins = Counter(t[key] for t in dual)
            assert set(bins) == levels and sorted(bins.values()) == [3, 4], (session, key, bins)
        expected = (4, 3) if session == "B1" else (3, 4)
        assert tuple(sum(t["low_speed"] == v for t in dual) for v in (3, 5)) == expected
        assert tuple(sum(t["soft_distance_pulse"] == v for t in dual) for v in (1500, 2100)) == expected
        assert len({(t["low_speed"], t["soft_distance_pulse"]) for t in dual}) == 4
        assert Counter(t["target"] for t in dual) == {16000: 5, 19500: 2}
        assert Counter(t["target"] > t["start"] for t in dual) == {True: 5, False: 2}
        assert [t["id"] for t in slots] == [f"{session}-{i:03d}" for i in range(1, 46)]
        for block in (1, 2):
            group = [t for t in slots if t["block"] == block]
            assert group[0]["anchor"] == "start" and group[-1]["anchor"] == "end"
            assert all("anchor" not in t for t in group[1:-1])
            assert all(t["group"] == "D2" and t["condition"] == f"D2-{block:02d}"
                       for t in (group[0], group[-1]))
    assert [t["id"] for t in plan["B1"] if "anchor" in t] == [
        "B1-001", "B1-023", "B1-024", "B1-045"]

    dev = [t for slots in dev_plan.make_plan().values() for t in slots]
    e = [t for t in rows if t["group"] == "E"]
    assert {t["target"] for t in e} == set(E_TARGETS)
    assert {t["speed"] for t in e} == set(E_SPEEDS)
    assert {t["target"] for t in e}.isdisjoint(t["target"] for t in dev)
    assert {t["speed"] for t in e}.isdisjoint(t["speed"] for t in dev)
    single = [t for t in e if t["subset"] == "single"]
    dual = [t for t in e if t["subset"] == "dual"]
    cells = Counter((t["target"], t["speed"], t["target"] > t["start"]) for t in single)
    assert len(cells) == 18 and all(n == (3 if k[2] else 1) for k, n in cells.items())
    assert all(t["backend"] == "TRAP" and t["acc"] == 600 for t in single)
    assert all(t["backend"] == "PVT" for t in dual)
    assert {t["low_speed"] for t in dual} == {3, 5}
    assert 3 not in {t["low_speed"] for t in dev if t["group"] == "C1"}
    assert {t["target"] for t in dual} == {16000, 19500}
    assert {t["speed"] for t in dual} == {12.5, 17.5}
    assert {t["soft_distance_pulse"] for t in dual} == {1500, 2100}
    assert sorted(Counter((t["low_speed"], t["soft_distance_pulse"]) for t in dual).values()) == [3, 3, 4, 4]
    assert all(t["target"] > t["start"] for t in dual if t["target"] == 19500)


def rejected(path, expected):
    try:
        b.verify_seal(path)
    except ValueError as error:
        assert expected in str(error), str(error)
    else:
        raise AssertionError(f"Expected seal rejection: {expected}")


def check_seal(folder, plan):
    seal = folder / "temporary_seal.json"
    rejected(seal, "模型尚未冻结封存")
    fixtures = [b.HERE / n for n in ("blind_capture.py", "blind_plan.py", "dev_plan.py",
                                     "dev_capture.py", "check_dev_capture.py", "a0.py")]
    files = {p.relative_to(b.SEAL_ROOT).as_posix(): b.digest(p) for p in fixtures}
    payload = dict(status="frozen", files=files, blind_plan_sha256=b.plan_digest(plan))
    seal.write_text(json.dumps(payload), encoding="utf-8")
    assert b.verify_seal(seal) == b.digest(seal)
    for name in files:
        invalid = dict(payload, files=dict(files))
        invalid["files"][name] = "0" * 64
        seal.write_text(json.dumps(invalid), encoding="utf-8")
        rejected(seal, "封条文件哈希不符")
    seal.write_text(json.dumps(dict(payload, blind_plan_sha256="0" * 64)), encoding="utf-8")
    rejected(seal, "盲测点表哈希不符")


def main():
    plan = make_blind_plan()
    check_matrix(plan)
    b.blind_preview(plan)
    with TemporaryDirectory() as temp:
        folder = Path(temp)
        b1 = plan["B1"]
        first = [t for t in b1 if t["block"] == 1]
        second = [t for t in b1 if t["block"] == 2]
        resume_test(folder, first[:3] + first[-1:] + [second[0], second[-1]])
        check_seal(folder, plan)
    print("离线回归通过：D2/E 分配与工况隔离、90 条 native 点表、模拟续采、临时封条缺失与篡改门禁。")


if __name__ == "__main__":
    main()
