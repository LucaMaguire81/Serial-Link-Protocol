#!/usr/bin/env python3
"""Aggregate results and produce report figures."""
import csv
import math
import os
import statistics

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
EFF = os.path.join(ROOT, "tests", "efficiency")
OUT = os.path.join(EFF, "out")
INPUT = os.path.join(EFF, "input.bin")
FILE_BYTES = os.path.getsize(INPUT)
FILE_BITS = FILE_BYTES * 8
NAME_LEN = len(INPUT)
TIMEOUT = 4.0
FLAG_OVERHEAD = 6
ACK_BYTES = 5

plt.rcParams.update({
    "font.size": 9,
    "axes.grid": True,
    "grid.alpha": 0.3,
    "figure.dpi": 160,
})


def read_rows():
    with open(os.path.join(EFF, "results.csv")) as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        for k in ("C", "prop_us", "L", "rep", "tx_iframes", "retx",
                  "tx_payload_octets", "rx_iframes", "rx_payload_octets", "ok"):
            r[k] = int(r[k])
        r["ber"] = float(r["ber"])
        r["T_s"] = float(r["T_s"])
        r["S"] = float(r["S"])
    return rows


def mean_sd(vals):
    if not vals:
        return float("nan"), float("nan")
    if len(vals) == 1:
        return vals[0], 0.0
    return statistics.mean(vals), statistics.pstdev(vals)


def aggregate(rows, exp, key):
    groups = {}
    for r in rows:
        if r["experiment"] != exp:
            continue
        groups.setdefault(r[key], []).append(r)
    out = []
    for x in sorted(groups):
        v = groups[x]
        good = [r["S"] for r in v if r["ok"] == 1]
        m, sd = mean_sd(good)
        out.append({
            "x": x,
            "S": m,
            "sd": sd,
            "n_ok": len(good),
            "n": len(v),
            "retx": statistics.mean([r["retx"] for r in v]),
        })
    return out


def app_packet_lengths(frag):
    start = 1 + 6 + 2 + NAME_LEN
    packets = [start]
    remaining = FILE_BYTES
    while remaining > 0:
        d = min(frag, remaining)
        packets.append(3 + d)
        remaining -= d
    packets.append(start)
    return packets


def model_s(C, prop_us, ber, frag):
    frames = [p + FLAG_OVERHEAD for p in app_packet_lengths(frag)]
    # SET, UA, DISC and UA supervision frames (5 bytes each).
    control_bytes = 4 * 5
    line_bytes = sum(f + ACK_BYTES for f in frames) + control_bytes
    extra_frames = 0.0
    for f in frames:
        if ber > 0:
            p_data = 1.0 - (1.0 - ber) ** (8 * f)
            p_ack = 1.0 - (1.0 - ber) ** (8 * ACK_BYTES)
            p = 1.0 - (1.0 - p_data) * (1.0 - p_ack)
            extra = p / (1.0 - p)
            extra_frames += extra
            line_bytes += extra * (f + ACK_BYTES)
    if max(frames) * 10.0 / C > TIMEOUT:
        return 0.0
    # The open and close exchanges add two supervision round trips.
    total_time = (10.0 * line_bytes / C
                  + 2.0 * (prop_us * 1e-6) * (len(frames) + extra_frames + 2.0))
    return FILE_BITS / (C * total_time)


def ideal_s(C, prop_us, ber, frag):
    frame_bytes = frag + 9
    Tf = 10.0 * frame_bytes / C
    a = (prop_us * 1e-6) / Tf
    p = 1.0 - (1.0 - ber) ** (8 * frame_bytes) if ber > 0 else 0.0
    return (1.0 - p) / (1.0 + 2.0 * a)


