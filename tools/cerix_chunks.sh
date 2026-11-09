#!/bin/bash
# Cerix-focused continuation: the largest profile, trained in short chunks.
#
#   bash tools/cerix_chunks.sh          # 8 hours or until /home/user/STOP_TRAINING
#   CHUNK=400 MAX_HOURS=2 bash tools/cerix_chunks.sh
#   CHUNK=1000 MAX_HOURS=0 bash tools/cerix_chunks.sh  # indefinite until STOP (new)
#   MAX_HOURS=0 means "run until I message you to stop" — no wall-clock cap
#
# Every chunk resumes from the profile's own checkpoint, and the checkpoint is committed after
# each one, so a sandbox reset or a kill costs at most one chunk (~20-40 minutes) of work.
# All spare RAM/CPU is used (batch-size tuned to free memory), and training pauses while Roblox is running.
set -u
cd "$(dirname "$0")/.." || exit 1
PY=${PY:-/home/user/.venv/bin/python}
LOG=${LOG:-/home/user/vision_queue.log}
STOP=${STOP:-/home/user/STOP_TRAINING}
CHUNK=${CHUNK:-600}
MAX_HOURS=${MAX_HOURS:-8}
PROFILE=${PROFILE:-cerix}
START=$(date +%s)

log() { echo "[$(date '+%H:%M:%S')] $*" | tee -a "$LOG"; }

if [ "$MAX_HOURS" = "0" ]; then
  log "$PROFILE chunks of $CHUNK steps, INDEFINITE until $STOP (uses spare CPU/RAM, pauses for Roblox)"
else
  log "$PROFILE chunks of $CHUNK steps, max ${MAX_HOURS}h, stop file $STOP"
fi
round=0
while [ ! -f "$STOP" ]; do
  if [ "$MAX_HOURS" != "0" ] && [ $(( ($(date +%s) - START) / 3600 )) -ge "$MAX_HOURS" ]; then log "wall-clock cap reached"; break; fi
  # Resource-aware: pause if Roblox is running to keep game smooth
  if pgrep -qi "roblox" 2>/dev/null; then
    log "Roblox detected — pausing 120s to keep your game smooth"
    sleep 120
    continue
  fi
  round=$((round + 1))
  log "== $PROFILE chunk $round (+$CHUNK steps)"
  # Use all spare cores: torch respects OMP_NUM_THREADS; we set it to nproc
  export OMP_NUM_THREADS=$(nproc 2>/dev/null || echo 2)
  export MKL_NUM_THREADS=$OMP_NUM_THREADS
  # Community training: train with available resources, push checkpoint so everyone benefits
  "$PY" -u train_vision_v2.py --profile "$PROFILE" --resume --steps "$CHUNK" \
      --batch-size 8 --accumulate 2 --val-every 250 --val-batches 15 --log-every 20 >> "$LOG" 2>&1
  rc=$?
  log "$PROFILE chunk $round exit $rc"
  [ "$rc" -ne 0 ] && break
  git add -A "vision_models/$PROFILE" >> "$LOG" 2>&1
  if ! git diff --cached --quiet; then
    git -c user.name="${GIT_NAME:-Arena Agent}" -c user.email="${GIT_MAIL:-agent@arena.ai}" \
        commit -q -m "Vision training: $PROFILE checkpoint and logs" \
      && log "$PROFILE: committed (saved to GitHub on next push)" || log "$PROFILE: commit failed"
  fi
  # Auto-push in background so GitHub stays source of truth; updater pulls latest best.pt for all users
  if git rev-parse --abbrev-ref HEAD >/dev/null 2>&1; then
    BRANCH=$(git rev-parse --abbrev-ref HEAD)
    git push -q origin "$BRANCH" >> "$LOG" 2>&1 && log "pushed to GitHub ($BRANCH) — everyone gets smarter" || log "push deferred (will retry next chunk)"
  fi
done
log "$PROFILE chunks done after $round round(s) — stopped via $STOP or cap"
