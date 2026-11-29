#!/usr/bin/env python3
"""Rev C flash tab: routable slot corners, mouse bites that perforate each bridge cleanly (2026-11-29).

- Slots between board and tab (x 138..139.5) and the two inside corners where the tab meets the board edge get
  0.5 mm radii: what JLC's 1 mm router cuts anyway, so the outline is exactly what gets made.
- Mouse bites (0.5 mm NPTH on the board edge x = 138): 3 per side bridge, 2 on the middle bridge. Each leaves
  >= 0.35 mm of board to the next hole or slot. The middle bridge carries USB D+/D-, +3V3 (In2) and GND (In1):
  +3V3 moves 0.38 mm up next to USB D- so a hole fits on each side with >= 0.4 mm to copper.
    tab_fix_revC.py kicad/bath_monitor.kicad_pcb
"""
import sys
import pcbnew

MM = pcbnew.FromMM
R = 0.5
HOLES = [59.65, 60.5, 61.35, 64.15, 66.75, 69.65, 70.5, 71.35]


def P(x, y):
    return pcbnew.VECTOR2I(MM(x), MM(y))


def main():
    f = sys.argv[1]
    b = pcbnew.LoadBoard(f)
    edge = b.GetLayerID("Edge.Cuts")
    near = lambda v: abs(v) < 1e-3
    # --- outline: drop the slot rectangles and the two tab corners, redraw with fillets
    drop = []
    for d in b.GetDrawings():
        if d.GetLayer() != edge or d.GetShape() != pcbnew.SHAPE_T_SEGMENT:
            continue
        s, e = d.GetStart(), d.GetEnd()
        pts = {(round(s.x / 1e6, 3), round(s.y / 1e6, 3)), (round(e.x / 1e6, 3), round(e.y / 1e6, 3))}
        xs = {p[0] for p in pts}
        ys = {p[1] for p in pts}
        if xs <= {138.0, 139.5} and ys <= {61.5, 64.0, 67.0, 69.5}:
            drop.append(d)                                   # slot sides and ends
        elif pts in ({(138.0, 55.5), (138.0, 59.5)}, {(138.0, 59.5), (153.5, 59.5)},
                     {(153.5, 71.5), (138.0, 71.5)}, {(138.0, 71.5), (138.0, 152.0)}):
            drop.append(d)                                   # edges meeting at the tab's inside corners
    if len(drop) != 12:
        sys.exit(f"expected 12 outline segments at the tab, found {len(drop)}: board changed, review")
    for d in drop:
        b.Remove(d)

    def seg(a, c):
        s = pcbnew.PCB_SHAPE(b, pcbnew.SHAPE_T_SEGMENT)
        s.SetStart(P(*a)); s.SetEnd(P(*c)); s.SetLayer(edge); s.SetWidth(MM(0.05)); b.Add(s)

    def arc(a, mid, c):
        s = pcbnew.PCB_SHAPE(b, pcbnew.SHAPE_T_ARC)
        s.SetArcGeometry(P(*a), P(*mid), P(*c)); s.SetLayer(edge); s.SetWidth(MM(0.05)); b.Add(s)

    k = 0.29289 * R                                          # (1 - cos 45) * R: an arc's midpoint offset
    # inside corners where the tab meets the board edge
    seg((138.0, 55.5), (138.0, 59.5 - R)); arc((138.0, 59.5 - R), (138.0 + k, 59.5 - k), (138.0 + R, 59.5))
    seg((138.0 + R, 59.5), (153.5, 59.5))
    seg((153.5, 71.5), (138.0 + R, 71.5)); arc((138.0 + R, 71.5), (138.0 + k, 71.5 + k), (138.0, 71.5 + R))
    seg((138.0, 71.5 + R), (138.0, 152.0))
    # the two slots, x 138..139.5, rounded inside corners
    for y0, y1 in ((61.5, 64.0), (67.0, 69.5)):
        seg((138.0, y0 + R), (138.0, y1 - R)); seg((139.5, y0 + R), (139.5, y1 - R))
        seg((138.0 + R, y0), (139.5 - R, y0)); seg((138.0 + R, y1), (139.5 - R, y1))
        arc((138.0, y0 + R), (138.0 + k, y0 + k), (138.0 + R, y0))
        arc((139.5 - R, y0), (139.5 - k, y0 + k), (139.5, y0 + R))
        arc((139.5, y1 - R), (139.5 - k, y1 - k), (139.5 - R, y1))
        arc((138.0 + R, y1), (138.0 + k, y1 - k), (138.0, y1 - R))

    # --- mouse bites
    mbs = sorted([fp for fp in b.GetFootprints() if fp.GetReference().startswith("#MB")], key=lambda f: f.GetReference())
    if len(mbs) != 6 and len(mbs) != len(HOLES):
        sys.exit(f"expected 6 mouse-bite footprints, found {len(mbs)}")
    while len(mbs) < len(HOLES):
        n = pcbnew.FOOTPRINT(mbs[0])
        n.SetReference(f"#MB{len(mbs) + 1}")
        b.Add(n)
        mbs.append(n)
    for fp, y in zip(mbs, HOLES):
        fp.SetPosition(P(138.0, y))

    # --- +3V3 across the middle bridge: In2 y 66.25 -> 65.87 between x 136.58 and 139.42
    in2 = b.GetLayerID("In2.Cu")
    tr = [t for t in b.GetTracks() if t.GetClass() == "PCB_TRACK" and t.GetNetname() == "+3V3" and t.GetLayer() == in2
          and round(t.GetStart().y / 1e6, 3) == 66.25 and round(t.GetEnd().y / 1e6, 3) == 66.25
          and {round(t.GetStart().x / 1e6, 3), round(t.GetEnd().x / 1e6, 3)} == {136.2, 139.8}]
    if len(tr) == 1:
        t = tr[0]; w = t.GetWidth(); net = t.GetNet()
        b.Remove(t)
        for a, c in (((136.2, 66.25), (136.58, 65.87)), ((136.58, 65.87), (139.42, 65.87)), ((139.42, 65.87), (139.8, 66.25))):
            n = pcbnew.PCB_TRACK(b); n.SetStart(P(*a)); n.SetEnd(P(*c)); n.SetWidth(w); n.SetLayer(in2); n.SetNet(net); b.Add(n)
    elif not any(t.GetClass() == "PCB_TRACK" and t.GetNetname() == "+3V3" and round(t.GetStart().y / 1e6, 3) == 65.87
                 for t in b.GetTracks()):
        sys.exit("+3V3 bridge segment not found")
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    pcbnew.SaveBoard(f, b)
    print("tab: slots and corners filleted, %d mouse bites, +3V3 moved" % len(mbs))


if __name__ == "__main__":
    main()
