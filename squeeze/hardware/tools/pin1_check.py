#!/usr/bin/env python3
"""Pin-1 reference sheet: docs/img/pin1_check.png.

One close-up per polarised part, with pad 1 ringed in red. Compare it with the
JLCPCB assembly preview (the red dot JLC draws for pin 1 on each part).

    python3 squeeze/hardware/tools/pin1_check.py
"""
import os
import re
import subprocess
import tempfile

import cairosvg
import matplotlib
matplotlib.use("Agg")
import matplotlib.image as mpimg  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
import pcbnew  # noqa: E402

HW = os.path.normpath(os.path.join(os.path.dirname(__file__), ".."))
PCB = os.path.join(HW, "kicad", "squeeze.kicad_pcb")
IMG = os.path.join(HW, "..", "docs", "img", "pin1_check.png")
PX_PER_MM = 60
# (ref, what pad 1 is, half-width of the close-up in mm)
PARTS = [
    ("U1", "ESP32-C3-MINI-1U: pin 1 GND, circle mark", 9.5),
    ("U2", "BQ51050B: pin 1 PGND, triangle mark", 3.0),
    ("U3", "RT9080: pin 1 VIN (VBAT), triangle mark", 2.5),
    ("U4", "BMP280: pin 1 GND (vent hole opposite)", 2.5),
    ("U5", "TPS61023: pin 1 FB, triangle mark", 2.0),
    ("D1", "RGB LED: footprint pad 2 (R) = part pin 1, dot mark", 2.0),
    ("J3", "USB-C: keyed shell, no pin-1 mark needed", 6.0),
    ("J1", "Battery: pad 1 square = + (red wire)", 3.5),
    ("J2", "Servo: 1 5V red, 2 GND brown, 3 SIG orange", 5.0),
    ("J4", "LED wires, board end: A(+3V3) R G B", 4.5),
    ("J5", "LED wires, tab end: A R G B", 4.5),
]


def main():
    b = pcbnew.LoadBoard(PCB)
    bb = b.ComputeBoundingBox(False)  # the area kicad-cli's "board area" page covers
    with tempfile.TemporaryDirectory() as tmp:
        svg, png = os.path.join(tmp, "f.svg"), os.path.join(tmp, "f.png")
        subprocess.run(["kicad-cli", "pcb", "export", "svg", "--layers", "F.Cu,F.SilkS,Edge.Cuts",
                        "--exclude-drawing-sheet", "--page-size-mode", "2", "-o", svg, PCB],
                       check=True, capture_output=True)
        m = re.search(r'width="([\d.]+)mm" height="([\d.]+)mm"', open(svg).read())
        w, h = float(m.group(1)), float(m.group(2))
        x0 = pcbnew.ToMM(bb.GetX()) + (pcbnew.ToMM(bb.GetWidth()) - w) / 2
        y0 = pcbnew.ToMM(bb.GetY()) + (pcbnew.ToMM(bb.GetHeight()) - h) / 2
        cairosvg.svg2png(url=svg, write_to=png, output_width=int(w * PX_PER_MM), background_color="white")
        im = mpimg.imread(png)
    cols = 4
    rows = (len(PARTS) + cols - 1) // cols
    fig, axs = plt.subplots(rows, cols, figsize=(4 * cols, 4.2 * rows))
    for ax in axs.flat:
        ax.set_axis_off()
    for ax, (ref, note, r) in zip(axs.flat, PARTS):
        fp = b.FindFootprintByReference(ref)
        c = fp.GetPosition()
        cx, cy = pcbnew.ToMM(c.x), pcbnew.ToMM(c.y)
        ax.imshow(im, extent=(x0, x0 + w, y0 + h, y0), interpolation="lanczos")
        ax.set_xlim(cx - r, cx + r); ax.set_ylim(cy + r, cy - r)
        p1 = next((p for p in fp.Pads() if p.GetNumber() == "1"), None)
        if p1 is not None:
            q = p1.GetPosition(); px, py = pcbnew.ToMM(q.x), pcbnew.ToMM(q.y)
            sz = max(pcbnew.ToMM(p1.GetSize().x), pcbnew.ToMM(p1.GetSize().y))
            ax.add_patch(plt.Circle((px, py), sz * 0.9 + 0.15, fill=False, ec="red", lw=2))
            if ref == "D1":
                q = next(p for p in fp.Pads() if p.GetNumber() == "2").GetPosition()
                ax.add_patch(plt.Circle((pcbnew.ToMM(q.x), pcbnew.ToMM(q.y)), 0.55, fill=False, ec="blue",
                                        lw=2, ls="--"))
        ax.set_title(f"{ref} (rot {fp.GetOrientationDegrees():.0f}°)\n{note}", fontsize=8.5)
    fig.suptitle("Pin 1 / polarity reference: red ring = KiCad pad 1"
                 " (D1: blue dashed = LED pin 1, pad 2 by footprint numbering)", fontsize=11)
    fig.tight_layout(rect=(0, 0, 1, 0.96)); fig.savefig(IMG, dpi=110); plt.close(fig)
    print("wrote", os.path.relpath(IMG))


if __name__ == "__main__":
    main()
