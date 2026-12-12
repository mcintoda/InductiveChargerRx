#!/usr/bin/env python3
"""Turn a capture from the autoranging front end into one current trace.

Input: a CSV exported from Saleae Logic 2 or Digilent WaveForms with columns
for I_OUT (analog), V_DUT (analog, optional), RANGE0..2 and VALID (digital).
Column names are configurable; the defaults match sim_autorange.py.

    python3 reconstruct.py capture.csv                      # raw current
    python3 reconstruct.py capture.csv --cdut 10e-6         # + C dV/dt correction
    python3 reconstruct.py capture.csv --estimate-c         # find C_DUT first
    python3 reconstruct.py capture.csv --cal cal.json --out trace.npz --plot

Logic 2 exports digital channels as change-only rows in a separate file; resample
them onto the analog time base first (--digital digital.csv does this).

What it does, per sample:
  1. range code k = RANGE2..0, the mux address the board was measuring with;
  2. I = (V_out - zero_k) / gain_k   (ideal: zero 0.5 V, gain 4 V / I_FS[k]);
  3. samples with VALID low (1.5 to 4 us after each range change) are bridged
     with a straight line on the bank voltage I * (R_k + Rds_k), which the DUT
     capacitor keeps continuous, and divided by the new range's resistance;
  4. with --cdut, I_DUT = LP(I) + C * d/dt LP(V_bank), V_bank = I * (R_k + Rds_k):
     the current the DUT drew from its own decoupling capacitor, which the shunt
     never saw. LP is a zero-phase single-pole filter at --fc.
"""
import argparse
import json
import os

import numpy as np

# code: (shunt ohms, full-scale amps, FET Rds_on ohms); same table as the board
RANGES = [(0.1, 0.300, 0.03), (1.0, 0.030, 0.03), (10.0, 3e-3, 0.03), (100.0, 300e-6, 3.0),
          (1e3, 30e-6, 3.0), (1e4, 3e-6, 3.0), (1e5, 300e-9, 3.0)]
VREF, VOUT_FS = 0.5, 4.0
# bandwidth of the C dV/dt-corrected trace in each range, Hz. The derivative
# amplifies noise as fc^1.5, so the sensitive ranges get narrower filters. Each is
# still far faster than the R*C time constant it replaces (10 kOhm x 10 uF = 0.1 s).
FC_DEFAULT = [100e3, 100e3, 20e3, 5e3, 1e3, 200.0, 50.0]


def load(path, cols, digital=None):
    with open(path) as f:
        hdr = [h.strip() for h in f.readline().split(",")]
    data = np.loadtxt(path, delimiter=",", skiprows=1)
    get = lambda name: data[:, hdr.index(name)] if name in hdr else None
    d = {k: get(v) for k, v in cols.items()}
    if digital:                                  # change-only digital export
        with open(digital) as f:
            dh = [h.strip() for h in f.readline().split(",")]
        dd = np.loadtxt(digital, delimiter=",", skiprows=1, ndmin=2)
        idx = np.clip(np.searchsorted(dd[:, 0], d["t"], side="right") - 1, 0, len(dd) - 1)
        for k in ("r0", "r1", "r2", "valid"):
            if cols[k] in dh:
                d[k] = dd[idx, dh.index(cols[k])]
    return d


def lp_zero_phase(x, fs, fc):
    """Forward-backward single-pole low-pass (no phase shift, -6 dB at fc)."""
    a = np.exp(-2 * np.pi * fc / fs)
    def one(v):
        y = np.empty_like(v)
        acc = v[0]
        for i in range(v.size):          # plain loop: clear, and fast enough up to ~10 M samples
            acc = a * acc + (1 - a) * v[i]
            y[i] = acc
        return y
    try:                                  # use scipy when present: same filter, much faster
        from scipy.signal import lfilter
        f = lambda v: lfilter([1 - a], [1, -a], v, zi=[a * v[0]])[0]
    except ImportError:
        f = one
    return f(f(x)[::-1])[::-1]


