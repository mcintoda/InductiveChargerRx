#!/usr/bin/env python3
"""Time-domain model of the autoranging current front end (see README.md).

Models the parallel shunt bank with make-before-break MOSFET switches, the
antiparallel clamp diodes, the DUT's own decoupling capacitance, the INA821 and
OPA365 gain stages (bandwidth, slew, rails), the four comparators, the JUMP
latch and the RP2040 ranging loop. Writes a capture in the same layout as a
Saleae Logic 2 / WaveForms CSV export so reconstruct.py can be tested on it,
plus a plot.

    python3 sim_autorange.py                     # default scenario, 10 uF DUT
    python3 sim_autorange.py --cdut 22e-6 --adc adp

Only numpy and matplotlib are needed.
"""
import argparse
import math
import os

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- hardware
# code: (shunt ohms, full-scale amps, FET Rds_on ohms)
RANGES = [
    (0.1,   0.300,  0.060),   # 0  optional HI range, AO3401A P-FET (DNP by default)
    (1.0,   0.030,  0.060),   # 1  AO3401A P-FET
    (10.0,  3e-3,   2.5),     # 2  current mux (TMUX1108) channel
    (100.0, 300e-6, 2.5),     # 3  current mux
    (1e3,   30e-6,  2.5),     # 4  current mux
    (1e4,   3e-6,   2.5),     # 5  current mux
    (1e5,   300e-9, 2.5),     # 6  current mux
]
FET_RANGES = (0, 1)       # switched by P-FETs; the rest by the current mux
VFS_SHUNT = 0.030          # shunt voltage at full scale
G1, G2 = 10.0, 4.0 / (10.0 * VFS_SHUNT)   # INA821 gain, OPA365 gain (13.33)
VREF = 0.500               # output at zero current
VOUT_FS = 4.0              # output span for full scale (0.5 V -> 4.5 V)
INA_RAILS = (-2.5 + 0.15, 7.0 - 0.15)
OUT_RAILS = (0.01, 4.99)
INA_TAU = 1 / (2 * math.pi * 970e3)       # INA821 G=10 bandwidth
INA_SLEW = 2.0e6                          # V/s
OUT_TAU = 1 / (2 * math.pi * 400e3)       # output RC / anti-alias pole
DIODE_IS, DIODE_NVT = 3e-12, 1.9 * 0.02585   # BAV199/BAS116-class pair

# comparator thresholds (volts at the node they watch)
TH_UP = VREF + 0.90 * VOUT_FS     # stage-2 output
TH_DN = VREF + 0.08 * VOUT_FS     # stage-2 output
TH_NEG = VREF - 0.10 * VOUT_FS    # stage-2 output
TH_JUMP = VREF + 3.0 * G1 * VFS_SHUNT     # INA output, 3x full scale

# ranging firmware timing
LOOP = 100e-9          # core-1 polling loop period
T_COMP = 40e-9         # TLV3202 propagation delay (in front of the firmware or the latch)
T_FET = 30e-9          # GPIO -> 74LVC2G04 -> P-FET, or GPIO -> mux address, switching delay
T_BBM = 10e-9          # current mux break-before-make gap (DUT fed by its capacitor / clamps)
T_MAKE = 100e-9        # overlap before the old FET turns off
T_LOCK_UP = 600e-9     # ignore UP this long after an up-step (INA settling)
T_BLANK_UP = 1.5e-6    # VALID low after an up-step
T_BLANK_DN = 4.0e-6    # VALID low after a down-step
T_HOLD = 20e-6         # minimum time DN must be continuously true to step down
K_SETTLE = 3.0         # ...and at least K_SETTLE * R_range * C_SET (DUT cap settling)


def switch_seq(t, old, new):
    """Hardware actions for a range change decided at time t.

    Both muxes share the address lines, so 'mux' moves the sense point and the
    current path together. Mux-to-mux changes break before they make (T_BBM);
    any change involving a P-FET range overlaps by T_MAKE.
    """
    if old not in FET_RANGES and new not in FET_RANGES:
        return [(t + T_FET, "off", old), (t + T_FET + T_BBM, "on", new), (t + T_FET, "mux", new)]
    if new in FET_RANGES:                       # turn the FET on first, then move the mux
        return [(t + T_FET, "on", new), (t + T_FET + T_MAKE, "mux", new), (t + T_FET + T_MAKE, "off", old)]
    return [(t + T_FET, "on", new), (t + T_FET, "mux", new), (t + T_FET + T_MAKE, "off", old)]


