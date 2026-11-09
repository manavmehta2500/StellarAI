#!/bin/bash
# Commit and push vision checkpoints while a long training run is in progress.
#
# The sandbox this project is trained in is reset periodically, and a reset wipes the working
# tree and any running process. Only what has been pushed to origin survives. Committing a
# checkpoint at the *end* of a run is therefore not enough: a reset twenty minutes in loses the
# work. This loop pushes whatever the trainer has written so far, and it is harmless to run
# alongside the trainer because it only ever commits files under vision_models/.
#
#   bash tools/checkpoint_commit.sh            # every 20 minutes, until /home/user/STOP_TRAINING
#   INTERVAL=600 bash tools/checkpoint_commit.sh
set -u
cd "$(dirname "$0")/.." || exit 1
INTERVAL=${INTERVAL:-1200}
STOP=${STOP:-/home/user/STOP_TRAINING}
LOG=${LOG:-/home/user/checkpoint_commit.log}
BRANCH=$(git rev-parse --abbrev-ref HEAD)

log() { echo "[$(date '+%H:%M:%S')] $*" | tee -a "$LOG"; }
log "checkpoint committer on $BRANCH, every ${INTERVAL}s"

while [ ! -f "$STOP" ]; do
  sleep "$INTERVAL"
  [ -f "$STOP" ] && break
  # Training logs are worth keeping, checkpoints are the point.
  git add -A vision_models >>"$LOG" 2>&1
  if git diff --cached --quiet; then
    continue
  fi
  if git -c user.name="${GIT_NAME:-Arena Agent}" -c user.email="${GIT_MAIL:-agent@arena.ai}" \
       commit -q -m "Vision training: checkpoint and log snapshot" >>"$LOG" 2>&1; then
    if git push -q origin "$BRANCH" >>"$LOG" 2>&1; then
      log "pushed $(git rev-parse --short HEAD)"
    else
      log "push failed; commit kept locally as $(git rev-parse --short HEAD)"
    fi
  else
    log "commit failed"
  fi
done
log "checkpoint committer stopped"
