#!/usr/bin/env python3
"""Silkscreen to JLC DFM rules: lines >= 0.15 mm, and >= 0.15 mm from every solder-mask opening and every hole
(pad drills and via drills; vias are tented but JLC still flags silk over their holes).

* footprint silk lines are widened to 0.15 mm, then clipped back from the obstacles (pieces under 0.25 mm go);
  other footprint silk shapes (arcs, circles, polygons such as pin-1 triangles) that come too close are removed;
* texts (board labels and visible references) that come too close are nudged up to 0.6 mm; a reference that
  fits nowhere is hidden, a board label that fits nowhere is reported and left.
    silk_dfm.py kicad/bath_monitor.kicad_pcb
"""
import math
import os
import sys

import pcbnew
from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import acid_traps  # noqa: E402

MM = 1e6
W = 0.15
CLR = 0.15
EDGE = 0.3


def poly(sps):
    return unary_union(acid_traps.sps_to_shapely(sps))


def bbox(item):
    # (bounding boxes, slightly conservative: this pcbnew build's Python layer won't take ERROR_LOC for exact outlines)
    r = item.GetBoundingBox()
    return box(r.GetLeft() / MM, r.GetTop() / MM, r.GetRight() / MM, r.GetBottom() / MM)


def text_geom(t):
    """The text's real strokes (KiCad's text bounding boxes are far larger than the letters)."""
    parts = []
    cs = t.GetEffectiveTextShape()          # keep the compound alive while its sub-shapes are read
    for sub in cs.GetSubshapes():
        c = pcbnew.Cast_to_SHAPE_SEGMENT(sub)
        sg = c.GetSeg()
        a, z = (sg.A.x / MM, sg.A.y / MM), (sg.B.x / MM, sg.B.y / MM)
        parts.append((LineString([a, z]) if a != z else Point(a)).buffer(c.GetWidth() / MM / 2, 8))
    return unary_union(parts) if parts else bbox(t)


def seg_geom(g):
    if g.GetShape() == pcbnew.SHAPE_T_SEGMENT:
        s, e = g.GetStart(), g.GetEnd()
        return LineString([(s.x / MM, s.y / MM), (e.x / MM, e.y / MM)]).buffer(max(g.GetWidth(), 1) / MM / 2)
    if g.GetShape() == pcbnew.SHAPE_T_RECT:
        r = g.GetBoundingBox()
        return box(r.GetLeft() / MM, r.GetTop() / MM, r.GetRight() / MM, r.GetBottom() / MM).exterior.buffer(g.GetWidth() / MM / 2)
    return bbox(g)


def obstacles(b, mask):
    obs = []
    for fp in b.GetFootprints():
        for p in fp.Pads():
            if p.IsOnLayer(mask):
                s = pcbnew.SHAPE_POLY_SET(); p.TransformShapeToPolygon(s, mask, 0, 2000)
                obs.append(poly(s))
            if p.GetDrillSize().x:
                q = p.GetPosition(); obs.append(Point(q.x / MM, q.y / MM).buffer(p.GetDrillSize().x / MM / 2))
    for v in b.GetTracks():
        if v.GetClass() == "PCB_VIA":
            q = v.GetPosition(); obs.append(Point(q.x / MM, q.y / MM).buffer(v.GetDrill() / MM / 2))
    return unary_union(obs)


SIDES = (("B", "B.Silkscreen", pcbnew.B_Mask), ("F", "F.Silkscreen", pcbnew.F_Mask))


