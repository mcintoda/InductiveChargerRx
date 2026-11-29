#!/usr/bin/env python3
"""Remove every acute angle between two tracks that meet at a common end (same net, same layer).

For a pair a (P->A) and c (P->C) meeting at P with angle theta < 90 deg:
  * c is cut back to C' (distance d from P) and a short chord drops from C' perpendicular onto a, at Q;
    a is split at Q. The joints become 90 deg (Q) and 90 + theta (C'), and a still reaches P, so any other
    track, via or pad at P stays connected.
  * if P is a plain bend (only a and c there, no via / pad), a symmetric chamfer is used instead: both legs cut
    back by d and joined by a chord (two joints of 90 + theta / 2).
Repeats until no acute joint is left; refills the zones.  Run DRC afterwards.
    no_acute.py kicad/bath_monitor.kicad_pcb
"""
import math
import sys
from collections import defaultdict

import pcbnew

LIMIT = 89.5          # deg: anything below is acute (89.5 allows for nm rounding of 90 deg corners)
D_MAX = 0.35e6        # nm: how far back a leg is cut


def joints(b):
    ends = defaultdict(list)
    for t in b.GetTracks():
        if t.GetClass() != "PCB_TRACK" or t.GetStart() == t.GetEnd():
            continue
        for p in (t.GetStart(), t.GetEnd()):
            ends[(t.GetLayer(), t.GetNetCode(), p.x, p.y)].append(t)
    return ends


def far(t, p):
    return t.GetEnd() if t.GetStart() == p else t.GetStart()


def unit(p, q):
    dx, dy = q.x - p.x, q.y - p.y
    n = math.hypot(dx, dy)
    return dx / n, dy / n, n


def angle(p, a, c):
    ux, uy, _ = unit(p, a)
    vx, vy, _ = unit(p, c)
    return math.degrees(math.acos(max(-1.0, min(1.0, ux * vx + uy * vy))))


def seg(b, like, s, e):
    t = pcbnew.PCB_TRACK(b)
    t.SetStart(s); t.SetEnd(e); t.SetWidth(like.GetWidth()); t.SetLayer(like.GetLayer()); t.SetNet(like.GetNet())
    b.Add(t)
    return t


def anchored(b, p, layer, net):
    for t in b.GetTracks():
        if t.GetClass() == "PCB_VIA" and t.GetNetCode() == net and t.HitTest(p):
            return True
    for fp in b.GetFootprints():
        for pad in fp.Pads():
            if pad.GetNetCode() == net and pad.IsOnLayer(layer) and pad.HitTest(p):
                return True
    return False


def V(x, y):
    return pcbnew.VECTOR2I(int(round(x)), int(round(y)))


def fix_one(b, key, a, c):
    layer, net, x, y = key
    P = pcbnew.VECTOR2I(x, y)
    A, C = far(a, P), far(c, P)
    th = math.radians(angle(P, A, C))
    ux, uy, la = unit(P, A)
    vx, vy, lc = unit(P, C)
    others = len(joints_cache[key]) > 2 or anchored(b, P, layer, net)
    if not others:
        d = min(D_MAX, 0.45 * la, 0.45 * lc)
        A1, C1 = V(x + ux * d, y + uy * d), V(x + vx * d, y + vy * d)
        b.Remove(a); b.Remove(c)
        seg(b, a, A1, A); seg(b, c, C1, C); seg(b, a, A1, C1)
        return
    # c cut back, perpendicular chord onto a; if a is too short for the foot, swap roles
    if min(D_MAX, 0.6 * lc) * math.cos(th) > 0.8 * la and min(D_MAX, 0.6 * la) * math.cos(th) <= 0.8 * lc:
        a, c, A, C, ux, uy, vx, vy, la, lc = c, a, C, A, vx, vy, ux, uy, lc, la
    d = min(D_MAX, 0.6 * lc, 0.8 * la / max(math.cos(th), 1e-6))
    C1 = V(x + vx * d, y + vy * d)
    q = d * math.cos(th)
    Q = V(x + ux * q, y + uy * q)
    b.Remove(a); b.Remove(c)
    seg(b, a, P, Q); seg(b, a, Q, A)
    seg(b, c, C1, C); seg(b, c, Q, C1)


def main():
    global joints_cache
    f = sys.argv[1]
    b = pcbnew.LoadBoard(f)
    total = 0
    for _ in range(20):
        joints_cache = joints(b)
        todo = []
        for key, ts in joints_cache.items():
            P = pcbnew.VECTOR2I(key[2], key[3])
            for i in range(len(ts)):
                for j in range(i + 1, len(ts)):
                    if angle(P, far(ts[i], P), far(ts[j], P)) < LIMIT:
                        todo.append((key, ts[i], ts[j]))
        if not todo:
            break
        used = set()
        for key, a, c in todo:            # one fix per track per pass (the tracks are replaced)
            if id(a) in used or id(c) in used or a.m_Uuid.AsString() in used or c.m_Uuid.AsString() in used:
                continue
            used |= {a.m_Uuid.AsString(), c.m_Uuid.AsString()}
            fix_one(b, key, a, c)
            total += 1
    left = sum(1 for key, ts in joints(b).items() for i in range(len(ts)) for j in range(i + 1, len(ts))
               if angle(pcbnew.VECTOR2I(key[2], key[3]), far(ts[i], pcbnew.VECTOR2I(key[2], key[3])),
                        far(ts[j], pcbnew.VECTOR2I(key[2], key[3]))) < LIMIT)
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    pcbnew.SaveBoard(f, b)
    print(f"acute joints fixed: {total}, left: {left}")


if __name__ == "__main__":
    main()
