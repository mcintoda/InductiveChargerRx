# Autoranging current front end for Saleae Logic Pro / Analog Discovery Pro

A bench current probe: it goes in series with the DUT's supply (battery or bench supply) and turns current into
two analog signals plus a range code on digital lines. The analyzer records all of them on one time base, and
[`reconstruct.py`](reconstruct.py) merges them into one current trace that runs from 0.1 µA to 30 mA.

**Status: design and simulation only. No schematic or PCB yet, nothing built.** It's laid out for a small
JLCPCB-assembled board (about 32 × 48 mm, 4 layers, every part SMD and on one side): see
[Building it at JLCPCB](#building-it-at-jlcpcb) and [`bom_jlc.csv`](bom_jlc.csv). Part choices are checked against
TI datasheets. Every BOM line has an LCSC number, and all were in stock in JLC's parts library on 2026-12-12.

| | |
|---|---|
| Current | ±30 mA continuous, 7 decade ranges from 300 nA to 300 mA full scale (300 mA range optional) |
| Resolution | ~0.3 nA rms at full bandwidth in the 300 nA range; **0.1 µA is ~2 % of one range's span, not its noise floor** |
| Burden | ≤ 38 mV steady at any current up to 30 mA (30 mV across the shunt plus the switch). Brief peaks during range changes: 36 mV (10 µF on the DUT), 105 mV (1 µF), 171 mV (0.1 µF), simulated |
| Range switching | Up one decade in ~0.8 µs; 3 µA → 30 mA range in 2.4 µs (10 µF on the DUT). With 0.1 µF the hardware JUMP path gets there 0.6 µs after the step. Down-steps wait a hold time set by the DUT's capacitance (all simulated) |
| Bandwidth | ~370 kHz analog, every range. Also see [The DUT's capacitor](#the-duts-capacitor-the-limit-that-matters) |
| DUT voltage | 1.8 to 4.5 V for every range. Below 1.8 V the P-FET ranges (30 mA, 300 mA) can't turn on, so 3 mA is the top. 6 V absolute |
| Outputs | `I_OUT` 0.5 V (zero) to 4.5 V (full scale of the active range); `V_DUT` ×1; `RANGE0..2`, `VALID`, `OVL` as 3.3 V logic |
| Instruments | Uses 2 analog + 5 digital channels: Logic Pro 8/16, ADP3450, ADP3250, ADP2230 all fit |
| Power | USB-C, 5 V, ~40 mA; an RP2040 does the range control, the USB settings link and the firmware updates (drag-and-drop UF2, no programmer needed) |

![how it works](img/how-it-works.png)

*How it works, simplified ([SVG](img/how-it-works.svg); redraw with `python3 draw_diagram.py`).*

## Why one "10 mA range" can't resolve 0.1 µA, and what this does instead

The request was ideally a single 10 mA range that still resolves 0.1 µA. That's a 100 000 : 1 span (100 dB,
17 bits), and with a shunt it fails before the ADC is even involved:

- **Burden caps the shunt.** For ≤ 30 mV burden at 30 mA, the shunt is ≤ 1 Ω. Then 0.1 µA is 0.1 µV across it.
- **Amplifier noise swamps 0.1 µV.** A good instrumentation amp is ~7 nV/√Hz. Over 370 kHz that's ~7 µV rms,
  which on 1 Ω is **7 µA rms**. 0.1 µA needs the bandwidth cut to ~70 Hz. On top of that, a 1 µV/°C offset drift is
  1 µA/°C on 1 Ω.
- **The ADC can't reach it either.** Logic Pro analog is 12 bits over ±10 V: 4.9 mV per code, which is 37 µA per
  code on a 30 mA scale. The ADP's 14 bits make that ~4.6 µA. Neither gets near 0.1 µA.

So the board switches shunts. It does it in hardware, in about a microsecond, and puts the range number on digital
lines that the analyzer samples alongside `I_OUT`. Software reads the range bits for every sample, so the result
behaves like one 30 mA range that resolves 0.1 µA (in fact nanoamps) whenever the current is small. You never
pick a range by hand, though you can lock one (see [Firmware](#firmware-rp2040)).

Approaches considered and dropped:

- **Log amplifier** (diode in a transimpedance loop): one channel covers the whole span, but its bandwidth falls
  with current (a few kHz at 0.1 µA), its scale drifts with temperature, and its accuracy is about ±5 %.
- **Series-stacked shunts with bypass FETs**: each bypass FET's Rds(on) sits inside the measurement in the high
  ranges, at ~5–10 % of 1 Ω and with a 0.4 %/°C tempco.
- **Diode-bypassed shunts** (no switching): ~0.6 V burden at 30 mA, and the diodes' leakage spoils the low ranges.

## Architecture

```
 V_IN (battery / bench supply)                                                       DUT
  ──PTC──┬──────────────────────── Kelvin star point ─────────────────┬──── … ──────┐
         │TVS                                                         │ INA+         │
         ┴         ┌───────┬────────┬────────┬── … ──┐               │              │
                   R1      R2       R3       R4      R6               │              │
                  1Ω     10Ω     100Ω      1kΩ …  100kΩ              │              │
       sense 1 ───┤      ┤        ┤        ┤       ┤ ─── sense 2..6   │              │
                   │      │        │        │       │                 │              │
                  Q1     S2 ───── S3 ───── S4 … ── S6  TMUX1108 #2    │              │
                (P-FET)   └─────── current mux, D ──┐  (current path) │              │
                   │                                │                 │              │
                   └────────────────────────────────┴───── DUT_OUT ───┴──────────────┘
                     clamp: 2× BAS116 antiparallel, V_IN ↔ DUT_OUT

  sense 0..6 ──1k──► TMUX1108 #1 (sense mux) ──► INA−      both muxes: A2..A0 = range code
                                                           (same three RP2040 pins, also to the analyzer)
                 INA821, G = 10, REF = 0.5 V ──► OPA365 ×13.4 ──► 200 Ω/2.2 nF ─► I_OUT
                     │                               │
                     └─ ÷3 ─► JUMP comparator        ├─ ÷2 ─► UP / DN / NEG comparators
                              │ (3× full scale)      │        (90 % / 8 % / −10 % of full scale)
                              ▼                      ▼
                74LVC1G74 latch ─OR─► 74LVC2G04 ─► Q1    RP2040 core 1 ──► Q0/Q1 gates, A2..A0,
                (no firmware in this path; inverter       polling loop       VALID, OVL
                 powered from V_IN)
  DUT_OUT ──10k──► OPA365 ×1 ──► V_DUT
```

### Shunt bank: parallel branches, Kelvin-sensed through a mux

Each range is a branch from the V_IN star point to DUT_OUT: one shunt in series with one switch. Only one branch
conducts, apart from short overlaps during range changes. The two high-current ranges switch with P-FETs. The five
low ranges (≤ 3 mA) switch through a second TMUX1108 used as a current mux. Its 2.5 Ω on-resistance costs ≤ 7.5 mV
there, and it's rated 50–60 mA continuous and 160–300 mA peak, plenty for transients.

The instrumentation amp reads the **shunt alone**. INA+ goes to the star point. INA− goes to the node between the
selected shunt and its switch, chosen by the sense mux. Only the INA's input bias current (≤ 0.5 nA) flows through
the sense mux, so neither mux's resistance nor the FET's Rds(on) is part of the measurement. Gain then depends only
on the shunt and the gain resistors, at any temperature.

**Both muxes share the same three address lines, and those lines are the range code.** The same signals go to the
analyzer through 33 Ω resistors, so what the analyzer logs is, by construction, what the amplifier was looking at.
Codes 0 and 1 address unconnected inputs on the current mux, so in the FET ranges no low-range branch conducts.

| Code | Shunt | Full scale | Switch | Notes |
|---|---|---|---|---|
| 0 | 0.1 Ω 1 % 2512 | 300 mA | AO3401A | Optional, not fitted by default (see [Limits](#limits-and-options)) |
| 1 | 1 Ω 1 % 1206 | 30 mA | AO3401A | Power-up default and overload range |
| 2 | 10 Ω 0.1 % 25 ppm 0603 | 3 mA | current mux S2 | |
| 3 | 100 Ω 0.1 % 25 ppm 0603 | 300 µA | current mux S3 | |
| 4 | 1 kΩ 0.1 % 25 ppm 0603 | 30 µA | current mux S4 | |
| 5 | 10 kΩ 0.1 % 25 ppm 0603 | 3 µA | current mux S5 | |
| 6 | 100 kΩ 0.1 % 25 ppm 0603 | 300 nA | current mux S6 | Guard ring, see [Layout](#layout) |

Every range is 30 mV at full scale, so the burden is about the same in every range (30–38 mV with the switch).

**P-FET drive without a gate rail.** Q0 and Q1 have their sources on the shunt side. Each gate is driven by one
half of a 74LVC2G04 whose supply pin is V_IN itself (taken upstream of the Kelvin point, so its microamps aren't
measured). The gate therefore swings between 0 V (on, Vgs = −V_IN) and V_IN (off), whatever the DUT voltage is.
That replaces the old +8.5 V rail and four UCC27524 drivers. The cost is the 1.8 V minimum: the 74LVC is rated
from 1.65 V, and the AO3401A's Vgs(th) is −1.3 V at most. A 100 kΩ pull-up to V_IN on the range-1 driver input
keeps Q1 on whenever the probe has no USB power. The 74LVC1G32 driving that input has partial-power-down outputs
(Ioff), so it doesn't drag the pull-up down.

**Switching order** (the address and the gates come from the same RP2040 GPIO write):

- Between two mux ranges, the mux breaks before it makes. The gap is a few ns, which the DUT's capacitor rides
  through: 30 mA for 10 ns from 0.1 µF is a 3 mV dip. The clamp diodes catch a DUT with no capacitance at all.
- Into a FET range: the FET turns on, then 100 ns later the address moves (the current mux opens).
- Out of a FET range into range 2: the address moves (the current mux closes), then the FET turns off 100 ns later.
  So that boundary is make-before-break in both directions.

**Clamp:** two antiparallel BAS116 low-leakage diodes across the bank. They pass well under 1 pA at the ≤ 30 mV
normal bank voltage and only conduct (~0.5–0.8 V) if something outruns the range switching. In simulation they
never had to conduct. Don't substitute 1N4148s: their saturation current is ~1000× higher, which at 30 mV is a
couple of nA, ~1 % of the 300 nA range.

### Amplifier chain

- **INA821**, G = 10 (R_G = 5.49 kΩ 0.1 %), rails **+9 V / about −7.5 V**, both RC-filtered (47 Ω + 10 µF) straight
  off the boost converter. The INA821's ~110 dB supply rejection makes LDOs unnecessary. Its input common-mode range
  is (V−)+2 to (V+)−2, i.e. about −5.5 to +7 V, which covers every DUT voltage with room to spare. Datasheet figures: 0.15 nA typical bias
  current (0.5 nA max), 970 kHz bandwidth at G = 10, 7 nV/√Hz, CMRR ≥ 110 dB at G = 10. At 4.2 V common mode that
  CMRR is ≤ 13 µV, a fixed offset that calibration removes. It's the fastest of the low-bias-current TI INAs:
  INA828 is 640 kHz and 1.2 V/µs. INA849/851 are faster but have 5–20 nA bias current, which is 2–7 % of the
  300 nA range.
- **Stage 2: OPA365** (50 MHz, rail-to-rail, 5 V), non-inverting ×13.4 (12.4 k / 1.0 k) about VREF. Output: 0.5 V
  at zero, 4.5 V at full scale. It's linear down to −10 % of full scale, so small reverse currents show, and stays
  linear to ~110 % before the rail.
- **Output filter** 200 Ω + 2.2 nF C0G (360 kHz pole). This is the anti-alias filter, and it isolates the cable.
- **VREF 0.500 V**: a divider from the 5 V analog rail, buffered by an OPA365. It needs no precision reference:
  VREF sets the zero point of both stages, so a VREF drift moves the output by ΔVREF, which is only
  ΔVREF / 134 referred to the shunt (~0.2 µV/°C).
- **V_DUT buffer**: OPA365 ×1 behind 10 kΩ, for power calculations and checking the DUT's supply. Nothing
  capacitive sits on DUT_OUT (see below).

### Range control

Four comparator channels (2× TLV3502, 4.5 ns, on 3.3 V):

| Comparator | Watches | Trips at | Meaning |
|---|---|---|---|
| UP | stage 2 output ÷ 2 | 90 % of full scale | step up one range (to a smaller shunt) |
| NEG | stage 2 output ÷ 2 | −10 % of full scale | reverse current beyond what the range shows: step up |
| DN | stage 2 output ÷ 2 | 8 % of full scale | candidate to step down (after the hold time) |
| JUMP | INA output ÷ 3, Schottky-clamped | 300 % of full scale | step change far beyond the range: go to the 30 mA range in hardware |

The ranges are a decade apart. The 8 % down threshold lands at 80 % of the next range, under its 90 % up
threshold, so a steady current can't bounce between two ranges.

JUMP presets a 74LVC1G74 flip-flop. Its output is ORed (74LVC1G32) into the 30 mA branch's gate driver, so a
current step from sleep to full load turns on the 1 Ω branch ~80 ns after the comparator sees it, with no firmware
in the path. The firmware notices the latch, finishes the switch (mux, other gates) and clears it. The same pull-up
makes the 30 mA range the power-up and reset state, so a crashed MCU leaves the probe in its lowest-burden range,
not open.

The comparators are TLV3502 (dual, 4.5 ns, SOT-23-8). JLC had 4273 in stock against 201 of the slower TLV3202.

## Firmware (RP2040)

Core 1 runs a polling loop with interrupts off (~100 ns per pass, single-cycle SIO GPIO). Core 0 handles a USB CDC
command line: `auto`, `lock <k>`, `min <k>` / `max <k>`, `cdut <farads>`, `hold <µs>`, `cal …`, `status`. The
range logic, as simulated in [`sim_autorange.py`](sim_autorange.py):

```c
// set_range() writes A2..A0 and the Q0/Q1 gate requests in one SIO write, then does the
// FET-overlap step described above (100 ns later) when a P-FET range is involved.
for (;;) {
    in = sio_hw->gpio_in;
    if (in & JUMP_LATCHED) {                 // hardware already turned Q1 on
        set_range(1); clear_latch();
        blank(T_BLANK_UP); lock_up(T_LOCK_UP); code = 1;
    } else if ((in & (UP | NEG)) && code > top && now >= lock_up_until) {
        set_range(--code);
        blank(T_BLANK_UP); lock_up(T_LOCK_UP);
    } else if ((in & DN) && code < bottom && now >= valid_until) {
        if (!dn_since) dn_since = now;
        else if (now - dn_since >= max(T_HOLD, 3 * R[code] * C_SET)) {
            set_range(++code);
            blank(T_BLANK_DN); dn_since = 0;
        }
    } else if (!(in & DN)) dn_since = 0;
}
```

| Constant | Value | Why |
|---|---|---|
| T_MAKE | 100 ns | FET overlap at the range 1 ↔ 2 (and 0 ↔ 1) boundary |
| T_LOCK_UP | 600 ns | the INA settles before UP is trusted again; sets the ~0.8 µs per decade |
| T_BLANK_UP / T_BLANK_DN | 1.5 µs / 4 µs | `VALID` low; software bridges these samples |
| T_HOLD | 20 µs | minimum time below 8 % before stepping down: rides through short gaps in bursty loads |
| C_SET | 10 µF (settable) | the DUT capacitance used for the down-step hold, see next section |

## The DUT's capacitor: the limit that matters

Any DUT has decoupling capacitance on its supply, often 10–100 µF. In series with a shunt it makes a low-pass
filter, τ = R_shunt × C_DUT: the capacitor supplies fast current changes and the shunt only sees them as the
capacitor recharges. With 10 µF that's 10 µs in the 30 mA range, but 0.1 s in the 3 µA range and 1 s in the
300 nA range. Every series ammeter has this (a PPK2, a µCurrent, a DMM). It's also what the battery itself sees,
except that the battery's own resistance is far smaller.

Three consequences, all handled:

1. **Charge and energy are exact** regardless (charge is conserved). The simulated capture totals agree with the
   truth to 0.05 %.
2. **Down-ranging must wait for the capacitor.** A shunt one decade bigger initially shows the same voltage as
   before the switch, so a naive ranger falls through several ranges and climbs back. The first simulation did
   exactly that. The hold is therefore `max(20 µs, 3·R·C_SET)`: going from 30 mA back to the 3 µA range takes
   ~35 ms with 10 µF. Readings are valid all the way down, just coarser until the right range is reached. If
   C_SET is set 10× too low, the ranger still doesn't oscillate (simulated). Up-ranging is unaffected, and it's
   the direction that loses data if it's slow.
3. **The waveform can be corrected.** Once a range is in use, V_bank = I·R is known at every sample, and the
   current the DUT drew from its own capacitor is C·dV_bank/dt. `reconstruct.py --cdut 10e-6` adds that back.
   `--estimate-c` finds C from the creep after the board's own down-steps. In simulation it recovered 4.47, 10.0
   and 19.95 µF for true values of 4.7, 10 and 22 µF. The correction's bandwidth is per range (100 kHz in the mA
   ranges down to 50 Hz at 300 nA), because differentiating amplifies noise. Even 50 Hz is far faster than the
   1 s time constant it replaces.

Don't add capacitance to DUT_OUT on the probe. It would make τ worse.

![simulated range switching](img/sim_autorange.png)

*Simulated: 2 µA sleep → 29 mA burst with a 10 µF DUT. Four up-steps in 2.4 µs (top). Back to sleep: each
down-step waits 3·R·C (middle). The raw `I_OUT` as a Logic Pro records it (bottom).*

![reconstructed trace](img/reconstruct.png)

*`reconstruct.py --estimate-c` on that capture. Grey: true DUT current. Blue: shunt current (raw), still creeping
toward 2 µA 200 ms later. Red: corrected, sitting on the true 2.000 µA, then on the 0.1 µA step to 2.100 µA at
150 ms (~6 nA rms noise). Between 25.3 and 28.3 ms, 2 µA is still being read in the 300 µA range, at ~5 Logic Pro
codes, before the next down-step.*

## Noise, resolution and accuracy

From [`budget.py`](budget.py) (INA821 voltage and current noise plus shunt thermal noise; ~580 kHz noise bandwidth):

| Code | Shunt | Full scale | Burden at FS | Noise, full BW (rms) | Noise, 1 kHz BW | Logic Pro LSB | ADP LSB | R·C at 10 µF |
|---|---|---|---|---|---|---|---|---|
| 0 (opt.) | 100 mΩ | 300 mA | 48 mV | 72.8 µA | 3.79 µA | 366 µA | 45.8 µA | 1 µs |
| 1 | 1 Ω | 30 mA | 31.8 mV | 7.28 µA | 379 nA | 36.6 µA | 4.58 µA | 10 µs |
| 2 | 10 Ω | 3 mA | 37.5 mV | 729 nA | 37.9 nA | 3.66 µA | 458 nA | 100 µs |
| 3 | 100 Ω | 300 µA | 30.8 mV | 73.5 nA | 3.82 nA | 366 nA | 45.8 nA | 1 ms |
| 4 | 1 kΩ | 30 µA | 30.1 mV | 7.91 nA | 411 pA | 36.6 nA | 4.58 nA | 10 ms |
| 5 | 10 kΩ | 3 µA | 30 mV | 1.22 nA | 63.6 pA | 3.66 nA | 458 pA | 100 ms |
| 6 | 100 kΩ | 300 nA | 30 mV | 333 pA | 17.3 pA | 366 pA | 45.8 pA | 1 s |

- **With a Logic Pro the ADC dominates.** A range's useful bottom (8 %, where it steps down) is ~66 codes, i.e.
  1.5 % per code. Averaging improves on that, because the analog noise dithers. With an ADP the analog noise
  dominates. The ADP's span is assumed here to be 10 V, so check your model's input ranges.
- **Leakage into the 300 nA range** (bypasses or adds to the shunt current): INA821 bias 0.15 nA typ / 0.5 nA max;
  two TMUX1108s 0.003 nA typ / 0.75 nA max each over temperature; the two off P-FETs and the clamp diodes at
  ≤ 30 mV, typically tens of pA. That's ~0.2 nA typical, mostly static, so the open-circuit zero calibration removes it.
  Worst case uncalibrated ~1.5 nA (0.5 % of full scale).
- **Offset**: INA821 ≤ 35 µV + 400 µV/G = 75 µV referred to input (0.25 % of full scale) before calibration;
  ~1 µV/°C afterwards.
- **Gain**: 0.1 % shunts and 0.1 % gain resistors put the uncalibrated error at ~0.5 %. After a gain calibration
  per range, the remaining limits are the reference meter and the shunts' 25 ppm/°C. The analyzer's own gain error
  is part of the chain, so calibrate with the instrument you will measure with.

## Power

```
USB-C 5 V ─┬─ ME6211C33 ───────────────────── RP2040, flash, comparators, LVC logic
           └─ MT3608 boost ─┬─ +9 V ─ 47 Ω/10 µF ─────────── INA821 V+
                            ├─ +9 V ─ LP2985-5.0 ─ +5.0 V_A: OPA365s, TMUX1108s, VREF divider
                            └─ SW node ─ BAT54S charge pump ─ ≈ −7.5 V ─ 47 Ω/10 µF ─ INA821 V−
```

Three regulators and an inductor in total, all SOT-23 size. The INA821 draws ~0.6 mA from each rail, so the charge
pump off the boost switch node is plenty. The MT3608 switches at ~1.2 MHz, above the 370 kHz signal band, and the
RC filters, the INA's supply rejection and the output pole take care of it. The board's ground is the DUT's
ground and the analyzer's ground (high-side sensing), so DUT, probe and analyzer can share a USB host.

## Connections

**DUT side:** two JST-PH 2-pin sockets: one for the LiPo or a bench supply lead, one for a short PH-to-PH lead
to the DUT. A PTC (0.5 A hold) sits before the Kelvin point, so it adds burden (5–20 mV at 30 mA; its resistance is 0.15–0.7 Ω) but not error.

**Analyzer side:** 2×6 0.1" SMD header, every signal next to a ground pin. Outputs go through 33 Ω (logic) or 200 Ω
(analog) series resistors.

| Signal | Logic Pro 8/16 | ADP3450 / ADP3250 / ADP2230 |
|---|---|---|
| `I_OUT` | Ch 0, analog | Scope 1 |
| `V_DUT` | Ch 1, analog | Scope 2 |
| `RANGE0..2` | Ch 2–4, digital | DIO 0–2 |
| `VALID` | Ch 5, digital | DIO 3 |
| `OVL` (top range above full scale) / `TRIG` (settable: range ≥ k) | Ch 6, digital | DIO 4 |
| free for DUT GPIO / UART | Ch 7 and up | DIO 5 and up |

Logic Pro: analog at ≥ 1.5625 MS/s, digital at ≥ 12.5 MS/s, digital threshold 1.8 V or 3.3 V. Each Logic Pro channel
records analog and digital on the same pin, so the channels above are each used for one or the other. ADP: run the
scope with the logic channels in mixed-signal mode and export.

## Software

```sh
python3 reconstruct.py capture.csv --estimate-c --plot --out trace.npz       # Logic Pro or WaveForms CSV
python3 reconstruct.py analog.csv --digital digital.csv \
        --col iout='I_OUT' --col r0='RANGE0' --cdut 22e-6 --cal cal.json     # Logic 2: separate digital export
```

It prints total charge and mean current. With a simulator ground-truth file next to the CSV it also prints the
errors. It writes `t, i_raw, i_dut, range` to `.npz`, and with `--plot` a PNG. Use the raw trace for charge
totals, which are exact. Use the corrected trace for what the waveform looks like.

Calibration file:

```json
{"ranges": {"1": {"zero": 0.5003, "gain": 133.21}, "5": {"zero": 0.5011, "gain": 1.3338e6}}}
```

`zero` is volts at `I_OUT` with no current. `gain` is volts per amp. Missing ranges use the ideal values (0.5 V,
4 V / full scale).

**Calibrating:**

1. Disconnect the DUT. `lock k` for each range, record the mean `I_OUT`: that's `zero`. It includes offsets and
   leakage.
2. For each range, load the output to ~70 % of full scale (a resistor to ground) with a 6½-digit DMM in series as
   the reference. Then `gain = (V − zero) / I_dmm`.
3. Repeat for each analyzer you use, because its gain error is in the chain. It's worth checking the analog
   versus digital timing too: step a load and confirm the range bits change inside the `VALID` gap.

## Layout

- Star the V_IN Kelvin point. Run each sense trace from its shunt pad (4-terminal shunts for ranges 0–1) straight
  to the mux. Route INA+ / INA− as a pair.
- Give the 100 kΩ shunt, its sense node and the mux input a **guard ring** driven at V_IN through 1 kΩ. Keep
  solder mask over them and clean off the flux. Surface leakage of 1 GΩ alone would be 4 nA.
- Keep the gate and address traces away from the sense nodes, and the MT3608 and its inductor at the USB end,
  with their own ground return to the connector.
- No capacitors on DUT_OUT beyond what the parts already have (~200 pF).

## Simulation

[`sim_autorange.py`](sim_autorange.py) is a time-domain model. It covers the bank, the FET switching delays, the
clamp diodes, the DUT capacitance, the INA bandwidth, slew rate and rails, stage 2, the comparators, the JUMP latch,
the firmware loop above, noise and ADC quantisation. It writes a capture in the analyzer CSV layout, which is how
`reconstruct.py` was tested.

```sh
python3 sim_autorange.py                        # 10 µF DUT, Logic Pro ADC  -> sim_out/capture.csv + png
python3 sim_autorange.py --cdut 1e-6 --adc adp  # small capacitor: the JUMP path fires
python3 sim_autorange.py --cset 1e-6            # firmware told the wrong C: still no oscillation
python3 reconstruct.py sim_out/capture.csv --estimate-c --plot
python3 budget.py                               # the noise table above
```

What it showed that changed the design:

- **Down-steps cascading through the DUT capacitor** → the R·C-aware hold.
- **Interpolating current across the blanking gap** makes a false spike, because the current jumps 10× at a range
  change. The bank voltage is what's continuous → `reconstruct.py` bridges on V_bank.
- **One narrow correction filter** smeared a 30 mA burst into the µA sleep next to it → it filters each same-range
  segment separately.

What it doesn't model: gate-charge injection (expect a sub-µs glitch inside the blanking), PCB leakage, comparator
offsets (±6.5 mV max on the 8 % threshold → 8 ± 1.3 %), the analyzer's own front-end noise, and thermal effects.

## Limits and options

- **brim's own Wi-Fi bursts exceed 30 mA.** [`docs/design.md`](../../docs/design.md) puts ESP32-S3 TX peaks at
  ~350 mA. In the 30 mA range those read as `OVL` (clipped) while the 1 Ω shunt and the clamp diodes carry them.
  The 1 Ω part is a 1206 (0.25 W): 350 mA gives 0.12 W and ~0.35 V of burden. That's survivable, but not a measurement.
  To measure them, fit **range 0** (0.1 Ω and an AO3401A; the firmware picks it up from a setting). It reads to ~330 mA,
  just short of the datasheet peak. For more headroom, raise range 0's shunt to 0.068 Ω and accept a 15× step
  below it, with the down threshold for that one step done in firmware from the RP2040's ADC.
- **Source mode** (the probe supplies the DUT and regulates the voltage after the shunt) would keep the DUT node
  stiff and remove most of the R·C effect in the low ranges. It needs a power op-amp stage and loop compensation
  that copes with an unknown C_DUT. It's left for a revision B.
- **Live display:** Logic 2 extensions can't combine analog and digital channels, so the merged trace is a
  post-processing step. Logic 2's Python automation API can capture and export in one script. WaveForms may be able
  to do it live with custom math over scope and logic channels; that hasn't been tried.

## Building it at JLCPCB

**Board:** 4 layers (signal / solid ground / power / signal), 1.6 mm, about **32 × 48 mm**. Every part is SMD and on
the top side, so it fits JLC's single-side assembly. The smallest packages are the RP2040's QFN-56 and 0402
passives; the precision shunts and gain resistors are 0603. HASL is fine, though ENIG makes the guard ring and
the QFN pads easier to inspect.

```
 ┌─────────────────────────────── 48 mm ───────────────────────────────┐
 │ USB-C  MT3608 + L1    LDOs   │  RP2040   flash  crystal  BOOTSEL    │  32 mm
 │        charge pump           │                                      │
 │──────────────────────────────┴──────────────────────────────────────│
 │ J2 IN  PTC TVS  shunts + 2× TMUX1108   INA821   OPA2365   comparators │ J4
 │ J3 OUT  Q0 Q1   (guard ring on 100 kΩ)                    latch, logic│ analyzer
 └──────────────────────────────────────────────────────────────────────┘
```

The analog half sits over unbroken ground on the DUT/analyzer side, away from the boost converter.

**Parts:** [`bom_jlc.csv`](bom_jlc.csv), in JLC's BOM upload columns (Comment, Designator, Footprint, LCSC Part #)
plus Status and Note. About 25 ICs and transistors and 60 passives. The **chip count against the first draft**:

| Removed | Replaced by |
|---|---|
| TPS65131 + TPS7A4901 + TPS7A3001 + LP2985 (four rails) | MT3608 boost + 2-diode charge pump + one LP2985 |
| 4× UCC27524 gate drivers, +8.5 V rail | one 74LVC2G04 powered from V_IN |
| 5 small N-FETs for the low ranges | a second TMUX1108 |
| 74LVC244 output buffer | a 33 Ω resistor array |
| 2× BAV199 | 2× BAS116 (single diodes, which can actually be wired antiparallel) |

**Status column:** basic or extended, and JLC's stock on 2026-12-12. Each line was matched by the manufacturer's
part number in JLC's parts library. The board uses 36 extended part types, and JLC charges a setup fee per
extended type per order (about $3 each at the time of writing), so expect roughly $100 of fees on top of the parts.
Points to know:

- **INA821:** use **INA821IDR, C2060822** (SOIC-8, 361 in stock). C1347371 is the same chip listed separately with
  0 stock. If stock runs out, the MSOP-8 INA821IDGKR (C2870200, 2823 in stock) is the backup, but it needs the MSOP
  footprint. INA828 fits the SOIC footprint but is slower (640 kHz, 1.2 V/µs, ~1.5 µs per up-step instead of 0.8 µs).
- **TMUX1108PWR (C1021800):** 8121 in stock. Don't swap in a generic 74HC4051: its leakage is ~100× higher.
- **JST PH connectors:** JLC doesn't stock genuine JST, so J2/J3 are XYECONN PH-compatible parts (C54582899, 3131
  in stock).
- **Shunts:** ranges 2–6 are Yageo 0.1 % 25 ppm thin film, all well stocked. The 1 Ω range-1 shunt is a 1 % thick
  film basic part (200 ppm/°C). The gain calibration removes its tolerance, but a ±10 °C swing still moves range 1
  by ±0.2 %. A 0.1 % 1206 thin-film part would remove that if it matters. Optional range 0 uses a Vishay WSL2512
  (75 ppm/°C).
- **Stock moves.** Recheck the INA821 and the connectors before ordering: they're the thinnest stock in the list.

**Not done yet:** schematic capture and PCB layout. This container has no
KiCad, so the schematic needs a machine that has it.
