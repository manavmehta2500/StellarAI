#!/bin/bash
# Long vision-training queue (developer helper, Linux/macOS).
#
# Trains the three profiles in rounds, resuming each one from its own checkpoint, and commits
# every finished profile so a fresh checkout can pick the work up again. Cerix, the largest
# profile, always receives the biggest share of a round.
#
#   bash tools/train_queue.sh                 # up to MAX_HOURS (default 8) of training
#   MAX_HOURS=2 ROUNDS=1 bash tools/train_queue.sh
#   touch /home/user/STOP_TRAINING             # stop after the current profile
#
# Windows users should use train_vision.cmd / continue_vision.cmd instead; those run below
# normal priority and pause while Roblox Player or Studio is open.
set -u
cd "$(dirname "$0")/.." || exit 1
PY=${PY:-/home/user/.venv/bin/python}
LOG=${LOG:-/home/user/vision_queue.log}
STOP=${STOP:-/home/user/STOP_TRAINING}
MAX_HOURS=${MAX_HOURS:-8}
ROUNDS=${ROUNDS:-6}
GIT_NAME=${GIT_NAME:-Arena Agent}
GIT_MAIL=${GIT_MAIL:-agent@arena.ai}
START=$(date +%s)

log() { echo "[$(date '+%H:%M:%S')] $*" | tee -a "$LOG"; }
elapsed_hours() { echo $(( ($(date +%s) - START) / 3600 )); }

log "queue start: max ${MAX_HOURS}h, ${ROUNDS} round(s), stop file $STOP"

keep() {  # commit the checkpoint so the next sandbox can resume from it
  local profile=$1
  git add -A "vision_models/$profile" docs README.md TRAINING_V2.md VISION_TRAINING_REPORT.md 2>/dev/null
  git add -A 2>/dev/null
  if git diff --cached --quiet; then
    log "$profile: nothing new to commit"
    return 0
  fi
  git -c user.name="$GIT_NAME" -c user.email="$GIT_MAIL" commit -q -m "Vision training: $profile checkpoint and logs" \
    && log "$profile: committed checkpoint" || log "$profile: commit failed (continuing)"
}

run_profile() {  # $1 profile, $2 new steps
  if [ -f "$STOP" ]; then log "stop file found, not training $1"; return 1; fi
  if [ "$(elapsed_hours)" -ge "$MAX_HOURS" ]; then log "wall-clock cap reached"; return 1; fi
  log "training $1 (+$2 steps)"
  "$PY" -u train_vision_v2.py --profile "$1" --resume --steps "$2" \
      --batch-size 8 --accumulate 2 --val-every 250 --val-batches 15 --log-every 20 >> "$LOG" 2>&1
  local rc=$?
  log "$1 finished (exit $rc)"
  [ "$rc" -eq 0 ] && keep "$1"
  return 0
}

round=1
while [ ! -f "$STOP" ] && [ "$round" -le "$ROUNDS" ]; do
  scale=$(awk -v r="$round" 'BEGIN{printf "%.2f", 1.0 + 0.35*(r-1)}')
  celeron=$(awk -v s="$scale" 'BEGIN{printf "%d", 500*s}')
  basite=$(awk -v s="$scale" 'BEGIN{printf "%d", 800*s}')
  cerix=$(awk -v s="$scale" 'BEGIN{printf "%d", 1200*s}')
  log "=== round $round: celeron +$celeron, basite +$basite, cerix +$cerix ==="
  run_profile celeron "$celeron" || break
  run_profile basite  "$basite"  || break
  run_profile cerix   "$cerix"   || break
  round=$((round + 1))
done

log "queue done"
"$PY" evaluate_vision_v2.py --count 12 --tag-report >> "$LOG" 2>&1 || true
log "evaluation written to $LOG and VISION_EVAL_V2.json"
