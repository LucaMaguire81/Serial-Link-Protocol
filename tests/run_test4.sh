#!/usr/bin/env bash
# Test 4 - File Transfer with Retransmissions.
# Starts Rx, then Tx, disables the cable for a few seconds mid-transfer,
# re-enables it, and checks file integrity and retransmission statistics.
set -u

cd "$(dirname "$0")/.."

mkdir -p tests/logs
rm -f /tmp/ttyS10 /tmp/ttyS11 penguin-received.gif /tmp/opencode/cable_cmd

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
./bin/cable < /tmp/opencode/cable_cmd >tests/logs/test4_cable.log 2>&1 &
CABLE_PID=$!
exec 3>/tmp/opencode/cable_cmd

for _ in $(seq 1 30); do
    [ -e /tmp/ttyS10 ] && [ -e /tmp/ttyS11 ] && break
    sleep 0.2
done

./bin/main /tmp/ttyS11 9600 rx penguin-received.gif >tests/logs/test4_rx.log 2>&1 &
RX_PID=$!
sleep 1

./bin/main /tmp/ttyS10 9600 tx penguin.gif >tests/logs/test4_tx.log 2>&1 &
TX_PID=$!

sleep 1
echo "OFF (cable disconnected)"
echo off >&3
sleep 4
echo "ON (cable reconnected)"
echo on >&3

wait "$TX_PID"
TX_RC=$?
wait "$RX_PID"
RX_RC=$?

echo quit >&3
exec 3>&-

echo "Tx exit code: $TX_RC"
echo "Rx exit code: $RX_RC"

RETX=$(grep "I retransmissions:" tests/logs/test4_tx.log | grep -oE '[0-9]+')
echo "I retransmissions observed: $RETX"
grep -E "alarmHandler|REJ received|no valid acknowledgement" tests/logs/test4_tx.log
diff -s penguin.gif penguin-received.gif

if [ "$TX_RC" -eq 0 ] && [ "$RX_RC" -eq 0 ] \
   && [ "${RETX:-0}" -ge 1 ] \
   && diff -q penguin.gif penguin-received.gif >/dev/null; then
    echo "TEST 4: PASS"
    exit 0
else
    echo "TEST 4: FAIL"
    exit 1
fi