def current(d, cal=None):
    code = (d["r0"].astype(int) | (d["r1"].astype(int) << 1) | (d["r2"].astype(int) << 2))
    code = np.clip(code, 0, len(RANGES) - 1)
    zero = np.full(len(RANGES), VREF)
    gain = np.array([VOUT_FS / r[1] for r in RANGES])      # V per A
    if cal:
        for k, v in cal.get("ranges", {}).items():
            zero[int(k)] = v.get("zero", zero[int(k)])
            gain[int(k)] = v.get("gain", gain[int(k)])
    i = (d["iout"] - zero[code]) / gain[code]
    ok = d["valid"] > 0.5 if d.get("valid") is not None else np.ones(i.size, bool)
    # also distrust the sample the range bits change on (analog/digital skew)
    edge = np.r_[False, code[1:] != code[:-1]]
    ok &= ~edge
    t = d["t"]
    # bridge the blanked samples on the bank voltage, which the DUT capacitor keeps
    # continuous through a range change; the current itself jumps with the shunt
    r_tot = np.array([r[0] + r[2] for r in RANGES])[code]
    vb = np.interp(t, t[ok], (i * r_tot)[ok])
    i_f = np.where(ok, i, vb / r_tot)
    return i_f, code, ok, r_tot


def deembed(t, i, r_tot, cdut, fc, code=None):
    """I_DUT = LP(I) + C dV_bank/dt, filtered one same-range segment at a time.

    fc is one frequency, or one per range code. Filtering each segment on its own
    keeps a 30 mA burst from leaking into the microamp sleep beside it through a
    narrow filter's tails.
    """
    fs = 1.0 / np.median(np.diff(t))
    if code is None:
        code = np.zeros(i.size, int)
    fcs = np.atleast_1d(fc)
    vbank = i * r_tot
    out = np.empty_like(i)
    cuts = np.r_[0, np.where(code[1:] != code[:-1])[0] + 1, i.size]
    for a, b in zip(cuts[:-1], cuts[1:]):
        f = min(fcs[code[a]] if fcs.size > 1 else fcs[0], 0.4 * fs)
        if b - a < 3:
            out[a:b] = i[a:b]
            continue
        il = lp_zero_phase(i[a:b], fs, f)
        vl = lp_zero_phase(vbank[a:b], fs, f)
        out[a:b] = il + cdut * np.gradient(vl, t[a:b])
    return out


