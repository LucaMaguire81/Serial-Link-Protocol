#!/usr/bin/env python3
"""End-to-end tests for the serial link protocol.

The tests compile the project with warnings as errors, connect a transmitter
and a receiver through the pseudo-terminal cable in pty_cable.py, and check the
six laboratory scenarios plus a payload full of bytes that need stuffing:

  1. transfer of penguin.gif and file integrity
  2. binary payload with 0x7E and 0x7D in every position (byte stuffing)
  3. transmitter starts first: the first SET times out, then the transfer succeeds
  4. no receiver: three SET attempts, three alarms, failure reported
  5. cable cut mid-transfer: retransmissions, then the file arrives intact
  6. noise on the cable: wrong BCC2, REJ, retransmission, intact file
  7. acknowledgements blocked: duplicate I frames at the receiver, intact file

Usage: python3 tests/run_tests.py
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pty_cable import PtyCable, RX_PATH, TX_PATH  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PENGUIN = os.path.join(ROOT, "penguin.gif")
CC = os.environ.get("CC", "cc")
CFLAGS = ["-Wall", "-Wextra", "-Werror", "-O2", "-std=gnu11"]
TIMEOUT = 30


def build(outdir):
    """Compile the project with warnings as errors and sanitizers."""
    exe = os.path.join(outdir, "main")
    sources = sorted(
        os.path.join(ROOT, "src", name)
        for name in os.listdir(os.path.join(ROOT, "src"))
        if name.endswith(".c")
    )
    cmd = [CC, *CFLAGS, "-fsanitize=address,undefined", "-o", exe, *sources]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        sys.stderr.write("build failed:\n" + result.stderr)
        sys.exit(1)
    return exe


def start_role(exe, workdir, role, path, filename, logname):
    log = open(os.path.join(workdir, logname), "w")
    proc = subprocess.Popen(
        [exe, path, "9600", role, filename],
        cwd=workdir, stdout=log, stderr=subprocess.STDOUT,
    )
    proc.logfile = log
    return proc


def finish(proc, timeout=TIMEOUT):
    rc = proc.wait(timeout=timeout)
    proc.logfile.close()
    return rc


def read(workdir, name):
    with open(os.path.join(workdir, name), errors="replace") as f:
        return f.read()


def stat_value(log, label):
    m = re.search(re.escape(label) + r"\s+(\d+)", log)
    return int(m.group(1)) if m else None


def count(log, needle):
    return log.count(needle)


class Failure(Exception):
    pass


def check(condition, message):
    if not condition:
        raise Failure(message)


def transfer(exe, workdir, tx_file, rx_file="received.bin", before_tx=None,
             rx_first=True, tx_delay=0.0):
    """Run one transmitter/receiver pair through a fresh cable."""
    cable = PtyCable()
    cable.start()
    tx = rx = None
    try:
        if rx_first:
            rx = start_role(exe, workdir, "rx", RX_PATH, rx_file, "rx.log")
            time.sleep(0.4)
        else:
            # Nobody is listening yet: bytes sent now are lost, as on a real
            # cable whose far end is closed.
            cable.block_forward()
        if before_tx is not None:
            before_tx(cable)
        tx = start_role(exe, workdir, "tx", TX_PATH, tx_file, "tx.log")
        if not rx_first:
            time.sleep(tx_delay)
            rx = start_role(exe, workdir, "rx", RX_PATH, rx_file, "rx.log")
            # Let the receiver open its port before the cable is restored:
            # a fixed short wait keeps the retransmission timing realistic
            # without depending on the receiver's process startup speed.
            time.sleep(0.5)
            cable.unblock_forward()
        tx_rc = finish(tx, timeout=60)
        rx_rc = finish(rx, timeout=60)
        return cable, tx_rc, rx_rc, read(workdir, "tx.log"), read(workdir, "rx.log")
    finally:
        cable.stop()


def same_file(workdir, rx_file, tx_file):
    with open(os.path.join(workdir, rx_file), "rb") as a, open(tx_file, "rb") as b:
        return a.read() == b.read()


def test_penguin(exe, workdir):
    _, tx_rc, rx_rc, tx_log, rx_log = transfer(exe, workdir, PENGUIN, "penguin-received.gif")
    check(tx_rc == 0 and rx_rc == 0, "exit codes tx=%d rx=%d" % (tx_rc, rx_rc))
    check(same_file(workdir, "penguin-received.gif", PENGUIN), "received file differs")
    check("transmitter finished (success)" in tx_log, "Tx did not report success")
    check("receiver finished (success)" in rx_log, "Rx did not report success")
    check(stat_value(tx_log, "I frames sent:") == 14, "expected 14 I frames sent")
    check(stat_value(tx_log, "I retransmissions:") == 0, "unexpected retransmissions")
    check(stat_value(rx_log, "I frames received:") == 14, "expected 14 I frames received")
    check("transferred 10968 of 10968 bytes" in rx_log, "size mismatch in Rx log")


def test_stuffing(exe, workdir):
    payload = bytes(range(256)) * 32  # 8192 bytes, 0x7E and 0x7D on every page
    payload_path = os.path.join(workdir, "payload.bin")
    with open(payload_path, "wb") as f:
        f.write(payload)
    _, tx_rc, rx_rc, tx_log, rx_log = transfer(exe, workdir, payload_path, "out.bin")
    check(tx_rc == 0 and rx_rc == 0, "exit codes tx=%d rx=%d" % (tx_rc, rx_rc))
    check(same_file(workdir, "out.bin", payload_path), "received payload differs")
    check("transmitter finished (success)" in tx_log, "Tx did not report success")
    check("receiver finished (success)" in rx_log, "Rx did not report success")
    check(stat_value(tx_log, "I retransmissions:") == 0, "unexpected retransmissions")


def test_late_receiver(exe, workdir):
    # The transmitter starts first; while the cable is blocked its first SET
    # is lost, so the alarm fires and the SET is retransmitted. The receiver
    # comes up during the alarm period, so the next SET gets through. The
    # retransmission may happen once or twice depending on startup speed on
    # the machine, so the test accepts any number of timeouts.
    _, tx_rc, rx_rc, tx_log, rx_log = transfer(
        exe, workdir, PENGUIN, "late.gif", rx_first=False, tx_delay=3.2)
    check(tx_rc == 0 and rx_rc == 0, "exit codes tx=%d rx=%d" % (tx_rc, rx_rc))
    check(same_file(workdir, "late.gif", PENGUIN), "received file differs")
    alarms = count(tx_log, "alarmHandler: alarm")
    check(alarms >= 1, "expected at least one timeout, got %d" % alarms)
    check("SET sent (attempt 2/3)" in tx_log, "SET was not retransmitted")
    check("transmitter finished (success)" in tx_log, "Tx did not report success")


def test_no_receiver(exe, workdir):
    cable = PtyCable()
    cable.start()
    try:
        tx = start_role(exe, workdir, "tx", TX_PATH, PENGUIN, "tx.log")
        finish(tx, timeout=60)
    finally:
        cable.stop()
    tx_log = read(workdir, "tx.log")
    check("llOpenTx: failed after 3 attempts" in tx_log, "Tx did not give up after 3 attempts")
    check(count(tx_log, "alarmHandler: alarm") == 3, "expected 3 alarms")
    check(count(tx_log, "SET sent") == 3, "expected 3 SET attempts")
    check("applicationLayer: llOpenTx failed" in tx_log, "failure not reported")
    check(os.listdir(workdir) == ["tx.log"], "unexpected output file")


def test_cable_cut(exe, workdir):
    cable = PtyCable()
    cable.start()
    tx = rx = None
    try:
        rx = start_role(exe, workdir, "rx", RX_PATH, "cut.gif", "rx.log")
        time.sleep(0.4)
        # SET, START and the first DATA frame get through; the next DATA
        # frame is lost when the cable is cut. The cable is restored with
        # margin before the next retransmission, so the transfer recovers
        # even when process scheduling is slow on a loaded machine.
        cable.cut_after_frames(3)
        tx = start_role(exe, workdir, "tx", TX_PATH, PENGUIN, "tx.log")
        time.sleep(2.5)
        cable.restore_cable()
        tx_rc = finish(tx, timeout=60)
        rx_rc = finish(rx, timeout=60)
    finally:
        cable.stop()
    tx_log, rx_log = read(workdir, "tx.log"), read(workdir, "rx.log")
    check(tx_rc == 0 and rx_rc == 0, "exit codes tx=%d rx=%d" % (tx_rc, rx_rc))
    check(same_file(workdir, "cut.gif", PENGUIN), "received file differs")
    retx = stat_value(tx_log, "I retransmissions:") or 0
    check(retx >= 1, "expected at least one retransmission, got %d" % retx)
    check("transmitter finished (success)" in tx_log, "Tx did not report success")


def test_noise(exe, workdir):
    cable, tx_rc, rx_rc, tx_log, rx_log = transfer(
        exe, workdir, PENGUIN, "noisy.gif",
        before_tx=lambda c: c.flip_after(3000))
    check(tx_rc == 0 and rx_rc == 0, "exit codes tx=%d rx=%d" % (tx_rc, rx_rc))
    check(same_file(workdir, "noisy.gif", PENGUIN), "received file differs")
    check("wrong BCC2, sending REJ" in rx_log, "Rx did not reject the corrupted frame")
    check("REJ received, retransmitting" in tx_log, "Tx did not react to the REJ")
    retx = stat_value(tx_log, "I retransmissions:") or 0
    check(retx >= 1, "expected at least one retransmission, got %d" % retx)
    check(cable.flips == 1, "expected exactly one flipped byte")


def test_blocked_ack(exe, workdir):
    cable = PtyCable()
    cable.start()
    tx = rx = None
    try:
        rx = start_role(exe, workdir, "rx", RX_PATH, "dup.gif", "rx.log")
        time.sleep(0.4)
        cable.cut_reverse_after(3000)
        tx = start_role(exe, workdir, "tx", TX_PATH, PENGUIN, "tx.log")
        time.sleep(5.0)
        cable.restore_reverse()
        tx_rc = finish(tx, timeout=60)
        rx_rc = finish(rx, timeout=60)
    finally:
        cable.stop()
    tx_log, rx_log = read(workdir, "tx.log"), read(workdir, "rx.log")
    check(tx_rc == 0 and rx_rc == 0, "exit codes tx=%d rx=%d" % (tx_rc, rx_rc))
    check(same_file(workdir, "dup.gif", PENGUIN), "received file differs")
    check("duplicate I(" in rx_log, "Rx did not report a duplicate frame")
    retx = stat_value(tx_log, "I retransmissions:") or 0
    check(retx >= 1, "expected at least one retransmission, got %d" % retx)
    check("transmitter finished (success)" in tx_log, "Tx did not report success")


TESTS = [
    ("transfer_penguin", test_penguin),
    ("byte_stuffing", test_stuffing),
    ("late_receiver", test_late_receiver),
    ("no_receiver", test_no_receiver),
    ("cable_cut", test_cable_cut),
    ("noise_rej", test_noise),
    ("blocked_ack_duplicate", test_blocked_ack),
]


def main():
    base = tempfile.mkdtemp(prefix="slp-tests-")
    try:
        exe = build(base)
        failed = 0
        for name, func in TESTS:
            workdir = os.path.join(base, name)
            os.makedirs(workdir)
            started = time.monotonic()
            try:
                func(exe, workdir)
                print("PASS %-24s %5.1fs" % (name, time.monotonic() - started))
            except Failure as exc:
                failed += 1
                print("FAIL %-24s %s" % (name, exc))
                for logname in ("tx.log", "rx.log"):
                    path = os.path.join(workdir, logname)
                    if os.path.exists(path):
                        print("  --- %s (tail) ---" % logname)
                        print("  " + read(workdir, logname).replace("\n", "\n  ")[-1500:])
            except subprocess.TimeoutExpired:
                failed += 1
                print("FAIL %-24s timeout" % name)
                for logname in ("tx.log", "rx.log"):
                    path = os.path.join(workdir, logname)
                    if os.path.exists(path):
                        print("  --- %s (tail) ---" % logname)
                        print("  " + read(workdir, logname).replace("\n", "\n  ")[-1500:])
        print("%d passed, %d failed" % (len(TESTS) - failed, failed))
        return 1 if failed else 0
    finally:
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