def hold_time(code, c_set):
    return max(T_HOLD, K_SETTLE * RANGES[code][0] * c_set)

KT4 = 4 * 1.380649e-23 * 298.0


def noise_density(code):
    """Input-referred voltage noise density across the selected shunt, V/rtHz."""
    r = RANGES[code][0]
    e_ina = math.hypot(7e-9, 65e-9 / G1)
    return math.sqrt(e_ina ** 2 + KT4 * r + (130e-15 * r) ** 2)


# ---------------------------------------------------------------- DUT load
def dut_current(t):
    """A sleep / wake / sleep profile with peaks at the 30 mA limit."""
    if 20e-3 <= t < 23e-3:                      # radio-ish burst
        i = 12e-3
        if ((t - 20e-3) % 500e-6) < 100e-6:
            i = 29e-3
        return i
    if 23e-3 <= t < 25e-3:                      # sensor read
        return 250e-6
    if 25e-3 <= t < 25.2e-3:                    # short 40 uA blip
        return 40e-6
    if t >= 150e-3:
        return 2.1e-6                           # 0.1 uA step
    return 2.0e-6


EDGES = [20e-3, 23e-3, 25e-3, 25.2e-3, 150e-3] + [20e-3 + k * 500e-6 + d for k in range(6) for d in (0, 100e-6)]