def estimate_c(t, i, r_tot, code, fc, win=20e-3):
    """Find the C that makes the current flattest just after down-steps.

    After a down-step the DUT current is usually steady while the shunt current
    creeps toward it with tau = R*C; the right C removes the creep. Each window
    gets its own best C; windows the correction does not flatten at least 10x
    (the load changed, or the current is too far down in that range to resolve)
    are dropped, and the median of the rest is returned.
    """
    downs = np.where(np.r_[False, code[1:] > code[:-1]])[0]
    masks = []
    for k, j in enumerate(downs):
        stop = downs[k + 1] if k + 1 < downs.size else t.size
        f = fc[code[j]] if np.size(fc) > 1 else np.atleast_1d(fc)[0]
        skip = max(50e-6, 5 / (2 * np.pi * f))      # past the filter's start-up edge
        sel = (t > t[j] + skip) & (t < min(t[stop - 1], t[j] + skip + win))
        if sel.sum() > 100:
            masks.append(sel)
    grid = np.r_[0.0, np.logspace(-8, -3, 101)]
    cost = np.array([[np.var(ie[m]) / max(np.mean(ie[m]) ** 2, 1e-30) for m in masks]
                     for ie in (deembed(t, i, r_tot, c, fc, code) for c in grid)])
    picks = [grid[np.argmin(cost[:, w])] for w in range(len(masks))
             if cost[0, w] > 10 * cost[:, w].min()]
    if not picks:
        raise SystemExit("no clean settling window after a down-step: measure C_DUT and pass --cdut")
    return float(np.median(picks))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("--digital", help="separate change-only digital CSV (Logic 2)")
    ap.add_argument("--cal", help="per-range calibration JSON")
    ap.add_argument("--cdut", type=float, help="DUT capacitance for the C dV/dt correction, F")
    ap.add_argument("--estimate-c", action="store_true")
    ap.add_argument("--fc", type=float, help="one bandwidth for the corrected trace, Hz "
                    "(default: per range, %s)" % FC_DEFAULT)
    ap.add_argument("--col", action="append", default=[],
                    help="column mapping, e.g. --col iout='Channel 0' (keys: t iout vdut r0 r1 r2 valid)")
    ap.add_argument("--out", help="write t, i_raw, i_dut, range to this .npz")
    ap.add_argument("--plot", action="store_true")
    a = ap.parse_args()

    cols = dict(t="Time [s]", iout="I_OUT", vdut="V_DUT", r0="RANGE0", r1="RANGE1", r2="RANGE2", valid="VALID")
    for kv in a.col:
        k, v = kv.split("=", 1)
        cols[k] = v
    d = load(a.csv, cols, a.digital)
    cal = json.load(open(a.cal)) if a.cal else None
    t = d["t"]
    i, code, ok, r_tot = current(d, cal)

    fc = np.array([a.fc]) if a.fc else np.array(FC_DEFAULT)
    cdut = a.cdut
    if a.estimate_c:
        cdut = estimate_c(t, i, r_tot, code, fc)
        print(f"estimated C_DUT = {cdut*1e6:.2f} uF")
    i_dut = deembed(t, i, r_tot, cdut, fc, code) if cdut else None

    dur = t[-1] - t[0]
    q_raw = np.trapezoid(i, t)
    print(f"{t.size} samples, {dur*1e3:.1f} ms, {np.count_nonzero(~ok)} blanked")
    print(f"charge (shunt)     {q_raw*1e6:12.4f} uC   mean {q_raw/dur*1e6:10.4f} uA")
    if i_dut is not None:
        q = np.trapezoid(i_dut, t)
        print(f"charge (corrected) {q*1e6:12.4f} uC   mean {q/dur*1e6:10.4f} uA")
    truth = a.csv.replace(".csv", "_truth.npy")
    if os.path.exists(truth):                    # simulator ground truth
        tr = np.load(truth)
        q_true = np.trapezoid(tr[:, 1], tr[:, 0])
        print(f"charge (true DUT)  {q_true*1e6:12.4f} uC   mean {q_true/dur*1e6:10.4f} uA")
        print(f"  shunt-only error {100*(q_raw-q_true)/q_true:+.3f} %"
              + (f", corrected error {100*(np.trapezoid(i_dut, t)-q_true)/q_true:+.3f} %" if i_dut is not None else ""))
        for t0, t1 in ((5e-3, 15e-3), (120e-3, 145e-3), (180e-3, 295e-3)):
            m = (t > t0) & (t < t1)
            if m.any():
                s = f"  {t0*1e3:5.0f}-{t1*1e3:3.0f} ms  true {np.mean(tr[m,1])*1e6:7.3f} uA  shunt {np.mean(i[m])*1e6:7.3f} uA"
                if i_dut is not None:
                    s += f"  corrected {np.mean(i_dut[m])*1e6:7.3f} uA (rms noise {np.std(i_dut[m]-np.mean(i_dut[m]))*1e9:.1f} nA)"
                print(s)
    if a.out:
        np.savez_compressed(a.out, t=t, i_raw=i, i_dut=i_dut if i_dut is not None else i, range=code)
        print(f"wrote {a.out}")
    if a.plot:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(2, 1, figsize=(10, 7))
        for axx, (t0, t1, title) in zip(ax, ((0, t[-1], "whole capture"), (19.9e-3, 30e-3, "burst and return to sleep"))):
            m = (t >= t0) & (t <= t1)
            if os.path.exists(truth):
                mt = (tr[:, 0] >= t0) & (tr[:, 0] <= t1)
                axx.semilogy(tr[mt, 0] * 1e3, np.abs(tr[mt, 1]) + 1e-10, color="#888", label="true DUT current", lw=2)
            axx.semilogy(t[m] * 1e3, np.abs(i[m]) + 1e-10, color="#1f77b4", lw=0.7, label="shunt current (raw)")
            if i_dut is not None:
                axx.semilogy(t[m] * 1e3, np.abs(i_dut[m]) + 1e-10, color="#d62728", lw=0.9,
                             label=f"corrected, C = {cdut*1e6:.1f} uF")
            axx.set_title(title); axx.set_xlabel("ms"); axx.set_ylabel("A"); axx.legend(loc="upper right")
            axx.set_ylim(1e-7, 0.1)
        fig.tight_layout()
        png = os.path.splitext(a.out or a.csv)[0] + "_reconstructed.png"
        fig.savefig(png, dpi=110)
        print(f"wrote {png}")


if __name__ == "__main__":
    main()
