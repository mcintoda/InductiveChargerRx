#!/usr/bin/env python3
"""Draws img/how-it-works.svg: the front end's circuit, simplified, with numbered notes."""
import os

W, H = 1500, 1320
CUR, SEN, SIG, DIG, PWR = "#d9480f", "#1971c2", "#2b8a3e", "#7048e8", "#868e96"
o = []
def a(s): o.append(s)
def line(x1, y1, x2, y2, c="#222", w=2, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    a(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{c}" stroke-width="{w}"{d} stroke-linecap="round"/>')
def poly(pts, c="#222", w=2, dash=None):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    a(f'<polyline points="{" ".join(f"{x},{y}" for x, y in pts)}" fill="none" stroke="{c}" stroke-width="{w}"{d} stroke-linejoin="round"/>')
def text(x, y, s, size=14, c="#222", anchor="start", weight="normal", italic=False):
    st = ' font-style="italic"' if italic else ""
    s = str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    a(f'<text x="{x}" y="{y}" font-size="{size}" fill="{c}" text-anchor="{anchor}" font-weight="{weight}"{st}>{s}</text>')
def box(x, y, w, h, c="#222", fill="#fff", dash=None, r=6, sw=2):
    d = f' stroke-dasharray="{dash}"' if dash else ""
    a(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" stroke="{c}" stroke-width="{sw}"{d}/>')
def dot(x, y, c="#222", r=4): a(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{c}"/>')
def resistor(x1, x2, y, c=CUR):   # zigzag between x1 and x2
    n, h = 6, 7
    step = (x2 - x1 - 16) / n
    pts = [(x1, y), (x1 + 8, y)]
    for i in range(n):
        pts.append((x1 + 8 + step * (i + 0.5), y + (h if i % 2 == 0 else -h)))
    pts += [(x2 - 8, y), (x2, y)]
    poly(pts, c, 2)
def switch(x1, x2, y, c=CUR):
    line(x1, y, x1 + 12, y, c); dot(x1 + 12, y, c, 3)
    line(x1 + 12, y, x2 - 12, y - 12, c); dot(x2 - 12, y, c, 3); line(x2 - 12, y, x2, y, c)
def triangle(x, y, w, h, label, sub="", c=SIG):  # opamp pointing right, (x,y)=top-left
    a(f'<polygon points="{x},{y} {x+w},{y+h/2} {x},{y+h}" fill="#ebfbee" stroke="{c}" stroke-width="2"/>')
    text(x + w * 0.38, y + h / 2 - 2, label, 13, "#222", "middle", "bold")
    if sub: text(x + w * 0.38, y + h / 2 + 14, sub, 11, "#444", "middle")
def netlabel(x, y, s, c, anchor="start"):
    text(x, y + 4, s, 12, c, anchor, "bold")
def badge(x, y, n):
    a(f'<circle cx="{x}" cy="{y}" r="13" fill="#212529"/>')
    text(x, y + 5, str(n), 14, "#fff", "middle", "bold")
def diode(x, y, right=True, c=CUR):  # small diode on a horizontal line, 24 px long
    if right:
        a(f'<polygon points="{x},{y-7} {x},{y+7} {x+12},{y}" fill="{c}"/>'); line(x + 12, y - 7, x + 12, y + 7, c)
    else:
        a(f'<polygon points="{x+12},{y-7} {x+12},{y+7} {x},{y}" fill="{c}"/>'); line(x, y - 7, x, y + 7, c)

a(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" font-family="Helvetica, Arial, sans-serif">')
a(f'<rect width="{W}" height="{H}" fill="#ffffff"/>')
text(30, 40, "Autoranging current front end: how it works", 24, "#111", weight="bold")
text(30, 64, "Simplified. Thick orange = the DUT's current. Blue = sense (no current). Green = analog signal. Purple = digital / control.", 14, "#555")

# ---------------- current path ----------------
YT = 110                     # top wire
GND = 650                    # ground rail
# battery
bx = 120
line(bx, YT, bx, 150, CUR, 3)
for i, (wd, y) in enumerate(((36, 150), (20, 160), (36, 170), (20, 180))):
    line(bx - wd / 2, y, bx + wd / 2, y, "#222", 3 if wd == 36 else 5)
line(bx, 180, bx, GND, CUR, 3)
text(bx - 14, 230, "Battery or", 13, anchor="end"); text(bx - 14, 246, "bench supply", 13, anchor="end"); text(bx - 14, 262, "1.8–4.5 V", 13, "#555", "end")
text(bx + 10, 145, "+", 16, "#222", weight="bold")
# PTC + TVS
line(bx, YT, 160, YT, CUR, 3); box(160, YT - 10, 46, 20, CUR, "#fff4e6", r=3); text(183, YT - 16, "PTC", 11, "#555", "middle")
line(206, YT, 250, YT, CUR, 3)
XL, XR = 250, 560            # left (star) bus, right (DUT_OUT) bus
ROWS = [("R0", "0.1 Ω", "300 mA", "Q0"), ("R1", "1 Ω", "30 mA", "Q1"), ("R2", "10 Ω", "3 mA", ""),
        ("R3", "100 Ω", "300 µA", ""), ("R4", "1 kΩ", "30 µA", ""), ("R5", "10 kΩ", "3 µA", ""), ("R6", "100 kΩ", "300 nA", "")]
Y0, DY = 160, 52
ys = [Y0 + DY * k for k in range(7)]
dot(XL, YT, CUR, 6); text(XL - 6, YT - 14, "star point", 12, "#555", "middle")
line(XL, YT, XL, ys[-1] + 70, CUR, 3)
line(XR, ys[0], XR, ys[-1] + 70, CUR, 3)
for k, (rn, rv, fs, q) in enumerate(ROWS):
    y = ys[k]
    dot(XL, y, CUR)
    line(XL, y, 290, y, CUR, 3); resistor(290, 380, y)
    text(335, y - 12, f"{rn} {rv}", 12, "#222", "middle", "bold")
    text(335, y + 22, f"{fs} range", 10, "#777", "middle")
    line(380, y, 430, y, CUR, 3); dot(410, y, SEN)
    line(410, y, 410, y - 16, SEN, 1.5); netlabel(414, y - 18, f"s{k}", SEN)
    switch(430, 510, y)
    line(510, y, XR, y, CUR, 3); dot(XR, y, CUR)
    text(270, y + 4, str(k), 11, "#fff", "middle", "bold") if False else None
    a(f'<circle cx="{XL+22}" cy="{y-14}" r="9" fill="#fff" stroke="#adb5bd"/>'); text(XL + 22, y - 10, str(k), 11, "#495057", "middle", "bold")
# FET labels and the current mux box
for k in (0, 1):
    text(470, ys[k] - 18, f"{ROWS[k][3]} P-FET", 11, "#222", "middle", "bold")
box(436, ys[2] - 30, 84, ys[6] - ys[2] + 52, "#495057", "none", "6 4")
text(472, ys[6] + 38, "TMUX1108 #2", 11, "#495057", "middle", "bold"); text(472, ys[6] + 51, "current mux", 11, "#495057", "middle")
# clamp diodes
yc = ys[-1] + 70
line(XL, yc, 380, yc, CUR, 2); diode(380, yc - 0, True); line(392, yc, XR, yc, CUR, 2)
line(XL, yc + 26, 380, yc + 26, CUR, 2); diode(380, yc + 26, False); line(392, yc + 26, XR, yc + 26, CUR, 2)
line(XL, yc, XL, yc + 26, CUR, 2); line(XR, yc, XR, yc + 26, CUR, 2)
text(405, yc + 50, "BAS116 clamp (backstop only)", 11, "#777", "middle")
# DUT_OUT to DUT
line(XR, ys[0], XR, YT, CUR, 3); line(XR, YT, 1180, YT, CUR, 3)
dot(XR, YT, CUR, 5); text(XR + 8, YT - 10, "DUT_OUT", 12, CUR, weight="bold")
box(1180, YT - 30, 160, 110, CUR, "#fff4e6")
text(1260, YT + 0, "DUT", 18, "#222", "middle", "bold"); text(1260, YT + 22, "(your board, with its", 11, "#555", "middle")
text(1260, YT + 36, "own decoupling C)", 11, "#555", "middle")
line(1260, YT + 80, 1260, GND, CUR, 3); line(bx, GND, 1260, GND, CUR, 3)
text(700, GND - 6, "ground: DUT, probe and analyzer share it (high-side sensing)", 12, "#777", "middle")
for x in (bx, 1260): dot(x, GND, CUR)
badge(330, 98, 1)

# ---------------- analog chain ----------------
# sense mux
mx, my = 600, 160
box(mx, my, 110, 200, SEN, "#e7f5ff")
text(mx + 55, my + 22, "TMUX1108 #1", 12, "#222", "middle", "bold"); text(mx + 55, my + 38, "sense mux", 12, "#222", "middle")
for k in range(7):
    netlabel(mx - 6, my + 62 + 18 * k, f"s{k}", SEN, "end"); line(mx - 4, my + 58 + 18 * k, mx, my + 58 + 18 * k, SEN, 1.5)
text(mx + 55, my + 190, "A2..A0", 11, DIG, "middle", "bold")
# INA821
ix, iy = 780, 175
triangle(ix, iy, 120, 130, "INA821", "G = 10")
text(ix + 8, iy + 42, "+", 16, "#222", weight="bold"); text(ix + 8, iy + 98, "−", 18, "#222", weight="bold")
# INA+ from star point: net label
poly([(ix, iy + 38), (760, iy + 38), (760, 140)], SEN, 1.5); text(760, 134, "from star point", 12, SEN, "middle", "bold")
poly([(mx + 110, my + 100), (750, my + 100), (750, iy + 94), (ix, iy + 94)], SEN, 1.5)
text(ix + 50, iy + 150, "REF = 0.5 V", 11, "#555", "middle")
badge(745, 150, 2)
# stage 2
sx, sy = 960, 190
line(ix + 120, iy + 65, sx, iy + 65, SIG, 2)
dot(930, iy + 65, SIG)
triangle(sx, sy, 100, 100, "OPA365", "× 13.4")
line(sx + 100, sy + 50, 1090, sy + 50, SIG, 2); dot(1070, sy + 50, SIG)
resistor(1090, 1140, sy + 50, SIG); text(1115, sy + 30, "200 Ω", 11, "#555", "middle")
line(1140, sy + 50, 1180, sy + 50, SIG, 2)
line(1160, sy + 50, 1160, sy + 72, SIG, 2); line(1148, sy + 72, 1172, sy + 72, SIG, 2); line(1148, sy + 80, 1172, sy + 80, SIG, 2)
text(1178, sy + 82, "2.2 nF", 11, "#555")
netlabel(1185, sy + 50, "", SIG)
badge(1010, 170, 3)

# analyzer header
hx, hy = 1180, 300
box(hx, hy, 290, 250, "#212529", "#f8f9fa")
text(hx + 145, hy + 24, "Logic Pro / Analog Discovery Pro", 13, "#222", "middle", "bold")
rows = [("I_OUT", "analog: 0.5 V = 0, 4.5 V = full scale", SIG), ("V_DUT", "analog: DUT voltage ×1", SIG),
        ("RANGE0..2", "digital: which shunt", DIG), ("VALID", "digital: low for 1.5–4 µs per switch", DIG),
        ("OVL", "digital: over 30 mA range", DIG)]
for i, (n, d, c) in enumerate(rows):
    y = hy + 56 + 38 * i
    dot(hx, y, c, 5); text(hx + 12, y + 5, n, 13, c, weight="bold"); text(hx + 105, y + 5, d, 11, "#444")
poly([(1180, sy + 50), (1180, sy + 50)], SIG)
poly([(1172, sy + 50), (1172, sy + 50)], SIG)
poly([(1180, sy + 50), (1165, sy + 50), (1165, hy + 56), (hx, hy + 56)], SIG, 2)
# V_DUT buffer
vx, vy = 960, 400
triangle(vx, vy, 90, 70, "OPA365", "× 1")
line(vx, vy + 35, vx - 30, vy + 35, CUR, 1.5); netlabel(vx - 34, vy + 35, "DUT_OUT (via 10 kΩ)", CUR, "end")
poly([(vx + 90, vy + 35), (1120, vy + 35), (1120, hy + 94), (hx, hy + 94)], SIG, 2)

# ---------------- range control ----------------
cy = 690
box(30, cy, 1440, 410, "#dee2e6", "#fbfbfd", r=10, sw=1)
text(50, cy + 28, "Range control", 16, "#111", weight="bold")
# power (column A)
box(50, cy + 50, 430, 140, PWR, "#f8f9fa")
text(70, cy + 74, "Power (from USB-C 5 V)", 13, "#222", weight="bold")
for i, t in enumerate(("MT3608 boost → +9 V, charge pump → −7.5 V: INA821 rails", "LP2985 → +5.0 V: OPA365s, muxes, 0.5 V reference",
                       "ME6211 → +3.3 V: RP2040, comparators, logic", "74LVC2G04 runs from V_IN: P-FET gates swing 0…V_IN")):
    text(70, cy + 100 + 22 * i, t, 12, "#444")
# comparators (column B)
cx = 610
box(cx, cy + 50, 220, 150, SIG, "#ebfbee")
text(cx + 110, cy + 72, "TLV3502 comparators", 12, "#222", "middle", "bold")
for i, (n, d) in enumerate((("UP", "> 90 % of full scale"), ("NEG", "< −10 % (reverse)"), ("DN", "< 8 % of full scale"))):
    text(cx + 14, cy + 100 + 26 * i, n, 13, SIG, weight="bold"); text(cx + 62, cy + 100 + 26 * i, d, 11, "#444")
netlabel(cx - 8, cy + 125, "OPA365 out ÷ 2", SIG, "end"); line(cx - 4, cy + 121, cx, cy + 121, SIG, 2)
box(cx, cy + 220, 220, 60, "#c92a2a", "#fff5f5")
text(cx + 14, cy + 245, "JUMP", 13, "#c92a2a", weight="bold"); text(cx + 62, cy + 245, "> 300 % (big step)", 11, "#444")
text(cx + 62, cy + 264, "fast path to the 30 mA range", 11, "#444")
netlabel(cx - 8, cy + 254, "INA821 out ÷ 3", SIG, "end"); line(cx - 4, cy + 250, cx, cy + 250, SIG, 2)
badge(cx + 220, cy + 42, 4)
# latch + gate drive (column C)
lx = 900
box(lx, cy + 220, 140, 60, "#c92a2a", "#fff5f5")
text(lx + 70, cy + 244, "74LVC1G74", 12, "#222", "middle", "bold"); text(lx + 70, cy + 262, "latch", 11, "#444", "middle")
line(cx + 220, cy + 250, lx, cy + 250, "#c92a2a", 2)
box(lx, cy + 310, 140, 60, "#c92a2a", "#fff5f5")
text(lx + 70, cy + 334, "OR + 74LVC2G04", 12, "#222", "middle", "bold"); text(lx + 70, cy + 352, "gate drivers", 11, "#444", "middle")
line(lx + 70, cy + 280, lx + 70, cy + 310, "#c92a2a", 2)
netlabel(lx - 8, cy + 340, "→ Q0, Q1 gates", "#c92a2a", "end"); line(lx - 4, cy + 340, lx, cy + 340, "#c92a2a", 2)
text(lx + 70, cy + 392, "no firmware in this path: Q1 on in ~80 ns", 11, "#c92a2a", "middle", italic=True)
# RP2040 (column D)
rx = 1150
box(rx, cy + 50, 250, 320, DIG, "#f3f0ff")
text(rx + 125, cy + 76, "RP2040", 16, "#222", "middle", "bold")
text(rx + 125, cy + 96, "core 1: 100 ns polling loop", 11, "#444", "middle")
for i, t in enumerate(("UP or NEG → up one range", "DN held max(20 µs, 3·R·C_DUT)", "   → down one range", "sets A2..A0 and the Q0/Q1",
                       "   gates in one GPIO write", "VALID low while it settles", "core 0: USB settings, UF2")):
    text(rx + 16, cy + 128 + 24 * i, t, 12, "#333")
poly([(cx + 220, cy + 125), (rx, cy + 125)], DIG, 2); text(990, cy + 118, "UP  NEG  DN", 11, DIG, "middle", "bold")
poly([(lx + 140, cy + 250), (rx, cy + 250)], DIG, 2); text(1095, cy + 243, "latched / clear", 10, DIG, "middle")
poly([(rx, cy + 340), (lx + 140, cy + 340)], DIG, 2); text(1095, cy + 333, "Q0 / Q1 request", 10, DIG, "middle")
# buses up to the analyzer
poly([(1290, cy + 50), (1290, 550)], DIG, 4)
poly([(1360, cy + 50), (1360, 550)], DIG, 2)
text(1282, cy + 22, "A2..A0 = range code → both muxes + analyzer", 12, DIG, "end", "bold")
text(1368, cy + 22, "VALID, OVL", 11, DIG)
badge(1290, 610, 5)

# ---------------- notes ----------------
ny = cy + 450
notes = ["The DUT's current flows through exactly one shunt, the one for the current range. Every range drops 30 mV at full scale.",
         "The sense mux taps that shunt's own node (Kelvin), so the switch's resistance is not part of the measurement.",
         "×134 total gain: 30 mV across the shunt becomes 0.5 to 4.5 V at I_OUT.",
         "Comparators pick the range: near the top → smaller shunt in ~0.8 µs; a big step → 30 mA range in hardware; low → bigger shunt after a hold.",
         "The range code is recorded next to I_OUT; reconstruct.py turns each sample into amps: I = (V − 0.5 V) / gain[range]."]
for i, t in enumerate(notes):
    badge(50, ny + 34 * i, i + 1)
    text(74, ny + 34 * i + 5, t, 13, "#222")
a("</svg>")

out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "img", "how-it-works.svg")
open(out, "w").write("\n".join(o))
print("wrote", out)
