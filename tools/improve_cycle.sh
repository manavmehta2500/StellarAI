#!/bin/bash
# Stellar hourly improve cycle — runs until /home/user/STOP_TRAINING exists ("stop" from user).
#
#   PY=/home/user/StellarAI/.venv/bin/python bash tools/improve_cycle.sh
#   touch /home/user/STOP_TRAINING        # stop after the current phase
#
# Every hour:
#   Phase 1 (~10 min) TEST   — tools/self_test.py prompts the AI like a user (greetings, maths,
#                              facts, jokes, Roblox help, streaming order, UI checks) and writes
#                              reports/self_test-*.md; failures are the fix-list.
#   Phase 2 (~50 min) IMPROVE — trains the language model (more tokens) and Cerix vision, in
#                              short chunks so checkpoints land often. Smarter replies/coding
#                              come from this training plus curated answers added from failures.
#   Phase 3 SAVE              — commits checkpoints + reports and pushes to GitHub automatically,
#                              so a sandbox reset loses nothing. Code changes still go via PR+CI.
#
# Uses spare CPU only: nice -n 19, and pauses while Roblox is running.
set -u
cd "$(dirname "$0")/.." || exit 1
PY=${PY:-/home/user/StellarAI/.venv/bin/python}
STOP=${STOP:-/home/user/STOP_TRAINING}
LOG=${LOG:-/home/user/StellarAI/improve_cycle.log}
BRANCH=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "?")
log() { echo "[$(date '+%F %T')] $*" | tee -a "$LOG"; }

save() {  # $1 message — checkpoints + reports only; code changes go through PR/CI as usual
  git add -A vision_models model.pt reports >>"$LOG" 2>&1
  if git diff --cached --quiet; then log "save: nothing new"; return 0; fi
  git -c user.name="${GIT_NAME:-Arena Agent}" -c user.email="${GIT_MAIL:-agent@arena.ai}" \
      commit -q -m "$1" >>"$LOG" 2>&1 \
    && git push -q origin "$BRANCH" >>"$LOG" 2>&1 \
    && log "save: pushed to GitHub ($BRANCH)" || log "save: commit/push deferred (kept locally)"
}

log "improve cycle started on $BRANCH — INDEFINITE until $STOP"
cycle=0
while [ ! -f "$STOP" ]; do
  cycle=$((cycle + 1))
  log "=== cycle $cycle: phase 1/3 TEST (up to 10 min) ==="
  timeout 600 "$PY" -u tools/self_test.py >>"$LOG" 2>&1 \
    && log "self-test: all passed" || log "self-test: failures recorded in reports/LATEST.md (fix-list)"
  save "Self-test report (cycle $cycle)"
  [ -f "$STOP" ] && break

  log "=== cycle $cycle: phase 2/3 IMPROVE (language tokens, ~20 min) ==="
  if pgrep -qi roblox 2>/dev/null; then log "Roblox running — skipping training this cycle"; else
    nice -n 19 timeout 1200 "$PY" -u train.py --resume --steps 600 >>"$LOG" 2>&1 \
      && log "language training chunk done" || log "language training chunk ended (timeout/exit $?)"
  fi
  [ -f "$STOP" ] && break

  log "=== cycle $cycle: phase 2/3 IMPROVE (Cerix vision, ~25 min) ==="
  if pgrep -qi roblox 2>/dev/null; then log "Roblox running — skipping vision this cycle"; else
    nice -n 19 "$PY" -u train_vision_v2.py --profile cerix --resume --minutes 25 \
        --batch-size 8 --accumulate 2 --val-every 250 --val-batches 15 --log-every 20 >>"$LOG" 2>&1 \
      && log "cerix training chunk done" || log "cerix training chunk ended (exit $?)"
  fi

  log "=== cycle $cycle: phase 3/3 SAVE ==="
  save "Training checkpoints + self-test reports (cycle $cycle)"
done
log "improve cycle stopped after $cycle cycle(s) via $STOP"
