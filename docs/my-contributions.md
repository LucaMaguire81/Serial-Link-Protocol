# Contributions

This is a group project: the first laboratory of the RCOM course at FEUP,
2026/2027, by two students.

## Team

| Name | Student number |
| --- | --- |
| Lucas Almeida e Silva Tavares | up202407709 |
| Pedro Mestre Ribeiro | up202400103 |

## What the team wrote

- **`src/link_layer.c`**, the data-link protocol: framing, byte stuffing, BCC
  checks, the Stop-and-Wait ARQ with timeout and `REJ` retransmission, the
  three-way close and the statistics.
- **`src/application_layer.c`**, the file transfer: START, DATA and END
  packets, the TLV control fields and the receive-side checks.
- **The functional tests** in `tests/` (`run_test1.sh` to `run_test6.sh`,
  `cable_directional.c` and `handshake_test.c`) and the logs in `tests/logs/`.
- **The efficiency study** in `tests/efficiency/`: `run_experiments.py`,
  `analyze.py`, `application_layer_eff.c` and the report.

The first version of `llOpenTx` was committed by Lucas in the group repository;
the final protocol and the two deliverables were developed together.

## What comes from elsewhere

- **The course skeleton**: `Makefile`, `src/main.c`, `src/serial_port.c` and
  `.h`, `src/link_layer.h`, `src/application_layer.h`, `cable/cable.c` and
  `penguin.gif` come from the RCOM course at FEUP (Manuel Ricardo, Eduardo
  Nuno Almeida, Rui Prior). These files say "DO NOT CHANGE" and are kept as
  provided.
- The course slides ("The Data Link Layer") are not published.

## What this repository adds

Beyond the course deliverable, this repository adds a portable end-to-end test
harness (`tests/pty_cable.py` and `tests/run_tests.py`) that replaces `socat`
with pseudo-terminals, injects faults deterministically and runs with warnings
as errors and the address and undefined sanitizers, English documentation, a
sample run image, and continuous integration that builds the project and runs
the whole harness on every change.
