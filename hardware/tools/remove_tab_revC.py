#!/usr/bin/env python3
"""Remove the rev C break-off USB-C flash tab (2026-11-29: it made the board dearer and needed mouse bites).

Deletes the tab's parts (J2 USB-C, U6 LDO, C26, C27, R27-R30), its mouse bites and label, closes the board edge with
one straight line at x = 138 mm, removes every track and via on or across the old tab, then prunes the stubs that
leaves (USB D+/D- now end at TP5/TP6; bring-up connects there). Refills the zones.
    remove_tab_revC.py kicad/bath_monitor.kicad_pcb
"""
import subprocess
import sys

import pcbnew

PRUNE = '''
import sys, pcbnew
f = sys.argv[1]
b = pcbnew.LoadBoard(f)
b.BuildConnectivity()
c = b.GetConnectivity()
dead = [t for t in b.GetTracks() if t.GetClass() == "PCB_TRACK" and c.TestTrackEndpointDangling(t, False)]
for t in dead:
    b.Remove(t)
if dead:
    pcbnew.ZONE_FILLER(b).Fill(b.Zones())
    pcbnew.SaveBoard(f, b)
print("pruned", len(dead))
'''
DEAD_VIAS = '''
import os, re, sys, tempfile, pcbnew
f = sys.argv[1]
b = pcbnew.LoadBoard(f)
rpt = tempfile.mktemp(suffix=".rpt")
pcbnew.WriteDRCReport(b, rpt, pcbnew.EDA_UNITS_MILLIMETRES, True)
t = open(rpt).read(); os.remove(rpt)
at = re.findall(r"\\[via_dangling\\].*\\n.*\\n\\s+@\\(([\\d.]+) mm, ([\\d.]+) mm\\)", t)
b = pcbnew.LoadBoard(f)
gone = [v for v in b.GetTracks() if v.GetClass() == "PCB_VIA" and
        any(abs(v.GetPosition().x / 1e6 - float(x)) < 0.002 and abs(v.GetPosition().y / 1e6 - float(y)) < 0.002 for x, y in at)]
for v in gone:
    b.Remove(v)
if gone:
    pcbnew.SaveBoard(f, b)
print("vias", len(gone))
'''

TAB_PARTS = {"J2", "U6", "C26", "C27", "R27", "R28", "R29", "R30"}
EDGE_X = 138.0


def main():
    f = sys.argv[1]
    b = pcbnew.LoadBoard(f)
    edge = b.GetLayerID("Edge.Cuts")
    fps = [fp for fp in b.GetFootprints() if fp.GetReference() in TAB_PARTS or fp.GetReference().startswith("#MB")]
    n_fp = len(fps)
    for fp in fps:
        b.Remove(fp)
    texts = [d for d in b.GetDrawings() if d.GetClass() == "PCB_TEXT" and d.GetText() in ("SNAP OFF", "USB FLASH TAB - SNAP OFF")]
    for d in texts:
        b.Remove(d)
    # outline: everything at or right of x = 138 between the board's top-right corner (y 55.5) and bottom (y 152)
    shapes = []
    for d in b.GetDrawings():
        if d.GetLayer() != edge:
            continue
        r = d.GetBoundingBox()
        # (bounding boxes include half the line width)
        if r.GetLeft() / 1e6 >= EDGE_X - 0.1 and r.GetTop() / 1e6 >= 55.4 and r.GetBottom() / 1e6 <= 152.1:
            shapes.append(d)
    for d in shapes:
        b.Remove(d)
    s = pcbnew.PCB_SHAPE(b, pcbnew.SHAPE_T_SEGMENT)
    s.SetStart(pcbnew.VECTOR2I(pcbnew.FromMM(EDGE_X), pcbnew.FromMM(55.5)))
    s.SetEnd(pcbnew.VECTOR2I(pcbnew.FromMM(EDGE_X), pcbnew.FromMM(152.0)))
    s.SetLayer(edge); s.SetWidth(pcbnew.FromMM(0.05)); b.Add(s)
    # copper on / across the old tab
    cut = []
    for t in b.GetTracks():
        pts = [t.GetPosition()] if t.GetClass() == "PCB_VIA" else [t.GetStart(), t.GetEnd()]
        if any(p.x / 1e6 > EDGE_X - 0.3 for p in pts):
            cut.append(t)
    for t in cut:
        b.Remove(t)
    pcbnew.SaveBoard(f, b)
    # prune what now dangles, and vias left on one layer; one pass per process (SWIG proxies go stale after a
    # second LoadBoard)
    pruned = vias = 0
    for _ in range(50):
        r = subprocess.run([sys.executable, "-c", PRUNE, f], capture_output=True, text=True, check=True)
        n = int([l for l in r.stdout.splitlines() if l.startswith("pruned")][-1].split()[1])
        pruned += n
        if n:
            continue
        r = subprocess.run([sys.executable, "-c", DEAD_VIAS, f], capture_output=True, text=True, check=True)
        n = int([l for l in r.stdout.splitlines() if l.startswith("vias")][-1].split()[1])
        vias += n
        if n == 0:
            break
    subprocess.run([sys.executable, "-c", "import sys,pcbnew; b=pcbnew.LoadBoard(sys.argv[1]); "
                    "pcbnew.ZONE_FILLER(b).Fill(b.Zones()); pcbnew.SaveBoard(sys.argv[1], b)", f], check=True, capture_output=True)
    print(f"removed {n_fp} footprints, {len(texts)} label(s), {len(shapes)} outline shapes, {len(cut)} tracks/vias "
          f"on the tab, then {pruned} dangling stubs and {vias} one-layer vias")


if __name__ == "__main__":
    main()
