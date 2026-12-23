# Architecture

The repository has four parts: a data-link protocol, a small application layer
that transfers a file over it, a test harness that drives both through a virtual
serial cable, and an efficiency study of the protocol.

## Repository layout

```text
Serial-Link-Protocol/
├── src/
│   ├── main.c                  # command-line entry point (course file)
│   ├── serial_port.c / .h      # serial port abstraction (course file)
│   ├── link_layer.c / .h       # framing, byte stuffing, BCC, ARQ, statistics
│   └── application_layer.c / .h# file transfer: START, DATA and END packets
├── cable/cable.c               # course virtual cable (socat based)
├── tests/
│   ├── run_tests.py            # portable end-to-end tests (CI)
│   ├── pty_cable.py            # virtual cable on pseudo-terminals, fault injection
│   ├── run_test1.sh ... run_test6.sh  # laboratory scenarios with the course cable
│   ├── cable_directional.c     # cable copy that can block one direction (Test 6)
│   ├── handshake_test.c        # small driver for llOpen/llClose only
│   ├── logs/                   # logs of the six laboratory scenarios
│   └── efficiency/             # efficiency study: scripts, data and report
├── docs/                       # English documentation
├── img/hero.png                # image used in this README
└── Makefile                    # course Makefile (builds bin/main and bin/cable)
```

## Link layer

`src/link_layer.c` implements a Stop-and-Wait ARQ protocol with modulo-2
sequence numbers. The public functions are the ones declared in
`src/link_layer.h`; the course header and the course files are kept unchanged.

### Frames

Every frame starts and ends with a flag (`0x7E`) and carries the header
`A C BCC1`. Information frames add the stuffed payload and `BCC2` before the
closing flag. `BCC1 = A ^ C` and `BCC2` is the XOR of the original, unstuffed
payload octets.

Byte stuffing maps `0x7E` to `0x7D 0x5E` and `0x7D` to `0x7D 0x5D` inside the
payload and `BCC2`, so a flag can never appear inside a frame. The transmitter
builds a frame in one buffer (`buildInformationFrame`, worst case two octets per
stuffed byte plus headers) and the receiver destuffs on the fly while its state
machine reads the frame (`readInformationFrame`).

### Opening and closing

`llOpenTx` sends `SET` and waits for `UA`; `llOpenRx` waits for `SET` and
answers `UA`. Each attempt arms a `SIGALRM` timer for `timeout` seconds; if the
timer fires before the reply arrives, the frame is retransmitted, up to
`nRetransmissions` attempts in total. On success the serial port stays open, so
`llSend`/`llReceive` can use it, and the sequence numbers are reset to zero.

Closing uses a three-way exchange, `DISC` from the transmitter, `DISC` from the
receiver and `UA` from the transmitter, with the same retransmission rule.
`llCloseTx` and `llCloseRx` print the transmission statistics and close the
port.

### Sending and receiving

`llSend` sends one I frame with the current `Ns`, waits for `RR` or `REJ` and
retransmits on timeout or `REJ`. `RR` with the expected `N(r)` acknowledges the
frame and flips `Ns`; anything else is ignored until the timer expires.

`llReceive` waits for an I frame, checks `BCC2` and `Ns`, and answers:

- expected `Ns` and valid `BCC2`: deliver the payload and send `RR(Ns ^ 1)`;
- expected `Ns` and wrong `BCC2`: discard the payload and send `REJ(Ns)`;
- unexpected `Ns`: it is a duplicate, discard it and send `RR` for the frame the
  receiver still expects.

The receive side does not use a timer: it blocks until a frame arrives, because
the transmitter is the only one that retransmits.

### State and statistics

The state that must survive between calls (the link parameters, the two
sequence numbers and the counters) is kept in static variables, because
`llSend`, `llReceive` and `llClose*` receive no parameters. The counters
accumulate for the lifetime of the process: I frames sent and received,
retransmissions, and payload octets sent and received.

## Application layer

`src/application_layer.c` turns the byte stream into a file transfer. Only the
transmitter generates packets, and each packet is carried in exactly one I
frame, so a packet cannot exceed `MAX_PAYLOAD_SIZE` (1000 octets).

- **START** (`C = 1`) and **END** (`C = 3`) are control packets: a type octet
  followed by TLV triplets, `T = 0` for the file size (4 octets, big endian)
  and `T = 1` for the file name.
- **DATA** (`C = 2`) is `C | L2 | L1 | payload`, with the payload length in
  big-endian order. The 3-octet header leaves 997 octets for the file
  fragment.

The transmitter sends START, then DATA packets until the file is consumed, then
END, and closes the link. The receiver creates the output file on START, appends
every DATA payload, stops on END and compares the number of bytes received with
the size announced in START.

## Test harness

The laboratory scenarios were run with the course cable (`cable/cable.c`), which
needs Linux and `socat`. To make them reproducible anywhere (including macOS
and CI), `tests/pty_cable.py` implements the same virtual cable on two
pseudo-terminals with the Python standard library and adds deterministic fault
injection: cut the cable after a number of frames, block the receiver to
transmitter direction, or flip one bit of one byte.

`tests/run_tests.py` compiles the project with `-Wall -Wextra -Werror` and the
address and undefined sanitizers, starts a receiver and a transmitter per
scenario through a fresh cable, and checks exit codes, received bytes, logs and
statistics. See [Quality](quality.md) for the list of scenarios.

## Efficiency study

`tests/efficiency/` measures the protocol efficiency `S = R / C` (useful bit
rate over baud rate) with a 4096-byte file while varying one parameter at a
time: baud rate, propagation delay, fragment size and bit error rate.
`run_experiments.py` drives the program through the course cable and appends
one row per run to `results.csv`; `analyze.py` aggregates the runs into
`summary.csv` and draws the two figures; `report.html` and the PDF report
present the results. `application_layer_eff.c` is a copy of the application
layer with the fragment size as a compile-time constant.
