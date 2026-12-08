"""Put a pin-1 dot on the silkscreen of every IC / LED that has no pin-1 marker left. Idempotent.

silk_dfm.py clips footprint silk 0.15 mm clear of pads, which deletes the pin-1 triangles of small parts (U2, U7 and D1
on rev C). The assembler's engineer checks part rotation against those marks, so without one they guess (JLC got U2
and U7 wrong on 2026-12-07). This adds a filled dot just outside the part body, in pin 1's corner, at the spot nearest
pin 1 that keeps CLR from mask openings, drills, the board edge and other silk. silk_dfm.py runs it as its last stage.
"""
import math
import os
import sys

import pcbnew
from shapely.geometry import Point, box
from shapely.ops import unary_union

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import silk_dfm as S  # noqa: E402

MM = 1e6
R_DOT = 0.15          # dot radius to the stroke centre; with the 0.15 mm stroke it is 0.45 mm across
W_DOT = 0.15
PREFIX = ("U", "D", "Q")   # ICs, LEDs, transistors: every part the assembler checks for rotation
STEP = 0.05


def has_marker(fp, layer):
    """A footprint keeps its pin-1 marker as a filled polygon or circle on the silkscreen."""
    return any(g.GetLayer() == layer and g.GetShape() in (pcbnew.SHAPE_T_POLY, pcbnew.SHAPE_T_CIRCLE)
               for g in fp.GraphicalItems() if g.GetClass() not in ("FP_TEXT", "PCB_TEXT"))


def body(fp, fab):
    shapes = [g for g in fp.GraphicalItems() if g.GetLayer() == fab and g.GetClass() not in ("FP_TEXT", "PCB_TEXT")]
    pads = unary_union([S.bbox(p) for p in fp.Pads()])
    if not shapes:
        return pads
    return unary_union([S.bbox(g) for g in shapes] + [pads]).envelope


def main(path):
    b = pcbnew.LoadBoard(path)
    out = pcbnew.SHAPE_POLY_SET(); b.GetBoardPolygonOutlines(out)
    inside = S.poly(out).buffer(-S.EDGE)
    done = []
    for side, silk, fab, mask in (("B", pcbnew.B_SilkS, pcbnew.B_Fab, pcbnew.B_Mask),
                                  ("F", pcbnew.F_SilkS, pcbnew.F_Fab, pcbnew.F_Mask)):
        O = S.obstacles(b, mask)
        others = []
        for fp in b.GetFootprints():
            for g in fp.GraphicalItems():
                if g.GetLayer() == silk:
                    if g.GetClass() in ("FP_TEXT", "PCB_TEXT"):
                        if g.IsVisible():
                            others.append(S.text_geom(g))
                    else:
                        others.append(S.seg_geom(g))
            if fp.Reference().IsVisible() and fp.Reference().GetLayer() == silk:
                others.append(S.text_geom(fp.Reference()))
        for d in b.GetDrawings():
            if d.GetLayer() == silk:
                others.append(S.text_geom(d) if d.GetClass() == "PCB_TEXT" else S.seg_geom(d))
        near = unary_union([O] + others).buffer(S.CLR)
        todo = [fp for fp in b.GetFootprints()
                if fp.GetReference().startswith(PREFIX) and (fp.GetLayer() == (pcbnew.B_Cu if side == "B" else pcbnew.F_Cu))
                and any(p.GetNumber() == "1" for p in fp.Pads()) and not has_marker(fp, silk)]
        for fp in todo:
            c = fp.GetPosition(); cx, cy = c.x / MM, c.y / MM
            p1 = next(p for p in fp.Pads() if p.GetNumber() == "1").GetPosition()
            px, py = p1.x / MM, p1.y / MM
            sx, sy = math.copysign(1, px - cx) if abs(px - cx) > 0.05 else 0, math.copysign(1, py - cy) if abs(py - cy) > 0.05 else 0
            keep_out = body(fp, fab).buffer(0.05)
            rr = R_DOT + W_DOT / 2
            best = None
            n = int(2.5 / STEP)
            for i in range(-n, n + 1):
                for j in range(-n, n + 1):
                    x, y = px + i * STEP, py + j * STEP
                    # stay in pin 1's corner of the part, so the dot can't be read as another corner
                    if (sx and (x - px) * sx < -0.05) or (sy and (y - py) * sy < -0.05):
                        continue      # level with pin 1 or beyond it, on both axes
                    dot = Point(x, y).buffer(rr, 16)
                    if dot.intersects(keep_out) or not inside.contains(dot) or dot.intersects(near):
                        continue
                    d1 = (x - px) ** 2 + (y - py) ** 2
                    if best is None or d1 < best[0]:
                        best = (d1, x, y, dot)
            if best is None:
                sys.exit(f"no room for a pin-1 dot at {fp.GetReference()}")
            _, x, y, dot = best
            s = pcbnew.FP_SHAPE(fp)
            s.SetShape(pcbnew.SHAPE_T_CIRCLE); s.SetLayer(silk); s.SetWidth(int(W_DOT * MM)); s.SetFilled(True)
            s.SetCenter(pcbnew.VECTOR2I(int(x * MM), int(y * MM)))
            s.SetEnd(pcbnew.VECTOR2I(int((x + R_DOT) * MM), int(y * MM)))
            s.SetLocalCoord()
            fp.Add(s)
            near = unary_union([near, dot.buffer(S.CLR)])
            done.append(f"{fp.GetReference()} ({x - px:+.2f}, {y - py:+.2f}) from pin 1")
    b.Save(path)
    print("pin-1 dots:", ", ".join(done) or "none needed")


if __name__ == "__main__":
    main(sys.argv[1])
