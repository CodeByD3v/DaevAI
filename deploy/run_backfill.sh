#!/usr/bin/env bash
#
# Runs the whole historical backfill as ONE queue, one command at a time.
# (Backfills share Binance's per-IP request limit, so running two at once is
# no faster and only risks a ban.) Safe to start while main.py / the daevai
# service is collecting.
#
# Start it so it survives closing your SSH window:
#     setsid nohup bash deploy/run_backfill.sh >/dev/null 2>&1 &
# Watch it:
#     tail -f ~/backfill.log
#
# Every stage is database-first: stop it or rerun it any time and it only
# fetches what is missing. A rerun after a failure is the normal fix.
#
# Order is cheapest and most useful first. Rough time at our 1,200 requests per
# minute budget, all ~800 symbols, 1 year (an upper bound; young symbols need
# less):  4h 13 min | 1h 40 min | 15m 2.6 h | 5m 7.8 h | 1m 39 h, and the same
# again for each mark-price stage. The default queue is about 4 days.
#
# Settings (environment variables):
#   DAYS_BACK=365
#   STAGES="candles:4h candles:1h ..."   replace the default queue
#   IGNORE_DISK=1                        skip the free-disk check before each stage
#   MIN_FREE_STOP_GB=8                   stop the queue cleanly if free disk falls below this
#   CHECK_SECONDS=30                     how often disk is checked while a stage runs
#   LOG_FILE=~/backfill.log
#
# While a stage runs, a status line (free disk, available memory, swap in use) is
# written to the log every 10 minutes. On a 2 GB machine, if swap in use stays
# large, stop the queue (kill the script, or `pkill -f backfill_history`) and
# restart it later; finished work is kept.

set -uo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="$APP_DIR/.venv/bin/python"
DAYS_BACK="${DAYS_BACK:-365}"
LOG_FILE="${LOG_FILE:-$HOME/backfill.log}"
IGNORE_DISK="${IGNORE_DISK:-0}"
MIN_FREE_STOP_GB="${MIN_FREE_STOP_GB:-8}"
CHECK_SECONDS="${CHECK_SECONDS:-30}"
DEFAULT_STAGES="candles:4h candles:1h mark_price:1h candles:15m mark_price:15m candles:5m candles:1m mark_price:1m"
STAGES="${STAGES:-$DEFAULT_STAGES}"

# Free disk (GB) required before a stage starts: its own size plus room for the
# collector to keep growing. Rough upper bounds from our row-size measurements.
need_gb() {
  case "$1" in
    4h|1h) echo 5 ;;
    15m)   echo 10 ;;
    5m)    echo 25 ;;
    1m)    echo 75 ;;
    *)     echo 25 ;;
  esac
}

free_disk_gb() { df -BG --output=avail / | tail -1 | tr -dc '0-9'; }
mem_line() {
  awk '/MemAvailable/ {a=int($2/1024)} /SwapTotal/ {t=int($2/1024)} /SwapFree/ {f=int($2/1024)} END {printf "mem available %d MB, swap in use %d MB", a, t-f}' /proc/meminfo
}

child_pid=""
cleanup() { [[ -n "$child_pid" ]] && kill "$child_pid" 2>/dev/null; }
trap cleanup INT TERM

log() { printf '%s  %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" | tee -a "$LOG_FILE"; }

[[ -x "$PY" ]] || { echo "Cannot find $PY. Run deploy/setup_ec2.sh first." >&2; exit 1; }
[[ -f "$APP_DIR/tools/backfill_history.py" ]] || { echo "tools/backfill_history.py not found in $APP_DIR." >&2; exit 1; }

# Only one queue at a time.
exec 9>"${TMPDIR:-/tmp}/daevai-backfill.lock"
flock -n 9 || { echo "A backfill queue is already running (see $LOG_FILE)." >&2; exit 1; }

cd "$APP_DIR" || exit 1
done_list=(); failed_list=(); skipped_list=(); stopped_list=()
log "=== Backfill queue starting: $STAGES  (days back: $DAYS_BACK) ==="

for stage in $STAGES; do
  dtype="${stage%%:*}"
  tf="${stage##*:}"
  label="$dtype $tf"
  extra=()
  [[ "$dtype" == "mark_price" ]] && extra=(--data-type mark_price)

  if [[ "$IGNORE_DISK" != "1" ]]; then
    free_gb=$(df -BG --output=avail / | tail -1 | tr -dc '0-9')
    need=$(need_gb "$tf")
    if (( free_gb < need )); then
      log "SKIPPED $label: needs about ${need} GB free, only ${free_gb} GB available (enlarge the disk, or set IGNORE_DISK=1)"
      skipped_list+=("$label")
      continue
    fi
  fi

  log "--- START $label ---"
  "$PY" -u tools/backfill_history.py --symbols all --timeframe "$tf" --days-back "$DAYS_BACK" "${extra[@]}" >>"$LOG_FILE" 2>&1 &
  child_pid=$!
  waited=0; low_disk=0
  while kill -0 "$child_pid" 2>/dev/null; do
    sleep 1
    waited=$(( waited + 1 ))
    if (( waited % CHECK_SECONDS == 0 )); then
      free_gb=$(free_disk_gb)
      if (( free_gb < MIN_FREE_STOP_GB )); then
        log "!!! Free disk is ${free_gb} GB (limit ${MIN_FREE_STOP_GB} GB). Stopping $label to protect PostgreSQL."
        kill "$child_pid" 2>/dev/null
        low_disk=1
        break
      fi
    fi
    if (( waited % 600 == 0 )); then
      log "status [$label]: free disk $(free_disk_gb) GB, $(mem_line)"
    fi
  done
  wait "$child_pid" 2>/dev/null
  rc=$?
  child_pid=""
  if (( low_disk == 1 )); then
    log "--- STOPPED $label (disk low). Free some space or enlarge the volume, then rerun; finished work is kept. ---"
    stopped_list+=("$label")
    break
  elif (( rc == 0 )); then
    log "--- DONE  $label ---"
    done_list+=("$label")
  else
    log "--- FAILED $label (exit code $rc). Some pages could not be fetched; rerun the queue to fill them. ---"
    failed_list+=("$label")
  fi
done

log "=== Queue finished ==="
log "done:    ${done_list[*]:-none}"
log "failed:  ${failed_list[*]:-none}"
log "skipped: ${skipped_list[*]:-none}"
log "stopped: ${stopped_list[*]:-none}"
(( ${#failed_list[@]} + ${#skipped_list[@]} + ${#stopped_list[@]} == 0 )) || log "Rerun this script after fixing the cause; finished stages are quick no-ops."
if (( ${#stopped_list[@]} > 0 )); then exit 2; fi
exit $(( ${#failed_list[@]} > 0 ? 1 : 0 ))