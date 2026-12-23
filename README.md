# Serial Link Protocol

[![CI](https://github.com/LucaMaguire81/Serial-Link-Protocol/actions/workflows/ci.yml/badge.svg)](https://github.com/LucaMaguire81/Serial-Link-Protocol/actions/workflows/ci.yml)

A Stop-and-Wait data-link protocol over a serial port in C: framing, byte
stuffing, error detection, timeout retransmissions and a file-transfer
application layer on top, for the first laboratory of Computer Networks (RCOM)
at FEUP.

## Sample run

![A file transfer between the receiver and the transmitter](img/hero.png)

Both programs run on the same machine through a virtual serial cable: the
receiver opens `/tmp/ttyS11`, the transmitter opens `/tmp/ttyS10`, and
`penguin.gif` (10 968 bytes) crosses the link in 14 information frames. The
statistics at close show 0 retransmissions and 11 044 payload octets on each
side (the payload plus the 3-octet DATA header, START and END packets of every
frame).

## Features

- **Framing and transparency**: every frame is delimited by `0x7E` flags; byte
  stuffing escapes `0x7E` and `0x7D` in the payload and in `BCC2`.
- **Error detection**: `BCC1` over the header and `BCC2` over the payload; a
  frame with a wrong `BCC1` is ignored, a frame with a wrong `BCC2` is rejected
  with `REJ`.
- **Stop-and-Wait ARQ**: modulo-2 sequence numbers (`Ns`, `N(r)`), `RR` and
  `REJ` supervision frames, duplicate detection, and a `SIGALRM` retransmission
  timer (3 attempts, 4 s timeout in `main.c`).
- **Connection management**: `SET`/`UA` to open, a three-way `DISC`/`DISC`/`UA`
  exchange to close, and a link-layer statistics block printed on close.
- **File transfer**: START and END control packets with TLV fields (file size
  and name) and DATA packets carrying up to 997 octets of the file each.
- **Portable test harness**: a virtual cable on pseudo-terminals (no `socat`
  needed) with deterministic fault injection, and seven end-to-end tests that
  run on macOS and Linux with warnings as errors and the sanitizers.
- **Efficiency study**: the protocol's efficiency measured against baud rate,
  propagation delay, fragment size and bit error rate, with an adapted model
  that predicts the observed behaviour.

## Tech stack

- C (POSIX termios, `SIGALRM`, no third-party libraries).
- Python 3 standard library for the test harness (`pty`, `select`,
  `subprocess`).
- `socat` and the course cable for the original laboratory scripts and the
  efficiency experiments.
- GitHub Actions for continuous integration.

## How to run

```bash
make
python3 tests/pty_cable.py &
./bin/main /tmp/ttyS11 9600 rx penguin-received.gif & ./bin/main /tmp/ttyS10 9600 tx penguin.gif
```

The first command builds `bin/main` and `bin/cable`; the second starts the
virtual cable in the background; the third runs the receiver and the
transmitter. Afterwards `diff -s penguin.gif penguin-received.gif` reports that
the files are identical. To stop the cable, run `kill %1`.

On Linux the course cable can be used instead (`make run_cable`, then the two
`./bin/main` commands in separate terminals). The program takes a port, a baud
rate, a role and a file name:

```text
./bin/main <serialPort> <baudRate> tx|rx <filename>
```

## Tests

```bash
python3 tests/run_tests.py
```

The harness compiles `src/*.c` with `-Wall -Wextra -Werror -O2` and the address
and undefined sanitizers, then runs seven scenarios through a fresh virtual
cable (about 35 s, mostly real 4 s timeouts):

- transfer of `penguin.gif`, checking bytes and counters;
- an 8192-byte payload full of `0x7E` and `0x7D` (byte stuffing);
- the receiver starts late, so the first SET is lost and retransmitted;
- no receiver, so three SET attempts fail with three alarms;
- the cable is cut mid-transfer: retransmissions, then an intact file;
- one byte is flipped: wrong `BCC2`, `REJ`, retransmission, intact file;
- acknowledgements are blocked: duplicate I frames, intact file.

`tests/run_test1.sh` to `tests/run_test6.sh` are the original laboratory scripts
that use the course cable and `socat`; their logs are in `tests/logs/`.

## Project structure

```text
Serial-Link-Protocol/
├── src/
│   ├── link_layer.c / .h          # framing, ARQ, statistics
│   ├── application_layer.c / .h   # START, DATA and END packets
│   ├── serial_port.c / .h         # serial port abstraction (course file)
│   └── main.c                     # command line (course file)
├── cable/cable.c                  # course virtual cable (socat)
├── tests/
│   ├── run_tests.py               # portable end-to-end harness
│   ├── pty_cable.py               # pseudo-terminal cable with fault injection
│   ├── run_test1.sh ... run_test6.sh
│   ├── cable_directional.c        # cable copy with one direction blocked
│   ├── handshake_test.c           # open/close driver
│   ├── logs/                      # logs of the six laboratory scenarios
│   └── efficiency/                # efficiency scripts, data and report
├── docs/                          # English documentation
├── img/hero.png                   # sample run image
└── Makefile
```

## The protocol in one table

| Situation | Receiver action |
| --- | --- |
| Wrong `BCC1` | Ignore the frame silently. |
| Expected `Ns`, valid `BCC2` | Accept the data, send `RR(N(r) = Ns ^ 1)`. |
| Expected `Ns`, wrong `BCC2` | Discard the data, send `REJ(N(r) = Ns)`. |
| Unexpected `Ns` (duplicate) | Discard the data, send `RR` for the expected frame. |

The transmitter sends one I frame, arms a 4 s alarm and waits for `RR` or `REJ`;
on timeout or `REJ` it retransmits, up to 3 attempts. Frames are
`F A C BCC1 [stuffed data + BCC2] F`, with `BCC1 = A ^ C`. The full frame
tables, control values and TLV layout are in [docs/features.md](docs/features.md).

## Efficiency study

The report in
[tests/efficiency/Lucas_Tavares_Pedro_Ribeiro_Lab1_Report.pdf](tests/efficiency/Lucas_Tavares_Pedro_Ribeiro_Lab1_Report.pdf)
measures the efficiency `S = R / C` with a 4096-byte file, three repetitions per
point, varying one parameter at a time:

![Efficiency as a function of baud rate and propagation delay](tests/efficiency/out/fig1.png)

- For 4800 to 57600 bit/s, `S` stays between 0.73 and 0.75, limited by the 8-N-1
  format, the frame headers and the acknowledgements.
- At 1200 and 2400 bit/s the transfer fails: one 1003-byte frame takes longer
  than the fixed 4 s timeout. An adapted model that includes this limit
  predicts the failure; the ideal model predicts `S = 1`.
- A 100 ms propagation delay lowers `S` to 0.54, a 100-byte fragment to 0.67,
  and a bit error rate of 10^-5 to 0.61 (one retransmission per transfer).

The scripts, `results.csv`, `summary.csv` and `report.html` are in
`tests/efficiency/`.

## Design decisions and trade-offs

- **Stop-and-Wait with modulo-2 numbering.** One frame in flight keeps the
  state machine and the buffers small and makes duplicates unambiguous, at the
  cost of efficiency on links with a large bandwidth-delay product; the
  efficiency report quantifies that cost.
- **BCC2 covers the original payload.** `BCC2` is computed before stuffing and
  the receiver destuffs while reading, so the check runs on the same octets the
  transmitter saw.
- **The receiver never retransmits.** Only the transmitter has a timer; the
  receiver blocks until a complete frame arrives. This matches the protocol
  (only the transmitter sends I frames) and keeps the receiver simple.
- **The course files stay unchanged.** `Makefile`, `main.c`, `serial_port.*`,
  the headers and `cable.c` are marked "DO NOT CHANGE" and are kept as
  provided; the implementation lives in `link_layer.c` and
  `application_layer.c`.
- **A pseudo-terminal cable for tests.** The course cable needs `socat` and
  Linux. Rewriting the cable on Python pseudo-terminals removes that
  dependency and allows deterministic faults (cut after N frames, block one
  direction, flip one byte) instead of probabilistic noise.
- **Time-based faults kept close to the real ones.** The cut and blocked
  acknowledgement tests wait for the real 4 s timeout, so they exercise the
  same alarm path as the laboratory; the trade-off is a slower test run.

The main trade-off of the protocol itself is the fixed 4 s timeout: it is
longer than a frame at 9600 bit/s (about 1.05 s), which makes retransmissions
expensive, and shorter than a full frame at 1200 and 2400 bit/s, which makes
those rates unusable with 997-byte fragments.

## What I learned

How a reliable protocol is built from an unreliable byte stream: delimiting
frames with flags and escaping them, detecting errors with checksums, naming
frames with alternating sequence numbers, recovering with acknowledgements,
rejections and timers, and then measuring where the time actually goes. The
efficiency study showed that the ideal ARQ formula overestimates the protocol
and that a fixed timeout can dominate the result more than the link speed.

## Team

Computer Networks (RCOM), 2026/2027, Laboratory 1:

- Lucas Almeida e Silva Tavares, `up202407709`
- Pedro Mestre Ribeiro, `up202400103`

## Attribution

- The course skeleton (`Makefile`, `src/main.c`, `src/serial_port.c` and `.h`,
  `src/link_layer.h`, `src/application_layer.h`, `cable/cable.c` and
  `penguin.gif`) comes from the **RCOM course at FEUP** (Manuel Ricardo,
  Eduardo Nuno Almeida, Rui Prior).
- The link layer, application layer, tests and efficiency study are the team's
  own work.

The course slides and laboratory guide are not published in this repository.

## License

Released under the MIT License. See [LICENSE](LICENSE). The course-provided
files remain under their own terms.

## Documentation

- [Architecture](docs/architecture.md): the link layer, the application layer,
  the test harness and the efficiency study.
- [Features](docs/features.md): frame formats, control values, reception rules
  and the test scenarios.
- [Contributions](docs/my-contributions.md): the team and what is original work.
- [Quality](docs/quality.md): the checks that run on every change and the known
  limitations.
