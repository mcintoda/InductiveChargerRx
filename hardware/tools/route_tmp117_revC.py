#!/usr/bin/env python3
"""Hand routes for the TMP117 (U3) and C20 behind PAD1 (100 mm board, 2026-11-29). Run after shorten_revC.py.

U3 turns 180 deg so the bus lanes (x 117.6 SDA, 118.4 SCL, 119.2 SENSE_3V3, 120.6 GND, ending at y 142.5) reach
their pins without crossing; SENSE_3V3 hops over GND on In2 in the gap between PAD2 and PAD1 (no vias behind a pad).
    route_tmp117_revC.py kicad/bath_monitor.kicad_pcb
"""
import sys
import pcbnew

MM = pcbnew.FromMM
W = 0.2


def main():
    f = sys.argv[1]
    b = pcbnew.LoadBoard(f)
    nets = b.GetNetsByName()
    u3 = [g for g in b.GetFootprints() if g.GetReference() == "U3"][0]
    u3.SetOrientationDegrees(270.0)
    pads = {p.GetNumber(): (p.GetPosition().x / 1e6, p.GetPosition().y / 1e6) for p in u3.Pads() if p.GetNumber()}
    c20 = {p.GetNumber(): (p.GetPosition().x / 1e6, p.GetPosition().y / 1e6)
           for p in [g for g in b.GetFootprints() if g.GetReference() == "C20"][0].Pads()}
    print("U3 pads:", {k: (round(x, 2), round(y, 2)) for k, (x, y) in pads.items()}, "C20:", c20)

    def track(net, pts, layer=pcbnew.B_Cu):
        for a, c in zip(pts, pts[1:]):
            t = pcbnew.PCB_TRACK(b)
            t.SetStart(pcbnew.VECTOR2I(MM(a[0]), MM(a[1]))); t.SetEnd(pcbnew.VECTOR2I(MM(c[0]), MM(c[1])))
            t.SetWidth(MM(W)); t.SetLayer(layer); t.SetNet(nets[net]); b.Add(t)

    def via(net, p):
        v = pcbnew.PCB_VIA(b)
        v.SetPosition(pcbnew.VECTOR2I(MM(p[0]), MM(p[1]))); v.SetWidth(MM(0.6)); v.SetDrill(MM(0.3))
        v.SetNet(nets[net]); b.Add(v)

    p1, p2, p4, p5, p6, ep = pads["1"], pads["2"], pads["4"], pads["5"], pads["6"], pads["7"]
    # No via may sit behind PAD1 (it would touch the pad on F.Cu). SENSE_3V3 hops over the GND lane on In2 in the
    # 1 mm gap between PAD2 and PAD1 (y 141.5: 0.2 mm each side), so on B.Cu the order becomes SDA, SCL, GND, SENSE
    # and every pin is reached without a crossing. C20 sits between the GND lane and the moved SENSE lane.
    gap_y, sx = 141.5, 124.0
    lane = [t for t in b.GetTracks() if t.GetClass() == "PCB_TRACK" and t.GetNetname() == "SENSE_3V3"
            and t.GetStart().x == MM(119.2) and t.GetEnd().x == MM(119.2) and max(t.GetStart().y, t.GetEnd().y) == MM(142.5)][0]
    if lane.GetStart().y > lane.GetEnd().y:
        lane.SetStart(pcbnew.VECTOR2I(MM(119.2), MM(gap_y)))
    else:
        lane.SetEnd(pcbnew.VECTOR2I(MM(119.2), MM(gap_y)))
    via("SENSE_3V3", (119.2, gap_y))
    track("SENSE_3V3", [(119.2, gap_y), (sx, gap_y)], pcbnew.In2_Cu)
    via("SENSE_3V3", (sx, gap_y))
    c = [g for g in b.GetFootprints() if g.GetReference() == "C20"][0]
    c.SetPosition(pcbnew.VECTOR2I(MM(122.1), MM(144.3)))
    c20 = {p.GetNumber(): (p.GetPosition().x / 1e6, p.GetPosition().y / 1e6) for p in c.Pads()}
    # SCL / SDA straight down
    track("SCL", [(118.4, 142.5), (118.4, p1[1] - 0.6), (p1[0], p1[1])])
    track("SDA", [(117.6, 142.5), (117.6, p6[1]), (p6[0], p6[1])])
    # GND: to C20 pad 2, to pin 2; pins 2 and 4 into the exposed pad
    track("GND", [(120.6, 142.5), (120.6, c20["2"][1]), (c20["2"][0], c20["2"][1])])
    track("GND", [(120.6, c20["2"][1]), (120.6, p2[1] - 0.9), (p2[0], p2[1] - 0.9), (p2[0], p2[1])])
    track("GND", [(p2[0], p2[1]), (ep[0], ep[1])])
    track("GND", [(p4[0], p4[1]), (ep[0], ep[1])])
    # SENSE_3V3: down the right side, to C20 pad 1, round under U3 to pin 5
    by = p5[1] + 1.0
    track("SENSE_3V3", [(sx, gap_y), (sx, by), (p5[0], by), (p5[0], p5[1])])
    track("SENSE_3V3", [(sx, c20["1"][1]), (c20["1"][0], c20["1"][1])])
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    pcbnew.SaveBoard(f, b)


if __name__ == "__main__":
    main()
