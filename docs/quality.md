# Quality

This document describes the checks that run on every change and the known
limitations.

## Continuous integration

`.github/workflows/ci.yml` runs three jobs:

| Job | Tool | Scope |
| --- | --- | --- |
| Markdown lint | `markdownlint-cli2` | All Markdown files |
| Link check | `lychee` | All Markdown files |
| Build and tests | `make`, `cc` and `python3` | `python3 tests/run_tests.py` |

The build job runs `make` (the course Makefile, which builds `bin/main` and
`bin/cable` with `-Wall`) and then `tests/run_tests.py`. The test script
compiles `src/*.c` itself with `-Wall -Wextra -Werror -O2` and the address and
undefined sanitizers, so a run also acts as a warning check and a memory-safety
check, and exits non-zero if the build fails or any scenario fails.

## Tests

`tests/run_tests.py` runs seven end-to-end scenarios through the
pseudo-terminal cable:

| Scenario | What it checks |
| --- | --- |
| `transfer_penguin` | `penguin.gif` arrives intact; 14 I frames sent and received; no retransmissions |
| `byte_stuffing` | 8192 bytes containing `0x7E` and `0x7D` arrive intact |
| `late_receiver` | the first SET is lost, exactly one 4 s alarm fires, SET is retransmitted, transfer succeeds |
| `no_receiver` | three SET attempts, three alarms, failure reported, no output file |
| `cable_cut` | the cable is cut after three frames for 4.5 s; retransmissions happen and the file is intact |
| `noise_rej` | one flipped byte gives a wrong `BCC2`, a `REJ`, a retransmission and an intact file |
| `blocked_ack_duplicate` | acknowledgements are blocked for 5 s; the receiver reports duplicate I frames and the file is intact |

The full run takes about 35 s, mostly waiting for the three real 4 s timeouts
(`late_receiver` and `no_receiver`) and the blocked acknowledgement window.

`tests/run_test1.sh` to `tests/run_test6.sh` are the original laboratory
scripts. They use the course cable (`bin/cable`) and need `socat` and
`/tmp/opencode`, so they are not run in CI; their logs are in `tests/logs/`.

## Repository hygiene

- The course slides and the laboratory guide are not published.
- Build output (`bin/main`, `bin/cable`), the generated
  `penguin-received.gif`, the prebuilt instrumented cable and the Python cache
  are ignored.
- The efficiency study keeps its scripts, data (`results.csv`, `summary.csv`),
  figures and report. The raw per-run logs of the efficiency runs (about 19 MB)
  and the compiled experiment binaries are not included; they can be
  regenerated with `run_experiments.py` on a Linux machine with `socat`.
- The personal repository has a clean history and does not include the group
  repository's history.

## Known limitations

- **Fixed timeout.** `main.c` passes 3 attempts and a 4 s timeout for every
  baud rate. At 1200 and 2400 bit/s a full 1003-byte frame takes longer than
  4 s, so the transfer fails; a timeout proportional to the frame time would
  fix it (see the efficiency report).
- **Exit status.** `applicationLayer` returns `void` in the course header, so
  `main` always exits 0 even when the transfer fails. The failure is reported
  in the log (`receiver finished (failure)`, `llOpenTx failed`, and so on).
- **One frame in flight.** Stop-and-Wait with modulo-2 numbering is simple and
  correct but wastes bandwidth on links with a large bandwidth-delay product.
- **Two roles, one direction.** Only the transmitter sends application data;
  the receiver never sends I frames.
- **Portability of the laboratory scripts.** They depend on `socat`, bash,
  `timeout` and `/tmp/opencode`, so they run on Linux. The Python harness is the
  portable path and is what CI and macOS use.
- **Efficiency harness.** `run_experiments.py` builds the instrumented
  binaries with `gcc` and drives the course cable, so it also needs Linux and
  `socat`.