# ---------------------------------------------------------------- simulator
def simulate(t_end, cdut, vin, hi_fitted, fs_out, adc, c_set=None, seed=1):
    c_set = cdut if c_set is None else c_set
    rng = np.random.default_rng(seed)
    top = 0 if hi_fitted else 1
    bottom = len(RANGES) - 1

    # start settled in the range the sleep current belongs to
    code = 5
    i0 = dut_current(0.0)
    r, _, rds = RANGES[code]
    vdut = vin - i0 * (r + rds)
    gate = [False] * len(RANGES)
    gate[code] = True
    mux = code
    v_sh0 = i0 * r
    ina = VREF + G1 * v_sh0
    out = VREF + G1 * G2 * v_sh0

    # firmware state
    pending = []            # (time, action, arg)
    busy_until = 0.0
    lock_up_until = 0.0
    valid_until = 0.0
    dn_since = None
    jump_latch = False
    latch_at = None
    next_loop = 0.0
    last_event = -1.0
    events = []

    n_out = int(t_end * fs_out)
    rec = {k: np.zeros(n_out) for k in ("t", "iout", "vdut", "valid", "itrue", "ibank")}
    rec["range"] = np.zeros(n_out, dtype=int)
    k_out = 0
    fine = []               # detailed log around the first burst
    t = 0.0
    edges = sorted(EDGES)

    while t < t_end:
        near_edge = any(-5e-6 < t - e < 60e-6 for e in edges)
        dt = 10e-9 if (t - last_event < 60e-6 or near_edge or pending) else 1e-6

        # ---- analog: bank currents
        vbank = vin - vdut
        i_br = [0.0] * len(RANGES)
        for c, on in enumerate(gate):
            if on or (c == 1 and jump_latch):
                rr, _, rd = RANGES[c]
                i_br[c] = vbank / (rr + rd)
        x = max(min(vbank / DIODE_NVT, 60), -60)
        i_diode = DIODE_IS * (math.exp(x) - math.exp(-x))
        g_diode = DIODE_IS / DIODE_NVT * (math.exp(x) + math.exp(-x))
        i_dut = dut_current(t)
        i_bank = sum(i_br) + i_diode
        # exact step of the (linearised) RC node: stable for any dt, even when
        # R*C is far below the coarse 1 us step
        g = sum(i_br) / vbank if vbank != 0 else sum(
            1 / (RANGES[c][0] + RANGES[c][2]) for c, on in enumerate(gate) if on or (c == 1 and jump_latch))
        gt = g + g_diode
        vb_inf = (i_dut - i_diode + g_diode * vbank) / gt
        vbank += (vb_inf - vbank) * (1 - math.exp(-gt * dt / cdut))
        vdut = vin - vbank

        # ---- amplifiers
        v_sh = i_br[mux] * RANGES[mux][0]
        v_sh += rng.normal() * noise_density(mux) / math.sqrt(2 * dt)
        tgt = min(max(VREF + G1 * v_sh, INA_RAILS[0]), INA_RAILS[1])
        step = (tgt - ina) * (1 - math.exp(-dt / INA_TAU))
        step = max(min(step, INA_SLEW * dt), -INA_SLEW * dt)
        ina += step
        tgt2 = min(max(VREF + G2 * (ina - VREF), OUT_RAILS[0]), OUT_RAILS[1])
        out += (tgt2 - out) * (1 - math.exp(-dt / OUT_TAU))

        # ---- comparators + JUMP latch (hardware, no firmware latency)
        c_up, c_dn, c_neg, c_jump = out > TH_UP, out < TH_DN, out < TH_NEG, ina > TH_JUMP
        if c_jump and not jump_latch and latch_at is None and not gate[1]:
            latch_at = t + T_COMP + T_FET + 10e-9   # comparator -> flip-flop -> OR -> inverter -> FET
        if latch_at is not None and t >= latch_at:
            jump_latch, latch_at = True, None
            last_event = t

        # ---- delayed hardware actions
        keep = []
        for (ta, act, arg) in pending:
            if ta <= t:
                if act == "on":
                    gate[arg] = True
                elif act == "off":
                    gate[arg] = False
                elif act == "mux":
                    mux = arg
                elif act == "unlatch":
                    jump_latch = False
                last_event = t
            else:
                keep.append((ta, act, arg))
        pending = keep

        # ---- firmware loop (core 1)
        if t >= next_loop:
            next_loop = t + LOOP
            if t >= busy_until:
                if jump_latch and code != 1:
                    old = code
                    code = 1
                    pending += [(t + T_FET, "on", 1), (t + T_FET, "mux", 1)]
                    pending += [(t + T_FET + T_MAKE, "off", c) for c in range(len(RANGES)) if c != 1]
                    pending.append((t + T_FET + T_MAKE, "unlatch", None))
                    busy_until = t + T_FET + T_MAKE + 20e-9
                    lock_up_until = t + T_LOCK_UP + T_FET
                    valid_until = t + T_BLANK_UP
                    dn_since = None
                    events.append((t, old, code, "jump"))
                elif (c_up or c_neg) and code > top and t >= lock_up_until:
                    old, code = code, code - 1
                    pending += switch_seq(t + T_COMP, old, code)
                    busy_until = t + T_FET + T_MAKE + 20e-9
                    lock_up_until = t + T_LOCK_UP + T_FET + T_MAKE
                    valid_until = t + T_BLANK_UP
                    dn_since = None
                    events.append((t, old, code, "up"))
                elif c_dn and code < bottom and t >= valid_until:
                    if dn_since is None:
                        dn_since = t
                    elif t - dn_since >= hold_time(code, c_set):
                        old, code = code, code + 1
                        pending += switch_seq(t + T_COMP, old, code)
                        busy_until = t + T_FET + T_MAKE + 20e-9
                        lock_up_until = t + T_BLANK_DN
                        valid_until = t + T_BLANK_DN
                        dn_since = None
                        events.append((t, old, code, "down"))
                elif not c_dn:
                    dn_since = None
        if 19.99e-3 <= t <= 20.25e-3 or 25.0e-3 <= t <= 26.5e-3:
            fine.append((t, i_dut, i_bank, out, mux, vbank))

        t += dt
        while k_out < n_out and k_out / fs_out <= t:
            rec["t"][k_out] = k_out / fs_out
            rec["iout"][k_out] = out
            rec["vdut"][k_out] = vdut
            rec["valid"][k_out] = 1 if t >= valid_until else 0
            rec["range"][k_out] = mux
            rec["itrue"][k_out] = i_dut
            rec["ibank"][k_out] = i_bank
            k_out += 1

    # ---- scope model: quantisation and a little input noise
    if adc == "saleae":      # Logic Pro: +/-10 V, 12 bit
        lsb = 20.0 / 4096
    else:                    # Analog Discovery Pro: 14 bit, assume a 10 V span
        lsb = 10.0 / 16384
    q = lambda v: np.round((v + rng.normal(0, 0.5 * lsb, v.size)) / lsb) * lsb
    rec["iout_adc"] = q(rec["iout"])
    rec["vdut_adc"] = q(rec["vdut"])
    return rec, events, np.array(fine)


