#!/usr/bin/env python3
"""Back-silkscreen outlines of the parts that sit behind the PCB in the case (assembly aids, not on the PCB):
the battery (25.5 x 36 mm) against the board and the Qi coil (TDK WR303050-12F5-ID, 30 x 29.6 mm) behind it,
both centered at board x 119, y 118.
    assembly_outlines.py kicad/bath_monitor.kicad_pcb
"""
import sys
import pcbnew

MM = pcbnew.FromMM
CX, CY = 119.0, 118.0
OUTLINES = [(30.0, 29.6, "QI COIL (behind battery)", -1.2), (25.5, 36.0, "BATTERY 320 mAh (red = J1 pin 1)", -1.2)]
TEXTS = {t for _, _, t, _ in OUTLINES} | {"QI COIL (behind battery)"}


def main():
    f = sys.argv[1]
    b = pcbnew.LoadBoard(f)
    for d in list(b.GetDrawings()):                       # idempotent
        if d.GetLayer() == pcbnew.B_SilkS and ((d.GetClass() == "PCB_TEXT" and d.GetText() in TEXTS) or
                                               (d.GetClass() == "PCB_SHAPE" and d.GetShape() == pcbnew.SHAPE_T_RECT)):
            b.Remove(d)
    for W, H, text, dy in OUTLINES:
        r = pcbnew.PCB_SHAPE(b, pcbnew.SHAPE_T_RECT)
        r.SetStart(pcbnew.VECTOR2I(MM(CX - W / 2), MM(CY - H / 2)))
        r.SetEnd(pcbnew.VECTOR2I(MM(CX + W / 2), MM(CY + H / 2)))
        r.SetLayer(pcbnew.B_SilkS); r.SetWidth(MM(0.15)); r.SetFilled(False)
        b.Add(r)
        t = pcbnew.PCB_TEXT(b)
        t.SetText(text); t.SetLayer(pcbnew.B_SilkS); t.SetMirrored(True)
        t.SetTextSize(pcbnew.VECTOR2I(MM(0.8), MM(0.8))); t.SetTextThickness(MM(0.15))
        t.SetPosition(pcbnew.VECTOR2I(MM(CX), MM(CY + H / 2 + dy)))
        b.Add(t)
    pcbnew.SaveBoard(f, b)
    print("outlines:", ", ".join(f"{t} {w} x {h}" for w, h, t, _ in OUTLINES))


if __name__ == "__main__":
    main()
