#!/usr/bin/env python3
"""Measure Stop-and-Wait efficiency using the virtual cable.

Usage:
    python3 tests/efficiency/run_experiments.py --exp C --reps 3
    python3 tests/efficiency/run_experiments.py --exp all --reps 3

Writes/append results to tests/efficiency/results.csv.
"""
import argparse
import csv
import os
import re
import subprocess
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
EFF = os.path.join(ROOT, "tests", "efficiency")
BIN = os.path.join(EFF, "bin")
LOGS = os.path.join(EFF, "logs")
OUT = os.path.join(EFF, "out")
INPUT = os.path.join(EFF, "input.bin")
CABLE = os.path.join(ROOT, "bin", "cable")
RES_CSV = os.path.join(EFF, "results.csv")
FILE_BYTES = os.path.getsize(INPUT)
FILE_BITS = FILE_BYTES * 8

# 8N1 serial: each octet occupies 10 bits on the line.
BITS_PER_OCTET = 10
FRAME_OVERHEAD = 6  # FLAG + A + C + BCC1 + BCC2 + FLAG (no stuffing)


def build_binary(fragment):
    os.makedirs(BIN, exist_ok=True)
    path = os.path.join(BIN, "main_L%d" % fragment)
    cmd = [
        "gcc", "-Wall", "-Isrc", "-DEFF_MAX_FRAGMENT=%d" % fragment,
        "-o", path,
        "src/main.c",
        os.path.join("tests", "efficiency", "application_layer_eff.c"),
        "src/link_layer.c",
        "src/serial_port.c",
    ]
    subprocess.run(cmd, cwd=ROOT, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return path


def clean_cable():
    for p in ("/tmp/ttyS10", "/tmp/ttyS11"):
        try:
            os.remove(p)
        except FileNotFoundError:
            pass
    subprocess.run(["pkill", "-f", "socat.*ttyS1"], stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL)
    time.sleep(0.3)


def wait_ports(timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        if os.path.exists("/tmp/ttyS10") and os.path.exists("/tmp/ttyS11"):
            return True
        time.sleep(0.1)
    return False


def parse_int(log, pattern, default=0):
    m = re.search(pattern, log)
    return int(m.group(1)) if m else default


def run_once(exp, C, prop, ber, L, rep):
    clean_cable()
    tag = "%s_C%d_P%d_B%g_L%d_r%d" % (exp, C, prop, ber, L, rep)
    tx_log_path = os.path.join(LOGS, tag + "_tx.log")
    rx_log_path = os.path.join(LOGS, tag + "_rx.log")
    cable_log_path = os.path.join(LOGS, tag + "_cable.log")
    rx_out = os.path.join(OUT, tag + ".bin")

    cable_log = open(cable_log_path, "w")
    cable = subprocess.Popen([CABLE], cwd=ROOT, stdin=subprocess.PIPE,
                             stdout=cable_log, stderr=subprocess.STDOUT,
                             text=True, bufsize=1)

    if not wait_ports():
        cable.kill()
        cable_log.close()
        return None

    # The cable needs a moment to reach its command loop after creating the ports.
    time.sleep(1.5)
    for cmd in ("baud %d" % C, "prop %d" % prop, "ber %g" % ber):
        cable.stdin.write(cmd + "\n")
        cable.stdin.flush()
        time.sleep(0.3)
    time.sleep(0.5)

    binary = build_binary(L)
    rx = subprocess.Popen([binary, "/tmp/ttyS11", str(C), "rx", rx_out],
                          cwd=ROOT, stdout=open(rx_log_path, "w"),
                          stderr=subprocess.STDOUT)
    time.sleep(0.7)

    t0 = time.perf_counter()
    tx = subprocess.Popen([binary, "/tmp/ttyS10", str(C), "tx", INPUT],
                          cwd=ROOT, stdout=open(tx_log_path, "w"),
                          stderr=subprocess.STDOUT)
    try:
        tx.wait(timeout=max(60, 20 * FILE_BYTES * 10 // C + 30))
        t1 = time.perf_counter()
        try:
            rx.wait(timeout=15)
        except subprocess.TimeoutExpired:
            rx.kill()
            rx.wait()
    except subprocess.TimeoutExpired:
        tx.kill()
        tx.wait()
        t1 = time.perf_counter()
        rx.kill()
        rx.wait()

    try:
        cable.stdin.write("quit\n")
        cable.stdin.flush()
        cable.wait(timeout=3)
    except Exception:
        cable.kill()
        cable.wait()
    cable_log.close()
    clean_cable()

    with open(tx_log_path) as f:
        tx_log = f.read()
    with open(rx_log_path) as f:
        rx_log = f.read()

    elapsed = t1 - t0
    throughput = FILE_BITS / elapsed if elapsed > 0 else 0.0
    S = throughput / C if C else 0.0
    tx_frames = parse_int(tx_log, r"I frames sent:\s+(\d+)")
    retx = parse_int(tx_log, r"I retransmissions:\s+(\d+)")
    tx_payload = parse_int(tx_log, r"Payload octets sent:\s+(\d+)")
    rx_frames = parse_int(rx_log, r"I frames received:\s+(\d+)")
    rx_payload = parse_int(rx_log, r"Payload octets received:\s+(\d+)")
    ok = os.path.exists(rx_out) and os.path.getsize(rx_out) == FILE_BYTES
    if ok:
        with open(INPUT, "rb") as a, open(rx_out, "rb") as b:
            ok = a.read() == b.read()

    return {
        "experiment": exp, "C": C, "prop_us": prop, "ber": ber, "L": L,
        "rep": rep, "T_s": round(elapsed, 6),
        "R_bps": round(throughput, 2), "S": round(S, 6),
        "tx_iframes": tx_frames, "retx": retx,
        "tx_payload_octets": tx_payload,
        "rx_iframes": rx_frames, "rx_payload_octets": rx_payload,
        "ok": int(ok),
    }


def append_csv(row):
    new = not os.path.exists(RES_CSV)
    keys = list(row.keys())
    with open(RES_CSV, "a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        if new:
            w.writeheader()
        w.writerow(row)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exp", default="all",
                    choices=["C", "prop", "L", "ber", "all"])
    ap.add_argument("--reps", type=int, default=3)
    args = ap.parse_args()

    os.makedirs(LOGS, exist_ok=True)
    os.makedirs(OUT, exist_ok=True)

    experiments = {
        "C": [dict(C=c, prop=0, ber=0.0, L=997)
              for c in (1200, 2400, 4800, 9600, 19200, 38400, 57600, 115200)],
        "prop": [dict(C=9600, prop=p, ber=0.0, L=997)
                 for p in (0, 1000, 10000, 100000)],
        "L": [dict(C=9600, prop=0, ber=0.0, L=l)
              for l in (100, 300, 500, 997)],
        "ber": [dict(C=9600, prop=0, ber=b, L=997)
                for b in (0.0, 5e-6, 1e-5, 2e-5)],
    }

    selected = experiments.keys() if args.exp == "all" else [args.exp]
    for exp in selected:
        for cfg in experiments[exp]:
            for rep in range(1, args.reps + 1):
                print("running", exp, cfg, "rep", rep, flush=True)
                row = run_once(exp, cfg["C"], cfg["prop"], cfg["ber"],
                               cfg["L"], rep)
                if row is None:
                    print("  FAILED to start cable", flush=True)
                    continue
                append_csv(row)
                print("  T=%.3fs S=%.4f retx=%d ok=%d" %
                      (row["T_s"], row["S"], row["retx"], row["ok"]),
                      flush=True)


if __name__ == "__main__":
    main()
