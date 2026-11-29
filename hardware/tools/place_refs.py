#!/usr/bin/env python3
"""Place bottom-side reference designators so none overlap silkscreen, pads or the board edge.

For each part (ICs, connectors and test points first, then the bench-tuning parts C4, C23, R2, then the rest):
keep its current spot if it is already clear; otherwise try beside the part on each side, upright and turned
90 deg, at 0.8 mm. A reference that fits nowhere is hidden from the silkscreen (it stays in the BOM / placement
files and the assembly drawing). A label that isn't clearly next to its own part (within 0.5 mm of it, and its own
part's centre at least 1.4x nearer than any other part's) is removed too. Board texts are moved off the edge the same way.

    place_refs.py kicad/bath_monitor.kicad_pcb
"""
import os
import re
import sys

import pcbnew
from shapely.geometry import LineString, Point, box
from shapely.ops import unary_union

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import acid_traps  # noqa: E402  (KiCad polygon -> shapely)

MM = 1e6
H = 0.8                     # text height (mm), JLC's practical minimum for legible silkscreen
TH = 0.15                   # stroke
GAP = 0.15                  # text to part / pad / other silk
EDGE = 0.3                  # text to board edge
FIRST = ("U", "J", "D", "Q", "L", "BZ", "TH", "TP")
TUNING = ("C4", "C23", "R2")


def bb(item):
    r = item.GetBoundingBox()
    return box(r.GetLeft() / MM, r.GetTop() / MM, r.GetRight() / MM, r.GetBottom() / MM)


def order(fp):
    ref = fp.GetReference()
    pre = re.match(r"[A-Z]+", ref).group(0)
    if ref in TUNING:
        return (1, ref)
    return (0 if pre in FIRST else 2, pre, int(re.sub(r"\D", "", ref) or 0))