def panel(ax, data, xs, label_x, title, model_xs=None, ideal_xs=None,
          model_vals=None, ideal_vals=None, xscale="linear", failure_xs=()):
    good = [d for d in data if d["n_ok"] > 0]
    ax.errorbar([d["x"] for d in good], [d["S"] for d in good],
                yerr=[d["sd"] for d in good], fmt="o-", capsize=3,
                color="C0", label="Medido")
    if failure_xs:
        ax.plot(failure_xs, [0] * len(failure_xs), "x", color="C3",
                markersize=7, label="Falha (timeout)")
    if model_xs is not None:
        ax.plot(model_xs, model_vals, "--", color="C1", label="Modelo adaptado")
    if ideal_xs is not None:
        ax.plot(ideal_xs, ideal_vals, ":", color="C2", label="Modelo ideal")
    if xscale == "log":
        ax.set_xscale("log")
    ax.set_xlabel(label_x)
    ax.set_ylabel("Eficiência S")
    ax.set_title(title)
    ax.set_ylim(-0.03, 1.02)
    ax.legend(fontsize=7, loc="center left")


def main():
    rows = read_rows()
    os.makedirs(OUT, exist_ok=True)

    with open(os.path.join(EFF, "summary.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["experiment", "param", "S_mean", "S_sd", "n_ok", "n", "retx_mean"])
        for exp, key in (("C", "C"), ("prop", "prop_us"), ("L", "L"), ("ber", "ber")):
            for d in aggregate(rows, exp, key):
                w.writerow([exp, d["x"], "%.6f" % d["S"], "%.6f" % d["sd"],
                            d["n_ok"], d["n"], "%.2f" % d["retx"]])

    # Figure 1: C and propagation
    fig, axes = plt.subplots(1, 2, figsize=(6.8, 2.2))

    dC = aggregate(rows, "C", "C")
    xsC = [d["x"] for d in dC if d["n_ok"] > 0]
    modelC = [model_s(x, 0, 0.0, 997) for x in xsC]
    idealC = [ideal_s(x, 0, 0.0, 997) for x in xsC]
    panel(axes[0], dC, xsC, "Baud rate C (bit/s)", "(a) S vs. baud rate",
          model_xs=xsC, ideal_xs=xsC, model_vals=modelC, ideal_vals=idealC,
          xscale="log",
          failure_xs=[d["x"] for d in dC if d["n_ok"] == 0])

    dP = aggregate(rows, "prop", "prop_us")
    xsP = [d["x"] / 1000.0 for d in dP]
    modelP = [model_s(9600, d["x"], 0.0, 997) for d in dP]
    idealP = [ideal_s(9600, d["x"], 0.0, 997) for d in dP]
    panel(axes[1], [{"x": d["x"] / 1000.0, "S": d["S"], "sd": d["sd"], "n_ok": d["n_ok"]}
                    for d in dP],
          xsP, "Tprop (ms)", "(b) S vs. propagação",
          model_xs=xsP, ideal_xs=xsP, model_vals=modelP, ideal_vals=idealP)
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "fig1.png"), bbox_inches="tight")
    plt.close(fig)

    # Figure 2: L and BER
    fig, axes = plt.subplots(1, 2, figsize=(6.8, 2.2))

    dL = aggregate(rows, "L", "L")
    xsL = [d["x"] for d in dL]
    modelL = [model_s(9600, 0, 0.0, x) for x in xsL]
    idealL = [ideal_s(9600, 0, 0.0, x) for x in xsL]
    panel(axes[0], dL, xsL, "L (bytes de dados por pacote DATA)",
          "(c) S vs. tamanho do fragmento L",
          model_xs=xsL, ideal_xs=xsL, model_vals=modelL, ideal_vals=idealL)

    dB = aggregate(rows, "ber", "ber")
    xsB = [max(d["x"], 1e-7) for d in dB]
    modelB = [model_s(9600, 0, max(d["x"], 0.0), 997) for d in dB]
    idealB = [ideal_s(9600, 0, max(d["x"], 0.0), 997) for d in dB]
    panel(axes[1], [{"x": x, "S": d["S"], "sd": d["sd"], "n_ok": d["n_ok"]}
                    for x, d in zip(xsB, dB)],
          xsB, "BER", "(d) S vs. taxa de erro de bit",
          model_xs=xsB, ideal_xs=xsB, model_vals=modelB, ideal_vals=idealB,
          xscale="log")
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "fig2.png"), bbox_inches="tight")
    plt.close(fig)

    print("wrote summary.csv, fig1.png, fig2.png")


if __name__ == "__main__":
    main()
