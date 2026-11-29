#!/usr/bin/env python3
"""Label the bring-up test pads with their function on the bottom silkscreen (one short label under each pad;
BAT = VBAT, REC = Qi rectifier output). The pads' decorative silk rings move to the fab layer to make room.
    tp_labels.py kicad/bath_monitor.kicad_pcb
"""
import sys
import pcbnew

NAMES = {"TP1": "3V3", "TP2": "GND", "TP3": "EN", "TP4": "IO0", "TP5": "D+", "TP6": "D-", "TP7": "BAT", "TP8": "REC"}


def main():
    f = sys.argv[1]
    b = pcbnew.LoadBoard(f)
    for d in list(b.GetDrawings()):                      # idempotent: drop earlier labels
        if d.GetClass() == "PCB_TEXT" and d.GetLayer() == pcbnew.B_SilkS and d.GetText() in NAMES.values():
            b.Remove(d)
    for fp in b.GetFootprints():
        name = NAMES.get(fp.GetReference())
        if not name:
            continue
        fp.Reference().SetVisible(False)                 # the function says more than "TP5"
        for g in fp.GraphicalItems():                    # the ring around the pad leaves no room between the rows
            if g.GetLayer() == pcbnew.B_SilkS and g.GetClass() != "PCB_TEXT" and g.GetClass() != "FP_TEXT":
                g.SetLayer(pcbnew.B_Fab)
        p = fp.GetPosition()
        r = max(pad.GetSize().y for pad in fp.Pads()) / 2
        t = pcbnew.PCB_TEXT(b)
        t.SetText(name)
        t.SetLayer(pcbnew.B_SilkS)
        t.SetMirrored(True)
        t.SetTextSize(pcbnew.VECTOR2I(pcbnew.FromMM(0.8), pcbnew.FromMM(0.8)))
        t.SetTextThickness(pcbnew.FromMM(0.15))
        t.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_CENTER)
        t.SetPosition(pcbnew.VECTOR2I(p.x, p.y + int(r) + pcbnew.FromMM(0.15 + 0.4)))
        b.Add(t)
    pcbnew.SaveBoard(f, b)
    print("labelled", ", ".join(f"{k} {v}" for k, v in NAMES.items()))


if __name__ == "__main__":
    main()