def write_csv(path, rec):
    rng_bits = rec["range"]
    cols = [rec["t"], rec["iout_adc"], rec["vdut_adc"],
            rng_bits & 1, (rng_bits >> 1) & 1, (rng_bits >> 2) & 1, rec["valid"]]
    hdr = "Time [s],I_OUT,V_DUT,RANGE0,RANGE1,RANGE2,VALID"
    np.savetxt(path, np.column_stack(cols), delimiter=",", header=hdr, comments="",
               fmt=["%.9f", "%.5f", "%.5f", "%d", "%d", "%d", "%d"])
    np.save(path.replace(".csv", "_truth.npy"), np.column_stack([rec["t"], rec["itrue"], rec["ibank"]]))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cdut", type=float, default=10e-6, help="DUT decoupling capacitance, F")
    ap.add_argument("--vin", type=float, default=3.8)
    ap.add_argument("--t-end", type=float, default=0.30)
    ap.add_argument("--fs", type=float, default=1e6, help="export sample rate")
    ap.add_argument("--cset", type=float, default=None,
                    help="DUT capacitance the firmware is told (default: = --cdut)")
    ap.add_argument("--adc", choices=("saleae", "adp"), default="saleae")
    ap.add_argument("--hi", action="store_true", help="fit the optional 300 mA range")
    ap.add_argument("--out", default=os.path.join(HERE, "sim_out"))
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    rec, events, fine = simulate(a.t_end, a.cdut, a.vin, a.hi, a.fs, a.adc, a.cset)
    csv = os.path.join(a.out, "capture.csv")
    write_csv(csv, rec)

    print("range events (first 30):")
    for (t, o, n, kind) in events[:30]:
        print(f"  {t*1e3:9.4f} ms  {kind:4s}  {o} -> {n}")
    burden = max((a.vin - rec["vdut"]).max(), fine[:, 5].max())
    print(f"peak burden during range changes {burden*1e3:.1f} mV "
          f"(steady at 30 mA: {0.03*(1+0.03)*1e3:.1f} mV)")
    print(f"wrote {csv}")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(3, 1, figsize=(10, 9))
    ft = fine[:, 0] * 1e3
    m = ft < 20.3
    ax[0].semilogy(ft[m], np.abs(fine[m, 1]) + 1e-9, label="DUT current (true)", color="#888")
    ax[0].semilogy(ft[m], np.abs(fine[m, 2]) + 1e-9, label="current through the shunt bank", color="#1f77b4")
    ax2 = ax[0].twinx()
    ax2.step(ft[m], fine[m, 4], where="post", color="#d62728", label="range code")
    ax2.set_ylabel("range code"); ax2.set_ylim(-0.5, 6.5)
    ax[0].set_title(f"Wake-up step 2 uA -> 29 mA, C_DUT = {a.cdut*1e6:.0f} uF: 5 up-steps")
    ax[0].set_xlabel("ms"); ax[0].set_ylabel("A"); ax[0].legend(loc="center right")
    m = ft > 24.9
    ax[1].semilogy(ft[m], np.abs(fine[m, 1]) + 1e-9, color="#888", label="DUT current (true)")
    ax[1].semilogy(ft[m], np.abs(fine[m, 2]) + 1e-9, color="#1f77b4", label="shunt bank current")
    ax3 = ax[1].twinx(); ax3.step(ft[m], fine[m, 4], where="post", color="#d62728"); ax3.set_ylim(-0.5, 6.5)
    ax[1].set_title("Back to sleep: each down-step waits max(20 us, 3 R C)"); ax[1].set_xlabel("ms"); ax[1].legend()
    ax[2].plot(rec["t"] * 1e3, rec["iout_adc"], lw=0.5)
    ax[2].set_title("I_OUT as the scope records it"); ax[2].set_xlabel("ms"); ax[2].set_ylabel("V")
    fig.tight_layout()
    png = os.path.join(a.out, "sim_autorange.png")
    fig.savefig(png, dpi=110)
    print(f"wrote {png}")


if __name__ == "__main__":
    main()
