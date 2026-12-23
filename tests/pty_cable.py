#!/usr/bin/env python3
"""Virtual serial cable built on two pseudo-terminals.

The course cable (cable/cable.c) needs socat and Linux. This module does the
same job with the Python standard library only, so the test harness also runs
on macOS and in CI, and it can inject the faults the tests need: cut the
cable, cut the receiver to transmitter direction, or flip a byte on purpose.

The two ends are published at the same paths the course cable uses:
/tmp/ttyS10 for the transmitter and /tmp/ttyS11 for the receiver.
"""
import errno
import os
import pty
import select
import threading
import time

TX_PATH = "/tmp/ttyS10"
RX_PATH = "/tmp/ttyS11"


class PtyCable:
    """Relay bytes between two pseudo-terminals, with optional faults."""

    def __init__(self, tx_path=TX_PATH, rx_path=RX_PATH):
        self.tx_path = tx_path
        self.rx_path = rx_path
        self.tx_master, self.tx_slave = pty.openpty()
        self.rx_master, self.rx_slave = pty.openpty()
        self.link_on = True       # cuts both directions
        self.tx_to_rx_on = True   # cuts transmitter to receiver
        self.rx_to_tx_on = True   # cuts receiver to transmitter
        self.tx_bytes = 0         # bytes forwarded from transmitter to receiver
        self.rx_bytes = 0         # bytes forwarded from receiver to transmitter
        self.flips = 0
        self._forwarded = 0
        self._flags = 0
        self._cut_at_flags = None
        self._flip_at = None
        self._flip_armed = False
        self._flip_pos = 0          # bytes seen since the last flag
        self._flip_escape = False
        self._cut_reverse_at = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self):
        for path in (self.tx_path, self.rx_path):
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
        os.symlink(os.ttyname(self.tx_slave), self.tx_path)
        os.symlink(os.ttyname(self.rx_slave), self.rx_path)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=2)
        for path in (self.tx_path, self.rx_path):
            try:
                os.remove(path)
            except FileNotFoundError:
                pass
        for fd in (self.tx_master, self.tx_slave, self.rx_master, self.rx_slave):
            try:
                os.close(fd)
            except OSError:
                pass

    def cut_cable(self):
        with self._lock:
            self.link_on = False

    def restore_cable(self):
        with self._lock:
            self.link_on = True

    def block_forward(self):
        """Drop transmitter to receiver bytes (the receiver is not listening)."""
        with self._lock:
            self.tx_to_rx_on = False

    def unblock_forward(self):
        with self._lock:
            self.tx_to_rx_on = True

    def cut_reverse(self):
        with self._lock:
            self.rx_to_tx_on = False

    def restore_reverse(self):
        with self._lock:
            self.rx_to_tx_on = True

    def cut_after_frames(self, nframes):
        """Cut both directions after nframes frames left the transmitter.

        A frame starts and ends with 0x7E, and 0x7E never appears inside a
        frame (it is escaped), so the count of 0x7E bytes tells how many
        frames went through. Cutting on a frame boundary leaves the receiver
        waiting cleanly for the next frame, instead of in the middle of one.
        """
        with self._lock:
            self._cut_at_flags = 2 * nframes

    def cut_reverse_after(self, nbytes):
        """Block the receiver to transmitter direction after nbytes more."""
        with self._lock:
            self._cut_reverse_at = self._forwarded + nbytes

    def flip_after(self, nbytes):
        """Flip one bit of a payload byte once nbytes more left the transmitter."""
        with self._lock:
            self._flip_at = self._forwarded + nbytes

    def _apply_flip(self, data):
        """Return data with one payload bit flipped once the trigger is reached.

        The flipped byte is always inside the data field of an information
        frame (at least the fourth byte after the opening flag): the header
        stays valid, so the receiver detects a wrong BCC2 and answers REJ.
        That keeps the test independent of how the pseudo-terminal splits a
        frame into read chunks, which differs between macOS and Linux.
        """
        if self._flip_at is not None and self._forwarded >= self._flip_at:
            self._flip_armed = True
            self._flip_at = None
        if not self._flip_armed:
            return data
        out = bytearray(data)
        for i, byte in enumerate(out):
            if self._flip_escape:
                self._flip_escape = False
                self._flip_pos += 1
                continue
            if byte == 0x7E:
                self._flip_pos = 0
                continue
            self._flip_pos += 1
            if byte == 0x7D:
                self._flip_escape = True
                continue
            if self._flip_pos >= 4:
                out[i] = byte ^ 0x01
                self.flips += 1
                self._flip_armed = False
                break
        return bytes(out)

    def _run(self):
        sources = [self.tx_master, self.rx_master]
        while not self._stop.is_set():
            try:
                ready, _, _ = select.select(sources, [], [], 0.05)
            except (OSError, ValueError):
                break
            for fd in ready:
                try:
                    data = os.read(fd, 4096)
                except OSError:
                    continue
                if not data:
                    continue
                with self._lock:
                    cut_now = False
                    if fd == self.tx_master:
                        self._forwarded += len(data)
                        data = self._apply_flip(data)
                        if (self._cut_reverse_at is not None
                                and self._forwarded >= self._cut_reverse_at):
                            self.rx_to_tx_on = False
                            self._cut_reverse_at = None
                        allowed = self.link_on and self.tx_to_rx_on
                        dest = self.rx_master
                        if allowed:
                            self.tx_bytes += len(data)
                            self._flags += data.count(b"\x7e")
                            if (self._cut_at_flags is not None
                                    and self._flags >= self._cut_at_flags):
                                cut_now = True
                                self._cut_at_flags = None
                    else:
                        allowed = self.link_on and self.rx_to_tx_on
                        dest = self.tx_master
                        if allowed:
                            self.rx_bytes += len(data)
                if not allowed:
                    continue
                # A pseudo-terminal accepts fewer bytes than requested when its
                # buffer is full, so keep writing until the whole frame is in.
                view = memoryview(data)
                while view:
                    try:
                        written = os.write(dest, view)
                    except OSError as exc:
                        if exc.errno in (errno.EIO, errno.EAGAIN):
                            break
                        raise
                    view = view[written:]
                if cut_now:
                    with self._lock:
                        self.link_on = False


if __name__ == "__main__":
    cable = PtyCable()
    cable.start()
    print("cable up:", TX_PATH, "<->", RX_PATH, "(Ctrl+C to stop)")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        cable.stop()
