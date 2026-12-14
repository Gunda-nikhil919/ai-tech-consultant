#!/usr/bin/env bash
# One-command startup for the AI Tech Consultant.
#   ./run.sh          -> starts all three services
#   ./run.sh stop     -> stops them
#   ./run.sh status   -> health of each service
set -euo pipefail
cd "$(dirname "$0")"

PID_DIR=".run"
mkdir -p "$PID_DIR"
KB_PORT="${KB_PORT:-8000}"
INBOX_PORT="${INBOX_PORT:-3000}"
MTS_PORT="${MTS_PORT:-8010}"

# Use 127.0.0.1 (not localhost) to avoid IPv6 resolution hangs.
export KNOWLEDGE_BRAIN_URL="http://127.0.0.1:${KB_PORT}"

health() {
  curl -sf -m 3 "http://127.0.0.1:$1/health" >/dev/null 2>&1 && echo "up" || echo "down"
}

start() {
  echo "== AI Tech Consultant =="
  # Absolute path: subshells cd into task dirs before writing pids/logs.
  local run_dir
  run_dir="$(pwd)/$PID_DIR"
  mkdir -p "$run_dir"

  if [ "$(health $KB_PORT)" = "down" ]; then
    echo "[1/3] Knowledge Brain :$KB_PORT ..."
    (
      cd task1-knowledge-brain
      nohup python3 -m uvicorn app.main:app --host 0.0.0.0 --port "$KB_PORT" \
        > "$run_dir/kb.log" 2>&1 &
      echo $! > "$run_dir/kb.pid"
    )
  else
    echo "[1/3] Knowledge Brain :$KB_PORT already up"
  fi

  if [ "$(health $INBOX_PORT)" = "down" ]; then
    echo "[2/3] Inbox Agent     :$INBOX_PORT ..."
    (
      cd task2-inbox-agent
      nohup env PORT="$INBOX_PORT" npx tsx src/server.ts \
        > "$run_dir/inbox.log" 2>&1 &
      echo $! > "$run_dir/inbox.pid"
    )
  else
    echo "[2/3] Inbox Agent     :$INBOX_PORT already up"
  fi

  if [ "$(health $MTS_PORT)" = "down" ]; then
    echo "[3/3] Meeting to Scope:$MTS_PORT ..."
    (
      cd task3-meeting-to-scope
      nohup python3 -m uvicorn app.main:app --host 0.0.0.0 --port "$MTS_PORT" \
        > "$run_dir/mts.log" 2>&1 &
      echo $! > "$run_dir/mts.pid"
    )
  else
    echo "[3/3] Meeting to Scope:$MTS_PORT already up"
  fi

  sleep 4
  echo
  echo "Knowledge Brain    http://127.0.0.1:$KB_PORT  (docs: /docs)  [$(health $KB_PORT)]"
  echo "Inbox Agent        http://127.0.0.1:$INBOX_PORT               [$(health $INBOX_PORT)]"
  echo "Meeting to Scope   http://127.0.0.1:$MTS_PORT                 [$(health $MTS_PORT)]"
  echo
  echo "Tip: export ANTHROPIC_API_KEY=... before starting to leave mock mode."
}

stop() {
  for f in kb inbox mts; do
    if [ -f "$PID_DIR/$f.pid" ]; then
      kill "$(cat "$PID_DIR/$f.pid")" 2>/dev/null || true
      rm -f "$PID_DIR/$f.pid"
      echo "stopped $f"
    fi
  done
}

status() {
  echo "Knowledge Brain  :$KB_PORT [$(health $KB_PORT)]"
  echo "Inbox Agent      :$INBOX_PORT [$(health $INBOX_PORT)]"
  echo "Meeting to Scope :$MTS_PORT [$(health $MTS_PORT)]"
}

# Watchdog: restart any dead service. Runs forever (demo hardening).
watch() {
  echo "[watchdog] checking every 15s; Ctrl-C to stop"
  while true; do
    for pair in "kb:$KB_PORT" "inbox:$INBOX_PORT" "mts:$MTS_PORT"; do
      name="${pair%%:*}"; port="${pair##*:}"
      if [ "$(health "$port")" = "down" ]; then
        echo "[watchdog] $(date +%H:%M:%S) $name :$port down -> restarting"
        start >/dev/null 2>&1 || true
        sleep 5
      fi
    done
    sleep 15
  done
}

case "${1:-start}" in
  start) start ;;
  stop) stop ;;
  status) status ;;
  watch) start; watch ;;
  *) echo "usage: $0 [start|stop|status|watch]"; exit 1 ;;
esac
