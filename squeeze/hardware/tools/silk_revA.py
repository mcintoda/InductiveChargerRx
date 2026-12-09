#!/usr/bin/env python3
"""Rev A: replace the board-level silkscreen labels of the routed board with gen_pcb.SILK
(the routed board was generated before the labels were corrected; re-running gen_pcb would
lose the routing).

    python3 squeeze/hardware/tools/silk_revA.py

Fixes: J1 "+" and "-" were swapped (the "+" sat beside the GND pad); the servo labels ran off
the board edge and "SERVO" overlapped pad 1; one letter per wire pad instead of a spaced string.
"""
import os
import sys

import pcbnew

sys.path.insert(0, os.path.dirname(__file__))
from gen_pcb import SILK, V, mm  # noqa: E402

PCB = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "kicad", "squeeze.kicad_pcb"))

board = pcbnew.LoadBoard(PCB)
old = [d for d in board.GetDrawings() if d.GetClass() == "PCB_TEXT" and d.GetLayer() == pcbnew.F_SilkS]
for d in old:
    board.Remove(d)
for t, x, y, s in SILK:
    tx = pcbnew.PCB_TEXT(board)
    tx.SetText(t); tx.SetPosition(V(x, y)); tx.SetLayer(pcbnew.F_SilkS)
    tx.SetTextSize(pcbnew.VECTOR2I(mm(s), mm(s))); tx.SetTextThickness(mm(0.15 if s >= 0.8 else 0.1))
    board.Add(tx)
board.Save(PCB)
print(f"replaced {len(old)} labels with {len(SILK)}")