def stage_lines(f):
    """Widen, clip and remove footprint silk shapes. Everything is collected first, then changed: SWIG proxies go
    stale once anything is removed, so nothing is iterated after the first Remove."""
    b = pcbnew.LoadBoard(f)
    adds, removes, rep = [], [], {}
    for side, silk_name, mask in SIDES:
        silk = b.GetLayerID(silk_name)
        O = obstacles(b, mask)
        widened = clipped = removed = 0
        for fp in b.GetFootprints():
            for g in fp.GraphicalItems():
                if g.GetLayer() != silk or g.GetClass() in ("FP_TEXT", "PCB_TEXT"):
                    continue
                if g.GetWidth() and g.GetWidth() < pcbnew.FromMM(W):
                    g.SetWidth(pcbnew.FromMM(W)); widened += 1
                if g.GetShape() == pcbnew.SHAPE_T_SEGMENT:
                    s, e = g.GetStart(), g.GetEnd()
                    line = LineString([(s.x / MM, s.y / MM), (e.x / MM, e.y / MM)])
                    keep = line.difference(O.buffer(CLR + W / 2))
                    if keep.equals(line):
                        continue
                    removes.append((fp, g)); clipped += 1
                    for piece in getattr(keep, "geoms", [keep]):
                        if piece.geom_type == "LineString" and piece.length >= 0.25:
                            adds.append((fp, g, piece.coords[0], piece.coords[-1]))
                else:
                    if bbox(g).distance(O) < CLR:
                        removes.append((fp, g)); removed += 1
        rep[side] = dict(widened=widened, clipped=clipped, removed=removed)
    for fp, like, (x0, y0), (x1, y1) in adds:
        n = like.Duplicate()
        n.SetStart(pcbnew.VECTOR2I(pcbnew.FromMM(x0), pcbnew.FromMM(y0)))
        n.SetEnd(pcbnew.VECTOR2I(pcbnew.FromMM(x1), pcbnew.FromMM(y1)))
        n.SetLocalCoord()
        fp.Add(n)
    for fp, g in removes:
        fp.Remove(g)
    pcbnew.SaveBoard(f, b)
    print("lines", rep)


def stage_texts(f):
    b = pcbnew.LoadBoard(f)
    out = pcbnew.SHAPE_POLY_SET(); b.GetBoardPolygonOutlines(out)
    inside = poly(out).buffer(-EDGE)
    report = {}
    for side, silk_name, mask in (("B", "B.Silkscreen", pcbnew.B_Mask), ("F", "F.Silkscreen", pcbnew.F_Mask)):
        silk = b.GetLayerID(silk_name)
        O = obstacles(b, mask)
        # --- texts
        lines = []
        for fp in b.GetFootprints():
            for g in fp.GraphicalItems():
                if g.GetLayer() == silk and g.GetClass() not in ("FP_TEXT", "PCB_TEXT"):
                    lines.append(seg_geom(g))
        for d in b.GetDrawings():
            if d.GetLayer() == silk and d.GetClass() == "PCB_SHAPE":
                lines.append(seg_geom(d))
        texts = [(d, None) for d in b.GetDrawings() if d.GetLayer() == silk and d.GetClass() == "PCB_TEXT"]
        texts += [(fp.Reference(), fp) for fp in b.GetFootprints()
                  if fp.Reference().IsVisible() and fp.Reference().GetLayer() == silk]
        placed = [text_geom(t) for t, _ in texts]
        moved = hidden = 0
        stuck = []
        for i, (t, fp) in enumerate(texts):
            others = unary_union(lines + placed[:i] + placed[i + 1:])
            def ok():
                g = text_geom(t)
                return g.distance(O) >= CLR and inside.contains(g) and g.distance(others) >= 0.1
            if ok():
                continue
            p0 = t.GetPosition()
            done = False
            for r in (0.1, 0.2, 0.3, 0.4, 0.5, 0.6):
                for k in range(16):
                    a = 2 * math.pi * k / 16
                    t.SetPosition(pcbnew.VECTOR2I(p0.x + pcbnew.FromMM(r * math.cos(a)), p0.y + pcbnew.FromMM(r * math.sin(a))))
                    if ok():
                        done = True; break
                if done:
                    break
            if done:
                moved += 1; placed[i] = text_geom(t)
            else:
                t.SetPosition(p0)
                if fp is not None:
                    t.SetVisible(False); hidden += 1; placed[i] = Point(-1e3, -1e3)
                else:
                    stuck.append(t.GetText())
        report[side] = dict(texts_moved=moved, refs_hidden=hidden, labels_stuck=stuck)
    pcbnew.SaveBoard(f, b)
    print("texts", report)


def main():
    import subprocess
    f = sys.argv[1]
    if len(sys.argv) > 2:
        {"lines": stage_lines, "texts": stage_texts}[sys.argv[2]](f)
        return
    for st in ("lines", "texts"):
        r = subprocess.run([sys.executable, os.path.abspath(__file__), f, st], capture_output=True, text=True, check=True)
        print("\n".join(l for l in r.stdout.splitlines() if not l.startswith("swig")))
    # clipping deletes small parts' pin-1 triangles: put a dot back on each (the assembler checks rotation by them)
    r = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "pin1_marks.py"), f],
                       capture_output=True, text=True, check=True)
    print("\n".join(l for l in r.stdout.splitlines() if not l.startswith("swig")))


if __name__ == "__main__":
    main()
