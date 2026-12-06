#!/usr/bin/env python3
"""Close hairline gaps between copper of the SAME net (JLC DFM 'pad spacing' / 'pad to line' dangers).

JLC's DFM works on gerbers, which have no nets: a track or via that comes within 0.15 mm of a pad of its own net
without touching it reads as a spacing violation, and the thin gap can leave a resist sliver. For every pad or via
with same-net copper 0 < d < GAP mm away on a layer, the gap between them (morphological closing of the pair, near
their closest points) is filled with a small solid zone of that net; the zone filler keeps the normal clearance to
other nets. Pads of one footprint are left alone (their spacing is the footprint's). Idempotent: existing gap
zones (name 'gapfill') are removed first.
    close_gaps.py kicad/bath_monitor.kicad_pcb
"""
import subprocess
import sys

import pcbnew
from shapely.geometry import LineString, Point
from shapely.ops import nearest_points, unary_union
from shapely.strtree import STRtree

import acid_traps

MM = 1e6
GAP = 0.15
R = GAP / 2 + 0.01
CU = (pcbnew.F_Cu, pcbnew.In1_Cu, pcbnew.In2_Cu, pcbnew.B_Cu)
NAME = "gapfill"
REMOVE = ("import sys, pcbnew; b = pcbnew.LoadBoard(sys.argv[1]); "
          "[b.Remove(z) for z in [z for z in b.Zones() if z.GetZoneName() == sys.argv[2]]]; pcbnew.SaveBoard(sys.argv[1], b)")


def items(b):
    out = []                                   # (layer, net, kind, owner, geom)
    for t in b.GetTracks():
        if t.GetClass() == "PCB_VIA":
            p = t.GetPosition()
            g = Point(p.x / MM, p.y / MM).buffer(t.GetWidth() / MM / 2, 32)
            out += [(L, t.GetNetname(), "via", None, g) for L in CU]
        else:
            s, e = t.GetStart(), t.GetEnd()
            g = LineString([(s.x / MM, s.y / MM), (e.x / MM, e.y / MM)]).buffer(t.GetWidth() / MM / 2, 32) \
                if s != e else Point(s.x / MM, s.y / MM).buffer(t.GetWidth() / MM / 2, 32)
            out.append((t.GetLayer(), t.GetNetname(), "trk", None, g))
    for fp in b.GetFootprints():
        for p in fp.Pads():
            for L in CU:
                if p.IsOnLayer(L) and (p.GetDrillSize().x or L in (pcbnew.F_Cu, pcbnew.B_Cu)):
                    s = pcbnew.SHAPE_POLY_SET()
                    p.TransformShapeToPolygon(s, L, 0, 2000)
                    out += [(L, p.GetNetname(), "pad", fp.GetReference(), g) for g in acid_traps.sps_to_shapely(s)]
    return out


def main():
    f = sys.argv[1]
    # earlier gap fills go first, in their own process (SWIG proxies go stale after a Remove)
    subprocess.run([sys.executable, "-c", REMOVE, f, NAME], check=True, capture_output=True)
    b = pcbnew.LoadBoard(f)
    its = items(b)
    added = 0
    for L in CU:
        lay = [i for i in its if i[0] == L and i[1]]
        tree = STRtree([i[4] for i in lay])
        fills = {}
        for a, A in enumerate(lay):
            if A[2] not in ("pad", "via"):
                continue
            for k in tree.query(A[4].buffer(GAP)):
                B = lay[k]
                if k == a or B[1] != A[1] or (A[2] == B[2] == "pad" and A[3] == B[3]):
                    continue
                if B[2] in ("pad", "via") and k < a:
                    continue                                   # each pad/via pair once
                d = A[4].distance(B[4])
                if not (0 < d < GAP):
                    continue
                pa, pb = nearest_points(A[4], B[4])
                local = Point((pa.x + pb.x) / 2, (pa.y + pb.y) / 2).buffer(0.35)
                pair = A[4].union(B[4])
                g = pair.buffer(R, 32).buffer(-R, 32).difference(pair).intersection(local)
                for piece in getattr(g, "geoms", [g]):
                    if piece.area > 1e-5 and piece.distance(A[4]) < 1e-3 and piece.distance(B[4]) < 1e-3:
                        fills.setdefault(A[1], []).append(piece.buffer(0.05))    # overlap both sides (fill erodes edges)
        for net, ps in fills.items():
            u = unary_union(ps)
            for poly in getattr(u, "geoms", [u]):
                if poly.geom_type != "Polygon" or poly.area < 1e-5:
                    continue
                z = pcbnew.ZONE(b)
                z.SetLayer(L); z.SetNet(b.FindNet(net)); z.SetZoneName(NAME)
                z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
                z.SetMinThickness(pcbnew.FromMM(0.02)); z.SetAssignedPriority(50)
                z.SetLocalClearance(pcbnew.FromMM(0.15))
                z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_NEVER)
                o = z.Outline(); o.NewOutline()
                for x, y in list(poly.exterior.coords)[:-1]:
                    o.Append(pcbnew.FromMM(x), pcbnew.FromMM(y))
                b.Add(z); added += 1
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    pcbnew.SaveBoard(f, b)
    print(f"gap fills added: {added}")


if __name__ == "__main__":
    main()
