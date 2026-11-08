#!/bin/bash
# Cerix-focused continuation: the largest profile, trained in short chunks.
#
#   bash tools/cerix_chunks.sh          # 8 hours or until /home/user/STOP_TRAINING
#   CHUNK=400 MAX_HOURS=2 bash tools/cerix_chunks.sh
#
# Every chunk resumes from the profile's own checkpoint, and the checkpoint is committed after
# each one, so a sandbox reset or a kill costs at most one chunk (~20-40 minutes) of work.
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

log "$PROFILE chunks of $CHUNK steps, max ${MAX_HOURS}h, stop file $STOP"
round=0
while [ ! -f "$STOP" ]; do
  if [ $(( ($(date +%s) - START) / 3600 )) -ge "$MAX_HOURS" ]; then log "wall-clock cap reached"; break; fi
  round=$((round + 1))
  log "== $PROFILE chunk $round (+$CHUNK steps)"
  "$PY" -u train_vision_v2.py --profile "$PROFILE" --resume --steps "$CHUNK" \
      --batch-size 8 --accumulate 2 --val-every 250 --val-batches 15 --log-every 20 >> "$LOG" 2>&1
  rc=$?
  log "$PROFILE chunk $round exit $rc"
  [ "$rc" -ne 0 ] && break
  git add -A "vision_models/$PROFILE" >> "$LOG" 2>&1
  if ! git diff --cached --quiet; then
    git -c user.name="${GIT_NAME:-Arena Agent}" -c user.email="${GIT_MAIL:-agent@arena.ai}" \
        commit -q -m "Vision training: $PROFILE checkpoint and logs" \
      && log "$PROFILE: committed" || log "$PROFILE: commit failed"
  fi
done
log "$PROFILE chunks done after $round round(s)"
