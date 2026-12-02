#!/bin/bash
set -u
V=$1; MODE=$2; TAG=$3; DELAY=${4:-3}
BIN=/repro/$V
cd /repro/run
ulimit -c 0
export LD_LIBRARY_PATH=$BIN:/opt/folivox/lib/python3.11/site-packages/nvidia/nccl/lib
LOG=/repro/logs/$V-$MODE-$TAG.log
: > $LOG
echo "== $V $MODE $TAG delay=$DELAY ulimit-c=$(ulimit -c) $(date -u +%FT%TZ)"
echo "nvidia-smi used at start: $( (nvidia-smi --query-gpu=memory.used --format=csv,noheader || /usr/lib/wsl/lib/nvidia-smi --query-gpu=memory.used --format=csv,noheader) 2>/dev/null | head -1)"
if [ "$MODE" = busygdb ]; then
  gdb -q -batch -ex 'set pagination off' -ex 'set disable-randomization off' \
    -ex 'handle SIGTERM nostop noprint pass' -ex 'handle SIGPIPE nostop noprint pass' \
    -ex run -ex 'info threads' -ex 'thread apply all bt 40' \
    --args $BIN/audiocpp_server --config server.json --no-ui --log >> $LOG 2>&1 &
  GDB=$!
  PID=""
  for i in $(seq 1 100); do
    for p in /proc/[0-9]*; do [ "$(cat $p/comm 2>/dev/null)" = audiocpp_server ] && PID=${p#/proc/}; done
    [ -n "$PID" ] && break; sleep 0.1
  done
else
  $BIN/audiocpp_server --config server.json --no-ui --log >> $LOG 2>&1 &
  PID=$!
fi
if ! python3 ready.py; then echo "not ready"; kill -KILL $PID; wait $PID; echo "exit=$?"; exit 1; fi
echo "ready at $(date -u +%T)"
case $MODE in
  busy|busygdb)
    python3 post.py long.json > /repro/logs/$V-$MODE-$TAG.client 2>&1 &
    CPID=$!
    sleep $DELAY
    echo "client still waiting: $(kill -0 $CPID 2>/dev/null && echo yes || echo no)"
    echo "SIGTERM at $(date -u +%T.%N)"
    kill -TERM $PID ;;
  idle)
    sleep 2
    echo "SIGTERM at $(date -u +%T.%N)"
    kill -TERM $PID ;;
  finish)
    python3 post.py long.json > /repro/logs/$V-$MODE-$TAG.client 2>&1
    cat /repro/logs/$V-$MODE-$TAG.client
    echo "SIGTERM at $(date -u +%T.%N)"
    kill -TERM $PID ;;
esac
( sleep 60; kill -0 $PID 2>/dev/null && { echo "still alive 60 s after SIGTERM: SIGKILL"; kill -KILL $PID; } ) &
WD=$!
if [ "$MODE" = busygdb ]; then wait $GDB; RC=$?; echo "gdb exit=$RC"; grep -E "Program (received|terminated)|exited (normally|with)" $LOG | head -3; else wait $PID; RC=$?; fi
kill $WD 2>/dev/null
echo "exit=$RC at $(date -u +%T.%N)"
[ -n "${CPID:-}" ] && { wait $CPID; cat /repro/logs/$V-$MODE-$TAG.client; }
ls /repro/run | grep -c '^core' | sed 's/^/core files in cwd: /'
