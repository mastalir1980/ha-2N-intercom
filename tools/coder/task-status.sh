#!/usr/bin/env bash
# ha2n-task-status — what the headless coder is doing / did. Read-only. Installed as /usr/local/bin/ha2n-task-status.
#   ha2n-task-status            latest run: status + last log lines
#   ha2n-task-status <run-id>   that run
#   ha2n-task-status --list     last 10 runs, one line each
#   ha2n-task-status --close-json <run-id>   the closing result of a --task-stdin run (close.json), for the caller to record
#   ha2n-task-status --pending-close         finished --task-stdin runs whose PR is not merged yet: run id, key, status, PR
#   ha2n-task-status --can-start             may Hermes start the next Jira issue now? "yes" (exit 0) or "no <reason>" (exit 1)
set -uo pipefail
# HA2N_CODER_TEST_ROOT is for the hermetic tests only (sudo's env_reset strips it in production).
RUNS="${HA2N_CODER_TEST_ROOT:-}/var/lib/ha2n-coder/runs"
BASE="${HA2N_CODER_TEST_ROOT:-}/var/lib/ha2n-coder"
CFG="${HA2N_CODER_TEST_ROOT:-}/etc/ha2n-coder"
COST="${HA2N_CODER_TEST_ROOT:-}/var/lib/ha2n-coder/cost.csv"   # written by run-task.sh, columns: time,run,task,label,model,effort,ai_credits,tokens_in,tokens_out,duration
credits() {  # total AI credits of one run, "-" when nothing is logged
  [ -r "$COST" ] || { printf -- "-"; return; }
  awk -F, -v r="$1" 'NR>1 && $2==r {s+=$7; n++} END {if (n) printf "%.2f", s; else printf "-"}' "$COST"
}
if [ "${1:-}" = "--can-start" ]; then
  # Hermes' automatic start (README "Automatický start z Jiry"). Only local state: the same kill switch, lock and
  # daily limit as run-task.sh (start_next, snapshot_accept); never backlog, git or gh. The run itself checks again.
  [ "$#" = 1 ] || { echo "usage: ha2n-task-status --can-start" >&2; exit 2; }
  [ -e "$CFG/autostart" ] || { echo "no autostart is off"; exit 1; }
  max=3
  if [ -e "$CFG/max-runs-per-day" ]; then
    max="$(tr -d '[:space:]' < "$CFG/max-runs-per-day" 2>/dev/null)"
    [[ "$max" =~ ^[0-9]+$ ]] || { echo "no invalid /etc/ha2n-coder/max-runs-per-day"; exit 1; }
  fi
  # a separate fd in a subshell: the probe lock is released at once (">>" never truncates the lock file)
  ( flock -n 9 ) 9>>"$BASE/run.lock" 2>/dev/null || { echo "no a task is running"; exit 1; }
  recent=0
  [ -d "$RUNS" ] && recent="$(find "$RUNS" -mindepth 2 -maxdepth 2 -name next.marker -mmin -1440 | wc -l | tr -d ' ')"
  [ "$recent" -lt "$max" ] || { echo "no daily limit reached: $recent autostarted runs in the last 24 h (max $max)"; exit 1; }
  echo "yes"; exit 0
fi
if [ "${1:-}" = "--list" ]; then
  for d in $(ls -1d "$RUNS"/2* 2>/dev/null | sort | tail -10); do
    mark=""; [ -e "$d/next.marker" ] && mark="auto"   # counts toward the daily limit (--next, --task-stdin)
    printf '%-32s %-8s %-5s %9s cr  %s\n' "$(basename "$d")" "$(sed -n 's/^state=//p' "$d/status" 2>/dev/null)" \
      "$mark" "$(credits "$(basename "$d")")" "$(sed -n 's/^message=//p' "$d/status" 2>/dev/null | cut -c1-80)"
  done; exit 0
fi
if [ "${1:-}" = "--pending-close" ]; then
  for d in $(ls -1d "$RUNS"/2* 2>/dev/null | sort); do
    [ -f "$d/close.json" ] || continue
    python3 - "$d/close.json" "$(basename "$d")" <<'PY' || true
import json, sys
try:
    result = json.load(open(sys.argv[1], encoding="utf-8"))
except (OSError, ValueError):
    sys.exit(0)
if result.get("merged") is False:
    print(sys.argv[2], result.get("key", ""), result.get("status", ""), result.get("pr", ""), sep="\t")
PY
  done; exit 0
fi
if [ "${1:-}" = "--close-json" ]; then
  RUN="${2:-}"
  [[ "$RUN" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "usage: ha2n-task-status --close-json <run-id>" >&2; exit 2; }
  [ -f "$RUNS/$RUN/close.json" ] || { echo "no close.json for run $RUN" >&2; exit 1; }
  cat "$RUNS/$RUN/close.json"; exit 0
fi
RUN="${1:-latest}"
[[ "$RUN" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "bad run id" >&2; exit 2; }
D="$RUNS/$RUN"; [ -f "$D/status" ] || { echo "no such run: $RUN" >&2; exit 1; }
RUN_ID="$(basename "$(readlink -f "$D")")"   # "latest" is a symlink; cost.csv has the real run id
cat "$D/status"
if [ -r "$COST" ] && awk -F, -v r="$RUN_ID" 'NR>1 && $2==r {f=1} END {exit !f}' "$COST"; then
  echo "--- cost per Copilot call (label, model, effort, AI credits, tokens in/out, duration)"
  awk -F, -v r="$RUN_ID" 'NR>1 && $2==r {printf "%-12s %-18s %-7s %8s cr  %s / %s  %s\n", $4, $5, $6, $7, $8, $9, $10}' "$COST"
  echo "total: $(credits "$RUN_ID") AI credits"
fi
echo "--- last log lines"; tail -15 "$D/run.log" 2>/dev/null
