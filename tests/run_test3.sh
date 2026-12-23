#!/usr/bin/env bash
# Test 3 - File Transfer without a Receiver.
# Starts only the transmitter; no receiver is ever started.
# Expected: 3 SET attempts, 3 timeouts, then failure. No received file.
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

( sleep 40; echo quit ) | ./bin/cable >tests/logs/test3_cable.log 2>&1 &
CABLE_PID=$!

for _ in $(seq 1 30); do
    [ -e /tmp/ttyS10 ] && [ -e /tmp/ttyS11 ] && break
    sleep 0.2
done

echo "A arrancar apenas o transmissor (sem recetor)..."
START=$(date +%s)
timeout 30 ./bin/main /tmp/ttyS10 9600 tx penguin.gif >tests/logs/test3_tx.log 2>&1
TX_RC=$?
END=$(date +%s)

echo "Tx exit code: $TX_RC (nota: o main devolve sempre 0)"
echo "Duration: $((END-START)) s"

SET_COUNT=$(grep -c "SET sent" tests/logs/test3_tx.log)
ALARM_COUNT=$(grep -c "alarmHandler: alarm" tests/logs/test3_tx.log)
FAILED=$(grep -c "failed after 3 attempts" tests/logs/test3_tx.log)

echo "SET sent:    $SET_COUNT (esperado 3)"
echo "Timeouts:    $ALARM_COUNT (esperado 3)"
echo "Failure log: $FAILED (esperado 1)"

if [ "$SET_COUNT" -eq 3 ] && [ "$ALARM_COUNT" -eq 3 ] && [ "$FAILED" -eq 1 ] \
   && [ ! -e penguin-received.gif ]; then
    echo "TEST 3: PASS"
    exit 0
else
    echo "TEST 3: FAIL"
    exit 1
fi
