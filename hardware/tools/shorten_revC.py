#!/usr/bin/env python3
"""Rev C to 38 x 100 mm (2026-11-29: JLC's lower price tier stops at 100 mm).

- The TMP117 tab goes: U3 (TMP117) and C20 move onto the main board, on the back behind PAD1 (no thermal
  isolation: slower, slightly low water readings; fine for the first prototypes, checked on the bench).
- PAD1 (E1) loses 2 mm at its bottom (9.56 -> 7.56 mm; its top, and every pad top / alarm line, stays put), so the
  board ends at y = 150 with 0.7 mm copper-to-edge.
- Shield zones end at 149.5; the tab's GND zones, the copper below y 142.5 on the TMP117 bus lanes and everything
  below the new edge are removed. tools/fixroute.py then connects U3 / C20 to the lanes.
    shorten_revC.py kicad/bath_monitor.kicad_pcb
"""
import sys
import pcbnew

MM = pcbnew.FromMM
BOTTOM = 149.8                     # 99.8 mm center-line: stays under 100 mm with the 0.05 mm outline width
CUT_Y = 142.5
BUS = {"SDA", "SCL", "SENSE_3V3", "GND"}


def main():
    f = sys.argv[1]
    b = pcbnew.LoadBoard(f)
    # --- PAD1 shorter at the bottom
    e1 = [fp for fp in b.GetFootprints() if fp.GetReference() == "E1"][0]
    pad = e1.Pads()[0]
    sz = pad.GetSize()
    if round(sz.y / 1e6, 2) > 8.0:
        pad.SetSize(pcbnew.VECTOR2I(sz.x, sz.y - MM(2.0)))     # centered on the footprint: move it up 1 mm
        p = e1.GetPosition()
        e1.SetPosition(pcbnew.VECTOR2I(p.x, p.y - MM(1.0)))
    # --- TMP117 and its capacitor behind PAD1, between the bus lanes and the PAD1 lane (x 116)
    for ref, x, y in (("U3", 119.1, 147.0), ("C20", 122.9, 147.0)):
        fp = [g for g in b.GetFootprints() if g.GetReference() == ref][0]
        fp.SetPosition(pcbnew.VECTOR2I(MM(x), MM(y)))
    # --- copper: bus lanes below CUT_Y, anything below the new edge
    tracks = list(b.GetTracks())
    gone, cut = [], 0
    for t in tracks:
        pts = [t.GetPosition()] if t.GetClass() == "PCB_VIA" else [t.GetStart(), t.GetEnd()]
        hi, low = min(p.y for p in pts) / 1e6, max(p.y for p in pts) / 1e6
        if t.GetNetname() in BUS and low > CUT_Y:
            if t.GetClass() == "PCB_TRACK" and hi < CUT_Y and t.GetStart().x == t.GetEnd().x:
                # a long vertical lane from the electronics band: end it at CUT_Y
                if t.GetStart().y > t.GetEnd().y:
                    t.SetStart(pcbnew.VECTOR2I(t.GetStart().x, MM(CUT_Y)))
                else:
                    t.SetEnd(pcbnew.VECTOR2I(t.GetEnd().x, MM(CUT_Y)))
                cut += 1
            else:
                gone.append(t)
        elif low > BOTTOM - 0.5:
            gone.append(t)
    for t in gone:
        b.Remove(t)
    # --- zones
    for z in list(b.Zones()):
        bb = z.GetBoundingBox()
        if bb.GetTop() / 1e6 > BOTTOM - 1:
            b.Remove(z)                                  # the tab's GND pours
            continue
        o = z.Outline()
        for i in range(o.TotalVertices()):
            v = o.CVertex(i)
            if abs(v.y / 1e6 - 151.5) < 0.01:
                o.SetVertex(i, pcbnew.VECTOR2I(v.x, MM(BOTTOM - 0.5)))
    # --- outline: drop the tab, end the sides at y = 150, one bottom edge
    edge = b.GetLayerID("Edge.Cuts")
    for d in list(b.GetDrawings()):
        if d.GetLayer() != edge:
            continue
        s, e = d.GetStart(), d.GetEnd()
        ys = (s.y / 1e6, e.y / 1e6)
        if min(ys) >= 151.9:
            b.Remove(d)                                  # bottom edge pieces, neck and tab
        elif max(ys) > 151.9:
            if s.y > e.y:
                d.SetStart(pcbnew.VECTOR2I(s.x, MM(BOTTOM)))
            else:
                d.SetEnd(pcbnew.VECTOR2I(e.x, MM(BOTTOM)))
    # bottom edge with R5.5 corners like the top: square corners would hit the enclosure cavity's 6 mm corner radii
    R = 5.5
    for d in b.GetDrawings():                            # the two side lines now end R above the bottom
        if d.GetLayer() == edge and d.GetShape() == pcbnew.SHAPE_T_SEGMENT and d.GetStart().x == d.GetEnd().x \
                and d.GetStart().x in (MM(100.0), MM(138.0)):
            if d.GetStart().y == MM(BOTTOM):
                d.SetStart(pcbnew.VECTOR2I(d.GetStart().x, MM(BOTTOM - R)))
            if d.GetEnd().y == MM(BOTTOM):
                d.SetEnd(pcbnew.VECTOR2I(d.GetEnd().x, MM(BOTTOM - R)))
    k = R * (1 - 0.70710678)
    seg = pcbnew.PCB_SHAPE(b, pcbnew.SHAPE_T_SEGMENT)
    seg.SetStart(pcbnew.VECTOR2I(MM(100.0 + R), MM(BOTTOM))); seg.SetEnd(pcbnew.VECTOR2I(MM(138.0 - R), MM(BOTTOM)))
    seg.SetLayer(edge); seg.SetWidth(MM(0.05)); b.Add(seg)
    for a_, m_, c_ in (((100.0, BOTTOM - R), (100.0 + k, BOTTOM - k), (100.0 + R, BOTTOM)),
                       ((138.0 - R, BOTTOM), (138.0 - k, BOTTOM - k), (138.0, BOTTOM - R))):
        arc = pcbnew.PCB_SHAPE(b, pcbnew.SHAPE_T_ARC)
        arc.SetArcGeometry(pcbnew.VECTOR2I(MM(a_[0]), MM(a_[1])), pcbnew.VECTOR2I(MM(m_[0]), MM(m_[1])),
                           pcbnew.VECTOR2I(MM(c_[0]), MM(c_[1])))
        arc.SetLayer(edge); arc.SetWidth(MM(0.05)); b.Add(arc)
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    pcbnew.SaveBoard(f, b)
    print(f"PAD1 7.56 mm, U3/C20 moved, {cut} lanes shortened, {len(gone)} tracks/vias removed, outline ends at y {BOTTOM}")


if __name__ == "__main__":
    main()
