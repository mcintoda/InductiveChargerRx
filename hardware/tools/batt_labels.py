#!/usr/bin/env python3
"""Label the battery solder pads (J1) on the back silkscreen: '+' / '-' under the pads, 'BATT' between them,
and point the battery outline note at the '+' pad. Idempotent.
    batt_labels.py kicad/bath_monitor.kicad_pcb
"""
import sys
import pcbnew

MM = pcbnew.FromMM
TAG = {"+", "-", "BATT", "BAT+", "BAT-"}


def main():
    f = sys.argv[1]
    b = pcbnew.LoadBoard(f)
    silk = b.GetLayerID("B.Silkscreen")
    like = next(d for d in b.GetDrawings() if d.GetClass() == "PCB_TEXT" and d.GetText() == "BAT")
    j1 = next(fp for fp in b.GetFootprints() if fp.GetReference() == "J1")   # before any Remove (stale proxies)
    pads = {p.GetNumber(): pcbnew.VECTOR2I(p.GetPosition().x, p.GetPosition().y) for p in j1.Pads()}
    mirrored = like.IsMirrored()
    for d in b.GetDrawings():
        if d.GetClass() == "PCB_TEXT" and d.GetText().startswith("BATTERY 320 mAh"):
            d.SetText("BATTERY 320 mAh (red wire = BATT +)")
    for d in list(b.GetDrawings()):
        if d.GetClass() == "PCB_TEXT" and d.GetLayer() == silk and d.GetText() in TAG:
            b.Remove(d)

    def text(s, x, y, h):
        t = pcbnew.PCB_TEXT(b)
        t.SetText(s); t.SetLayer(silk); t.SetMirrored(mirrored)
        t.SetTextSize(pcbnew.VECTOR2I(MM(h), MM(h))); t.SetTextThickness(MM(0.18 if h > 1 else 0.15))
        t.SetPosition(pcbnew.VECTOR2I(x, y)); b.Add(t)

    below = MM(1.65)
    text("+", pads["1"].x, pads["1"].y + below, 1.4)
    text("-", pads["2"].x, pads["2"].y + below, 1.4)
    text("BATT", (pads["1"].x + pads["2"].x) // 2, pads["1"].y - MM(1.8), 0.8)                     # above: C25 is below
    pcbnew.SaveBoard(f, b)
    print("battery pads labelled")


if __name__ == "__main__":
    main()
