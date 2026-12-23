#!/usr/bin/env bash
# Test 2 - File Transfer after One Timeout.
# Starts Tx first, waits for one timeout, then starts Rx.
# The wait of 3 s is intentional: timeout is 4 s, so the first SET is lost,
# the alarm fires once, and the second SET is caught by the receiver.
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

( sleep 60; echo quit ) | ./bin/cable >tests/logs/test2_cable.log 2>&1 &
CABLE_PID=$!

for _ in $(seq 1 30); do
    [ -e /tmp/ttyS10 ] && [ -e /tmp/ttyS11 ] && break
    sleep 0.2
done

./bin/main /tmp/ttyS10 9600 tx penguin.gif >tests/logs/test2_tx.log 2>&1 &
TX_PID=$!

sleep 3

./bin/main /tmp/ttyS11 9600 rx penguin-received.gif >tests/logs/test2_rx.log 2>&1 &
RX_PID=$!

wait "$TX_PID"
TX_RC=$?
wait "$RX_PID"
RX_RC=$?

echo "Tx exit code: $TX_RC"
echo "Rx exit code: $RX_RC"
grep -E "alarmHandler|SET sent|no UA|connection established" tests/logs/test2_tx.log
diff -s penguin.gif penguin-received.gif

TIMEOUTS=$(grep -c "alarmHandler: alarm" tests/logs/test2_tx.log)
echo "Timeouts observed: $TIMEOUTS"

if [ "$TX_RC" -eq 0 ] && [ "$RX_RC" -eq 0 ] \
   && [ "$TIMEOUTS" -eq 1 ] \
   && diff -q penguin.gif penguin-received.gif >/dev/null; then
    echo "TEST 2: PASS"
    exit 0
else
    echo "TEST 2: FAIL"
    exit 1
fi
