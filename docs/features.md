# Features

A reliable file transfer over an unreliable serial link: a data-link protocol
with framing, error detection, acknowledgements and retransmissions, plus an
application layer on top that sends one file from a transmitter to a receiver.

## Link layer

### Frame format

Every frame starts and ends with `FLAG = 0x7E` and shares the header
`F A C BCC1`.

| Frame | Layout |
| --- | --- |
| I (Information) | `F A C BCC1 <stuffed data + BCC2> F` |
| S/U (SET, UA, DISC, RR, REJ) | `F A C BCC1 F` |

- `A` is the address (`0x03` from the transmitter, `0x01` from the receiver).
- `BCC1 = A ^ C`; `BCC2` is the XOR of the original payload octets.

### Control values

| Meaning | `C` | Meaning | `C` |
| --- | --- | --- | --- |
| I, Ns = 0 | `0x00` | RR, N(r) = 0 | `0xAA` |
| I, Ns = 1 | `0x80` | RR, N(r) = 1 | `0xAB` |
| SET | `0x03` | REJ, N(r) = 0 | `0x54` |
| UA | `0x07` | REJ, N(r) = 1 | `0x55` |
| DISC | `0x0B` | | |

### Byte stuffing

Applied to the payload and `BCC2` before transmission:

- `0x7E` becomes `0x7D 0x5E`
- `0x7D` becomes `0x7D 0x5D`

The receiver destuffs while reading. The error checks always run on the
original octets.

### Stop-and-Wait ARQ

- The transmitter sends one I frame and waits for `RR` (accepted) or `REJ`
  (rejected) before sending the next one.
- Modulo-2 sequence numbers (`Ns` in I frames, `N(r)` in RR and REJ) tell new
  frames from duplicates.
- A `SIGALRM` timer implements the retransmission timeout. SET, DISC and I
  frames are retransmitted up to `nRetransmissions` attempts in total (3 in
  `main.c`, with a 4 s timeout).
- Reception rules:

| Situation | Action |
| --- | --- |
| Wrong `BCC1` | Ignore the frame silently. |
| Expected `Ns`, `BCC2` valid | Accept the data, send `RR(N(r) = Ns ^ 1)`. |
| Expected `Ns`, `BCC2` wrong | Discard the data, send `REJ(N(r) = Ns)`. |
| Unexpected `Ns` (duplicate) | Discard the data, send `RR` for the expected frame. |

### Statistics

Closing the connection prints the counters: I frames sent and received,
retransmissions, and payload octets sent and received.

## Application layer

Only the transmitter generates packets, and each packet fits in one I frame
(`MAX_PAYLOAD_SIZE = 1000` octets).

- **START** (`C = 1`) and **END** (`C = 3`) control packets carry TLV triplets:
  file size (`T = 0`, 4 octets, big endian) and file name (`T = 1`).
- **DATA** (`C = 2`) packets are `C | L2 | L1 | payload`, up to 997 octets of
  file per packet.

Transmitter flow: `llOpenTx`, send START, send every DATA packet, send END,
`llCloseTx` (which prints the statistics). Receiver flow: `llOpenRx`, create
the output file and append DATA until END, check the received size against the
announced size, `llCloseRx`. The file name given on the command line is used
for the received file; the name in START is the fallback.

## Command line

```text
./bin/main <serialPort> <baudRate> tx|rx <filename>
```

Rates accepted: 1200, 1800, 2400, 4800, 9600, 19200, 38400, 57600 and 115200.

## Test harness

`tests/run_tests.py` covers seven scenarios without needing `socat` or a
physical port:

1. transfer of `penguin.gif`, byte-for-byte comparison and counters;
2. an 8192-byte payload that contains `0x7E` and `0x7D` in every position
   (byte stuffing);
3. the receiver starts late: at least one SET timeout, retransmission, transfer
   intact;
4. no receiver: three SET attempts, three alarms, failure reported;
5. the cable is cut in the middle of the transfer: retransmissions and an
   intact file;
6. one byte is flipped on the cable: wrong `BCC2`, `REJ`, retransmission and an
   intact file;
7. acknowledgements are blocked for a while: duplicate I frames at the receiver
   and an intact file.

The original laboratory scripts (`tests/run_test1.sh` to `run_test6.sh`) use the
course cable and `socat`; their logs are in `tests/logs/`.

## Efficiency study

`tests/efficiency/` characterises the protocol: efficiency `S = R / C` measured
with a 4096-byte file and three repetitions per point while varying baud rate,
propagation delay, fragment size and bit error rate. The study is in
`tests/efficiency/Lucas_Tavares_Pedro_Ribeiro_Lab1_Report.pdf` (with
`report.html`, `results.csv` and `summary.csv`). Main findings:

- for 4800 to 57600 bit/s, `S` stays between 0.73 and 0.75, limited by the
  8-N-1 format, frame headers and acknowledgements;
- at 1200 and 2400 bit/s the transfer fails because one 1003-byte frame takes
  longer than the fixed 4 s timeout; the adapted model predicts this, the ideal
  model does not;
- a 100 ms propagation delay lowers `S` to 0.54, a 100-byte fragment to 0.67
  and a bit error rate of 10^-5 to 0.61 (one retransmission per transfer costs
  around 0.14 of efficiency because of the fixed timeout).
