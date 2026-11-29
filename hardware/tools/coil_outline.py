#!/usr/bin/env python3
"""Back-silkscreen outline of the Qi coil (TDK WR303050-12F5-ID, 30 x 29.6 mm), which sits behind the battery against
the back wall, centred on the battery (board x 119, y 118). Assembly aid only: the coil is not on the PCB.
    coil_outline.py kicad/bath_monitor.kicad_pcb
"""
import sys
import pcbnew

MM = pcbnew.FromMM
CX, CY, W, H = 119.0, 118.0, 30.0, 29.6
TEXT = "QI COIL (behind battery)"


def main():
    f = sys.argv[1]
    b = pcbnew.LoadBoard(f)
    for d in list(b.GetDrawings()):                       # idempotent
        if d.GetLayer() == pcbnew.B_SilkS and ((d.GetClass() == "PCB_TEXT" and d.GetText() == TEXT) or
                                               (d.GetClass() == "PCB_SHAPE" and d.GetShape() == pcbnew.SHAPE_T_RECT)):
            b.Remove(d)
    r = pcbnew.PCB_SHAPE(b, pcbnew.SHAPE_T_RECT)
    r.SetStart(pcbnew.VECTOR2I(MM(CX - W / 2), MM(CY - H / 2)))
    r.SetEnd(pcbnew.VECTOR2I(MM(CX + W / 2), MM(CY + H / 2)))
    r.SetLayer(pcbnew.B_SilkS); r.SetWidth(MM(0.15)); r.SetFilled(False)
    b.Add(r)
    t = pcbnew.PCB_TEXT(b)
    t.SetText(TEXT); t.SetLayer(pcbnew.B_SilkS); t.SetMirrored(True)
    t.SetTextSize(pcbnew.VECTOR2I(MM(0.8), MM(0.8))); t.SetTextThickness(MM(0.15))
    t.SetPosition(pcbnew.VECTOR2I(MM(CX), MM(CY + H / 2 - 1.2)))
    b.Add(t)
    pcbnew.SaveBoard(f, b)
    print(f"coil outline {W} x {H} mm at ({CX}, {CY})")


if __name__ == "__main__":
    main()