def main():
    f = sys.argv[1]
    b = pcbnew.LoadBoard(f)
    silk = b.GetLayerID("B.Silkscreen")
    sps = pcbnew.SHAPE_POLY_SET()
    b.GetBoardPolygonOutlines(sps)
    inside = unary_union(acid_traps.sps_to_shapely(sps)).buffer(-EDGE)

    fps = [fp for fp in b.GetFootprints() if fp.IsFlipped() and not fp.GetReference().startswith("#")]
    # fixed obstacles: every pad on the bottom (mask openings) and every silk line / shape
    pads, lines = [], []
    for fp in b.GetFootprints():
        for p in fp.Pads():
            if p.IsOnLayer(pcbnew.B_Mask) or p.IsOnLayer(pcbnew.B_Cu):
                s = pcbnew.SHAPE_POLY_SET()
                p.TransformShapeToPolygon(s, pcbnew.B_Cu, 0, 2000)
                pads += acid_traps.sps_to_shapely(s)
            if p.GetDrillSize().x > 0:
                pads.append(Point(p.GetPosition().x / MM, p.GetPosition().y / MM).buffer(p.GetDrillSize().x / MM / 2 + 0.05))
        for g in fp.GraphicalItems():
            if g.GetLayer() == silk and g.GetClass() in ("FP_SHAPE", "PCB_SHAPE"):
                lines.append(bb(g) if g.GetShape() != pcbnew.SHAPE_T_SEGMENT else
                             LineString([(g.GetStart().x / MM, g.GetStart().y / MM), (g.GetEnd().x / MM, g.GetEnd().y / MM)])
                             .buffer(g.GetWidth() / MM / 2))
    board_texts = [d for d in b.GetDrawings() if d.GetLayer() == silk and d.GetClass() == "PCB_TEXT"]
    for d in b.GetDrawings():
        if d.GetLayer() == silk and d.GetClass() == "PCB_SHAPE":
            lines.append(bb(d))
    fixed = unary_union(pads + lines).buffer(GAP)

    placed = []                                        # text boxes already on the board
    for t in board_texts:                              # board texts first: keep, or slide inward off the edge
        r = bb(t)
        if not inside.contains(r):
            for dy in (-0.3, -0.6, 0.3, 0.6, -0.9):
                t.SetPosition(pcbnew.VECTOR2I(t.GetPosition().x, int(t.GetPosition().y + dy * MM)))
                if inside.contains(bb(t)) and not bb(t).intersects(unary_union(pads).buffer(GAP)):
                    break
                t.SetPosition(pcbnew.VECTOR2I(t.GetPosition().x, int(t.GetPosition().y - dy * MM)))
        placed.append(bb(t))

    kept = moved = hidden = 0
    for fp in sorted(fps, key=order):
        t = fp.Reference()
        if not t.IsVisible():
            continue
        t.SetTextSize(pcbnew.VECTOR2I(int(H * MM), int(H * MM)))
        t.SetTextThickness(int(TH * MM))

        def ok():
            r = bb(t)
            return inside.contains(r) and not r.intersects(fixed) and not any(r.intersects(o) for o in placed)

        if ok():
            placed.append(bb(t).buffer(GAP)); kept += 1
            continue
        c = fp.GetCourtyard(pcbnew.B_CrtYd).BBox()
        if c.GetWidth() == 0:
            c = fp.GetBoundingBox(False, False)
        L, R_, T, B = c.GetLeft() / MM, c.GetRight() / MM, c.GetTop() / MM, c.GetBottom() / MM
        cx, cy = (L + R_) / 2, (T + B) / 2
        done = False
        for ang in (0, 90):
            t.SetTextAngle(pcbnew.EDA_ANGLE(ang, pcbnew.DEGREES_T))
            t.SetPosition(pcbnew.VECTOR2I(int(cx * MM), int(cy * MM)))
            w, h = bb(t).bounds[2] - bb(t).bounds[0], bb(t).bounds[3] - bb(t).bounds[1]
            for x, y in ((cx, T - GAP - h / 2), (cx, B + GAP + h / 2), (L - GAP - w / 2, cy), (R_ + GAP + w / 2, cy),
                         (L - GAP - w / 2, T - GAP - h / 2), (R_ + GAP + w / 2, T - GAP - h / 2),
                         (L - GAP - w / 2, B + GAP + h / 2), (R_ + GAP + w / 2, B + GAP + h / 2)):
                t.SetPosition(pcbnew.VECTOR2I(int(x * MM), int(y * MM)))
                if ok():
                    done = True
                    break
            if done:
                break
        if done:
            placed.append(bb(t).buffer(GAP)); moved += 1
        else:
            t.SetVisible(False); hidden += 1
    # A label must say which part it belongs to: right against its own part, and clearly nearer to it than to any
    # other part. Anything ambiguous comes off the silkscreen (it stays in the BOM / placement files)
    def crt(fp):
        c = fp.GetCourtyard(pcbnew.B_CrtYd).BBox()
        if c.GetWidth() == 0:
            c = fp.GetBoundingBox(False, False)
        return box(c.GetLeft() / MM, c.GetTop() / MM, c.GetRight() / MM, c.GetBottom() / MM)
    parts = {fp.GetReference(): crt(fp) for fp in fps}
    ambiguous = 0
    for fp in fps:
        t = fp.Reference()
        if not t.IsVisible():
            continue
        r = bb(t)
        own = r.distance(parts[fp.GetReference()])
        c = r.centroid
        d_own = c.distance(parts[fp.GetReference()].centroid)
        d_other = min((c.distance(g.centroid) for k, g in parts.items() if k != fp.GetReference()), default=99)
        if own > 0.5 or d_other < 1.4 * d_own:
            t.SetVisible(False); ambiguous += 1
    pcbnew.SaveBoard(f, b)
    print(f"references: {kept} kept, {moved} moved, {hidden} hidden (no clear spot at {H} mm), "
          f"{ambiguous} removed as ambiguous")
    print("hidden:", " ".join(sorted(fp.GetReference() for fp in fps if not fp.Reference().IsVisible()
                                     and fp.GetReference()[0] != "#")))


if __name__ == "__main__":
    main()
