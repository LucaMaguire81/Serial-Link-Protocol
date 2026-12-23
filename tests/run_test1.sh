#!/usr/bin/env bash
# Test 1 - File Transfer over the virtual cable.
# Starts Rx first, then Tx, waits, and checks file integrity.
set -u

cd "$(dirname "$0")/.."

mkdir -p tests/logs
rm -f /tmp/ttyS10 /tmp/ttyS11 penguin-received.gif

CABLE_PID=""
cleanup() {
    [ -n "$CABLE_PID" ] && kill "$CABLE_PID" 2>/dev/null
    pkill -f 'socat.*ttyS1' 2>/dev/null
}
trap cleanup EXIT

make >/dev/null

( sleep 60; echo quit ) | ./bin/cable >tests/logs/test1_cable.log 2>&1 &
CABLE_PID=$!

for _ in $(seq 1 30); do
    [ -e /tmp/ttyS10 ] && [ -e /tmp/ttyS11 ] && break
    sleep 0.2
done

./bin/main /tmp/ttyS11 9600 rx penguin-received.gif >tests/logs/test1_rx.log 2>&1 &
RX_PID=$!
sleep 1

timeout 60 ./bin/main /tmp/ttyS10 9600 tx penguin.gif >tests/logs/test1_tx.log 2>&1
TX_RC=$?

wait "$RX_PID"
RX_RC=$?

echo "Tx exit code: $TX_RC"
echo "Rx exit code: $RX_RC"
diff -s penguin.gif penguin-received.gif

if [ "$TX_RC" -eq 0 ] && [ "$RX_RC" -eq 0 ] && diff -q penguin.gif penguin-received.gif >/dev/null; then
    echo "TEST 1: PASS"
    exit 0
else
    echo "TEST 1: FAIL"
    exit 1
fi
