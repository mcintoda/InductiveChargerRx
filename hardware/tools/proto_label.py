"""Mark the board 'PROTOTYPE / NOT FOR SALE' in silkscreen, front and back. Idempotent.

Front: two large lines on the bare GND area behind the module (the front has no other silkscreen).
Back: two lines inside the battery outline (no parts there). Each line takes the largest height that fits, at the spot
nearest its preferred position where its strokes stay CLR clear of mask openings, drills, the board edge and other silk.
"""
import os
import sys

import pcbnew
from shapely.affinity import translate
from shapely.geometry import box
from shapely.ops import unary_union

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import silk_dfm as S  # noqa: E402

MM = 1e6
TAG = ("PROTOTYPE", "NOT FOR SALE", "PROTOTYPE - NOT FOR SALE")
# (text, layer, preferred (x, y), search box (x0, y0, x1, y1), heights to try, largest first)
LINES = [
    ("PROTOTYPE", pcbnew.F_SilkS, (119.0, 64.0), (101.0, 56.0, 137.0, 79.5), (2.5, 2.0, 1.6, 1.3, 1.0)),
    ("NOT FOR SALE", pcbnew.F_SilkS, (119.0, 68.0), (101.0, 56.0, 137.0, 79.5), (2.5, 2.0, 1.6, 1.3, 1.0)),
    ("PROTOTYPE", pcbnew.B_SilkS, (119.0, 114.0), (106.0, 106.0, 132.0, 128.0), (2.5, 2.0, 1.6, 1.3, 1.0)),
    ("NOT FOR SALE", pcbnew.B_SilkS, (119.0, 118.0), (106.0, 106.0, 132.0, 128.0), (2.5, 2.0, 1.6, 1.3, 1.0)),
]
STEP = 0.25


def main(path):
    b = pcbnew.LoadBoard(path)
    old = [d for d in b.GetDrawings() if d.GetClass() == "PCB_TEXT" and d.GetText() in TAG]
    for d in old:
        b.Remove(d)
    e = b.GetBoardEdgesBoundingBox()
    inside = box(e.GetLeft() / MM, e.GetTop() / MM, e.GetRight() / MM, e.GetBottom() / MM).buffer(-S.EDGE)
    obs = {pcbnew.F_SilkS: S.obstacles(b, pcbnew.F_Mask), pcbnew.B_SilkS: S.obstacles(b, pcbnew.B_Mask)}
    silk = {}
    for layer in obs:
        g = [S.seg_geom(d) for d in b.GetDrawings() if d.GetLayer() == layer and d.GetClass() == "PCB_SHAPE"]
        g += [S.text_geom(d) for d in b.GetDrawings() if d.GetLayer() == layer and d.GetClass() == "PCB_TEXT"]
        for fp in b.GetFootprints():
            for it in list(fp.GraphicalItems()) + [fp.Reference(), fp.Value()]:
                if it.GetLayer() != layer or (hasattr(it, "IsVisible") and not it.IsVisible()):
                    continue
                g.append(S.text_geom(it) if "TEXT" in it.GetClass() else S.seg_geom(it))
        silk[layer] = unary_union(g)
    for text, layer, (x0, y0), (bx0, by0, bx1, by1), heights in LINES:
        t = pcbnew.PCB_TEXT(b)
        t.SetText(text); t.SetLayer(layer)
        t.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_CENTER)
        if layer == pcbnew.B_SilkS:
            t.SetMirrored(True)
        nx, ny = int((bx1 - bx0) / STEP) + 1, int((by1 - by0) / STEP) + 1
        spots = sorted(((bx0 + i * STEP, by0 + j * STEP) for i in range(nx) for j in range(ny)),
                       key=lambda p: (p[0] - x0) ** 2 + (p[1] - y0) ** 2)
        found = None
        for h in heights:
            t.SetTextSize(pcbnew.VECTOR2I(int(h * MM), int(h * MM))); t.SetTextThickness(int(max(0.15, h * 0.12) * MM))
            t.SetPosition(pcbnew.VECTOR2I(int(x0 * MM), int(y0 * MM)))
            g0 = S.text_geom(t)
            near = obs[layer].union(silk[layer]).buffer(S.CLR)
            for x, y in spots:
                gg = translate(g0, x - x0, y - y0)
                if inside.contains(gg) and not gg.intersects(near):
                    found = (x, y, h, gg); break
            if found:
                break
        if not found:
            sys.exit(f"no room for {text!r}")
        x, y, h, g = found
        t.SetTextSize(pcbnew.VECTOR2I(int(h * MM), int(h * MM))); t.SetTextThickness(int(max(0.15, h * 0.12) * MM))
        t.SetPosition(pcbnew.VECTOR2I(int(x * MM), int(y * MM)))
        b.Add(t)
        silk[layer] = unary_union([silk[layer], g])
        print(f"{text!r} on {b.GetLayerName(layer)} at ({x}, {y}), {h} mm")
    b.Save(path)


if __name__ == "__main__":
    main(sys.argv[1])
