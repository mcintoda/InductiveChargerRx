#!/usr/bin/env python3
"""Per-range noise, resolution and burden table for README.md (prints Markdown)."""
import math
from sim_autorange import RANGES, VFS_SHUNT, noise_density

ENBW = 1.57 * 370e3          # ~370 kHz combined INA821 (970 kHz) + 400 kHz output pole
LSB_SALEAE = 20.0 / 4096     # Logic Pro analog: +/-10 V, 12 bit
LSB_ADP = 10.0 / 16384       # Analog Discovery Pro: 14 bit, assuming a 10 V span
C_DUT = 10e-6


def si(x, unit):
    for p, s in ((1e-12, "p"), (1e-9, "n"), (1e-6, "µ"), (1e-3, "m"), (1, ""), (1e3, "k")):
        if abs(x) < p * 1000:
            return f"{x/p:.3g} {s}{unit}"
    return f"{x:.3g} {unit}"


print("| Code | Shunt | Full scale | Burden at FS | Noise, full BW (rms) | Noise, 1 kHz BW | "
      "Logic Pro LSB | ADP LSB | R·C at 10 µF |")
print("|---|---|---|---|---|---|---|---|---|")
for c, (r, ifs, rds) in enumerate(RANGES):
    en = noise_density(c) / r                          # A/rtHz
    print(f"| {c}{' (opt.)' if c == 0 else ''} | {si(r, 'Ω')} | {si(ifs, 'A')} | {si(VFS_SHUNT + ifs*rds, 'V')} | "
          f"{si(en*math.sqrt(ENBW), 'A')} | {si(en*math.sqrt(1.57e3), 'A')} | "
          f"{si(LSB_SALEAE/4.0*ifs, 'A')} | {si(LSB_ADP/4.0*ifs, 'A')} | {si(r*C_DUT, 's')} |")
