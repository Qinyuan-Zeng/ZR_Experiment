"""V2.0 development-only point tables. Units: pulse, mm/s, mm/s², ms."""
from collections import Counter
from itertools import product
from math import cos, pi, sin
from random import Random

ID = "Z-V2-DEV-01"
SESSIONS = ("S1", "S2", "S3", "S4", "S5")
REST_SECONDS = 120
PRE_HOLD_MS = 1000
LO, HI, RESERVE, FOLLOW, MIN_STOP, RESPONSE = 0, 37000, 4000, 500, .99, 50
TRANSFER_CAP, MEASURE_CAP = 5, 25


def trap(group, start, target, speed, acc, hold, **fields):
    return dict(group=group, backend="TRAP", start=start, target=target, speed=speed,
                acc=acc, hold_ms=hold, knots=[], **fields)


def pvt(group, start, target, speed, acc, hold, shape, knots, **fields):
    return dict(group=group, backend="PVT", start=start, target=target, speed=speed,
                acc=acc, hold_ms=hold, shape=shape, knots=knots, **fields)


def approach(group, target, speed, direction):
    start = max(10000, min(22000, target - 4000*direction))
    return trap(group, start, target, speed, 600, 4000)


def dual(group, target, direction, high, low, soft):
    distance = min(6500, target-10000 if direction==1 else 22000-target)
    start = target - direction*distance
    acc = 400
    up, transition, down = [1000*v/acc for v in (high, high-low, low)]
    x2 = target - direction*soft
    x1 = x2 - direction*(high+low)*transition/2
    t1 = up + (direction*(x1-start)-high*up/2)/high
    t2 = t1+transition
    t3 = t2+(soft-low*down/2)/low
    knots = [[0,start,0], [up,start+direction*high*up/2,direction*high],
             [t1,x1,direction*high], [t2,x2,direction*low],
             [t3,target-direction*low*down/2,direction*low], [t3+down,target,0]]
    return pvt(group,start,target,high,acc,4000,"dual_speed",knots,
               low_speed=low, soft_distance_pulse=soft, ramp_start_pulse=x1,
               switch_pulse=x2)


def sine_scan(direction, peak, rate):
    start = 11000 if direction == 1 else 21000
    low = 2
    mean, amp = (peak+low)/2, (peak-low)/2
    ramp = low*1000/100
    span = round(mean*2*pi*amp*1000/rate + low*ramp)
    target = start + direction*span
    duration = (span-low*ramp)/mean
    knots = [[0,start,0]]
    for k in range(33):
        u = k/32
        knots.append([ramp+u*duration,
                      start + direction*(low*ramp/2+duration*(mean*u-amp*sin(2*pi*u)/(2*pi))),
                      direction*(mean-amp*cos(2*pi*u))])
    knots.append([2*ramp+duration,target,0])
    return pvt("C2",start,target,peak,rate,1000,"sine",knots, low_speed=low)


def matrix():
    speeds = (2,4,6,10,12,15,20)
    a = [trap("A",10000,22000,v,400,1000,cell="positive") for v in speeds for _ in range(7)]
    a.append(trap("A",10000,22000,10,400,1000,cell="positive"))
    for v in (*speeds,4,12,20):
        a.extend((trap("A",10000,22000,v,400,1000,cell="core"),
                  trap("A",22000,10000,v,400,1000,cell="core")))
    b = [approach("B", target, speed, d)
         for target, speed in product((11000,13000,15000,17000,18500,20500),(5,10,15,20))
         for d in (1,1,1,-1,-1)]
    # Use the stated independent-test axes only in E: no 12k/16k/19.5k terminal
    # position or 7.5/12.5/17.5 command speed is selected here.
    c1 = []
    anchors = ((16500,1),(16500,-1),(18500,1),(14000,-1),(20000,1),(14000,1))
    for i in range(25):
        target,d = anchors[i%len(anchors)]
        c1.append(dual("C1",target,d,(15,18,20)[i//len(anchors)%3],
                       (2,4,6,8)[i%4],(1200,1800,2400)[(i//3)%3]))
    c2 = [trap("C2",10000 if i%2==0 else 22000,22000 if i%2==0 else 10000,
               speed,acc,1000,shape="long_ramp")
          for i,(speed,acc) in enumerate(product((10,15,20),(50,100,150)))]
    c2 += [sine_scan(d,v,a) for v,a,d in ((10,75,1),(10,120,-1),(15,75,-1),
                                          (15,120,1),(20,75,1),(20,120,-1))]
    d1 = [approach("D1",x,v,d) for x,v,d in ((14000,5,1),(14000,15,-1),
          (16500,15,1),(16500,20,-1),(18500,20,1),(20000,5,-1))]
    d1.extend((dual("D1",18500,1,20,6,1800),dual("D1",18500,-1,18,4,2400)))
    return a,b,c1,c2,[dict(slot,condition=f"D1-{i+1:02d}") for i,slot in enumerate(d1)]


def make_plan():
    rng = Random(20261202)
    a,b,c1,c2,d1 = matrix()
    references = {v:[] for v in (6,10)}
    rest_a = []
    for row in a:
        slots = references.get(row["speed"])
        if row["target"] == 22000 and slots is not None and len(slots)<8:
            slots.append(row)
        else:
            rest_a.append(row)
    sessions = {s:[] for s in SESSIONS}
    offset = 0
    for group in (rest_a,b,c1,c2):
        rng.shuffle(group)
        for i,row in enumerate(group):
            sessions[SESSIONS[(offset+i)%4]].append(row)
        offset += len(group)
    for s in SESSIONS[:4]:
        middle = sessions[s]
        rng.shuffle(middle)
        half = len(middle)//2
        sessions[s] = [
            [dict(references[10].pop(),anchor="start"),*middle[:half],
             dict(references[10].pop(),anchor="end")],
            [dict(references[6].pop(),anchor="start"),*middle[half:],
             dict(references[6].pop(),anchor="end")],
        ]
    middle = [r for r in d1 for _ in range(5 if r is not d1[0] else 1)]
    rng.shuffle(middle)
    sessions["S5"] = [[dict(d1[0],anchor="start"),*middle[i:i+18],
                       dict(d1[0],anchor="end")] for i in (0,18)]
    for s, blocks in sessions.items():
        order=0
        for b, block in enumerate(blocks,1):
            for i, row in enumerate(block):
                order+=1
                block[i]=dict(row,id=f"{s}-{order:03d}",session=s,block=b,order=order,
                              role="fit" if s!="S5" else "tune")
        sessions[s]=[row for block in blocks for row in block]
    flat = [row for rows in sessions.values() for row in rows]
    assert Counter(r["group"] for r in flat)=={"A":70,"B":120,"C1":25,"C2":15,"D1":40}
    return sessions

