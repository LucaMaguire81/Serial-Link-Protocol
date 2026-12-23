#!/usr/bin/env bash
# Test 6 - File Transfer with Duplicate Frames.
# Disables only the Rx -> Tx direction (RR frames) during the transfer.
# Uses tests/cable_directional.c, an instrumented copy of the cable that adds
# the "offrx"/"onrx" commands. The project's cable/cable.c is not modified.
set -u

cd "$(dirname "$0")/.."

mkdir -p tests/logs
rm -f /tmp/ttyS10 /tmp/ttyS11 penguin-received.gif /tmp/opencode/cable_cmd

test -x tests/cable_directional \
    || gcc -Wall -o tests/cable_directional tests/cable_directional.c

CABLE_PID=""
cleanup() {
    exec 3>&- 2>/dev/null
    [ -n "$CABLE_PID" ] && kill "$CABLE_PID" 2>/dev/null
    pkill -f 'socat.*ttyS1' 2>/dev/null
    rm -f /tmp/opencode/cable_cmd
}
trap cleanup EXIT

make >/dev/null

mkfifo /tmp/opencode/cable_cmd
./tests/cable_directional < /tmp/opencode/cable_cmd >tests/logs/test6_cable.log 2>&1 &
CABLE_PID=$!
exec 3>/tmp/opencode/cable_cmd

for _ in $(seq 1 30); do
    [ -e /tmp/ttyS10 ] && [ -e /tmp/ttyS11 ] && break
    sleep 0.2
done

./bin/main /tmp/ttyS11 9600 rx penguin-received.gif >tests/logs/test6_rx.log 2>&1 &
RX_PID=$!
sleep 1

./bin/main /tmp/ttyS10 9600 tx penguin.gif >tests/logs/test6_tx.log 2>&1 &
TX_PID=$!

sleep 1
echo "RX -> TX OFF (RR frames blocked)"
echo offrx >&3
sleep 5
echo "RX -> TX ON"
echo onrx >&3

wait "$TX_PID"
TX_RC=$?
wait "$RX_PID"
RX_RC=$?

echo quit >&3
exec 3>&-

echo "Tx exit code: $TX_RC"
echo "Rx exit code: $RX_RC"

echo "--- Duplicates seen by Rx ---"
grep "duplicate" tests/logs/test6_rx.log || true

DUP_COUNT=$(grep -c "duplicate" tests/logs/test6_rx.log)
RETX=$(grep "I retransmissions:" tests/logs/test6_tx.log | grep -oE '[0-9]+')
echo "Duplicates: $DUP_COUNT"
echo "I retransmissions observed: $RETX"

diff -s penguin.gif penguin-received.gif

if [ "$TX_RC" -eq 0 ] && [ "$RX_RC" -eq 0 ] \
   && [ "${DUP_COUNT:-0}" -ge 1 ] \
   && [ "${RETX:-0}" -ge 1 ] \
   && diff -q penguin.gif penguin-received.gif >/dev/null; then
    echo "TEST 6: PASS"
    exit 0
else
    echo "TEST 6: FAIL"
    exit 1
fi
