"""V2.0 sealed blind point tables: D2 cross-session and E unseen conditions.

Units follow dev_plan: pulse, mm/s, mm/s^2, ms. Nothing here reads a current label.
"""
from collections import Counter
from random import Random

import dev_plan as p

ID = "Z-V2-BLIND-01"
SESSIONS = ("B1", "B2")
SEED = 20261203
E_TARGETS = (12000, 16000, 19500)
E_SPEEDS = (7.5, 12.5, 17.5)
E_DUAL_TARGETS = (16000, 19500)
E_DUAL_HIGH = (12.5, 17.5)
E_DUAL_LOW = (3, 5)
E_DUAL_SOFT = (1500, 2100)


def d2_conditions():
    """Same eight conditions as D1; only the label and the sealed session differ."""
    d1 = p.matrix()[4]
    assert len(d1) == 8
    return [dict(slot, group="D2", condition=f"D2-{i+1:02d}") for i, slot in enumerate(d1)]


def e_single():
    """Per cell: 3 forward and 1 reverse, split 2/2 over B1/B2, forward-heavy like the process."""
    rows = {s: [] for s in SESSIONS}
    for ti, target in enumerate(E_TARGETS):
        for si, speed in enumerate(E_SPEEDS):
            cell = ti*len(E_SPEEDS)+si
            first, second = SESSIONS[cell % 2], SESSIONS[(cell+1) % 2]
            label = f"E-S-{target}-{speed:g}"
            for who, direction in ((first, 1), (second, -1), (first, 1), (second, 1)):
                rows[who].append(dict(p.approach("E", target, speed, direction),
                                      condition=label, subset="single"))
    return rows


def e_dual():
    """Unseen dual-speed landings: high 12.5/17.5 to unseen low 3/5 mm/s, soft 1500/2100 pulse."""
    specs = []
    for target in E_DUAL_TARGETS:
        for high in E_DUAL_HIGH:
            for low in E_DUAL_LOW:
                specs.append((target, 1, high, low))
    for high in E_DUAL_HIGH:
        for low in E_DUAL_LOW:
            specs.append((16000, -1, high, low))
    specs += [(16000, 1, 12.5, 3), (16000, 1, 17.5, 5)]
    rows = {s: [] for s in SESSIONS}
    # Split each base pair (same target, direction and high speed) across the
    # two sessions. Assign distance independently of terminal speed: each
    # session contains all four low-speed × soft-distance combinations.
    b1_slots = {0, 3, 5, 6, 8, 11, 12}
    short_soft_slots = {0, 4, 5, 8, 9, 11, 13}
    for k, (target, direction, high, low) in enumerate(specs):
        soft = E_DUAL_SOFT[0] if k in short_soft_slots else E_DUAL_SOFT[1]
        label = f"E-D-{target}-{'F' if direction == 1 else 'R'}-{high:g}-{low:g}-{soft}"
        session = "B1" if k in b1_slots else "B2"
        rows[session].append(dict(p.dual("E", target, direction, high, low, soft),
                                  condition=label, subset="dual"))
    return rows


def make_blind_plan():
    rng = Random(SEED)
    d2 = d2_conditions()
    single, dual = e_single(), e_dual()
    plan = {}
    for s in SESSIONS:
        other = SESSIONS[1-SESSIONS.index(s)]
        middle = []
        for i, slot in enumerate(d2, 1):
            if i == 1:
                n = 1 if s == "B1" else 0
            elif i == 2:
                n = 1 if s == "B2" else 0
            else:
                n = 3 if (i % 2 == 1) == (s == "B1") else 2
            middle += [dict(slot) for _ in range(n)]
        middle += single[s]+dual[s]
        rng.shuffle(middle)
        cut = (len(middle)+1)//2
        blocks = []
        for b, (rows, anchor) in enumerate(((middle[:cut], d2[0]), (middle[cut:], d2[1])), 1):
            blocks.append([dict(anchor, anchor="start"), *rows, dict(anchor, anchor="end")])
        order, flat = 0, []
        for b, block in enumerate(blocks, 1):
            for row in block:
                order += 1
                flat.append(dict(row, id=f"{s}-{order:03d}", session=s, block=b, order=order, role="blind"))
        plan[s] = flat
    rows = [t for slots in plan.values() for t in slots]
    assert [len(v) for v in plan.values()] == [45, 45]
    assert Counter(t["group"] for t in rows) == {"D2": 40, "E": 50}
    assert Counter(t["subset"] for t in rows if t["group"] == "E") == {"single": 36, "dual": 14}
    assert Counter(t["condition"] for t in rows if t["group"] == "D2") == {f"D2-{i:02d}": 5 for i in range(1, 9)}
    assert all(sum(t["group"] == "D2" for t in v) == 20 for v in plan.values())
    assert all(sum(t["group"] == "E" for t in v) == 25 for v in plan.values())
    return plan
