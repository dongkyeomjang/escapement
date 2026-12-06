#!/usr/bin/env bash
# Supervisor for an unattended Claude Code run that survives logout and agent crashes.
#
# No terminal session is kept alive. This script is started detached (see the
# usage block), and it calls the headless CLI (`claude -p`) again and again
# until the status file says the work is finished. Each call starts with an
# empty context: the only state carried between calls is the status file and
# the git history, so a call that dies (API error, context limit, OOM, reboot
# of the CLI) costs one step, not the run.
#
# Status file protocol (the agent writes it, this script only reads it):
#   STATE: <PREP|PREREG_DONE|MEASURING|JUDGED|REPORTING|DONE|STOPPED> [free text]
#   DRIVER_PID: <pid>      (while STATE is MEASURING: the detached measurement driver)
# The last STATE: line and the last DRIVER_PID: line are the current ones.
#
# While STATE is MEASURING and the driver is alive, the CLI is not called at all
# -- nothing to decide, no tokens spent.
#
# usage (from the repository root, on the branch the work happens on):
#   setsid nohup tools/unattended_agent.sh \
#       --status docs/research/gpu/G11_STATUS.md \
#       --prompt-file docs/research/G11_UNATTENDED_PROMPT.md \
#       --allow-push gpu-a6000 \
#       > "$HOME/g11_supervisor.log" 2>&1 < /dev/null &
#
# A supervisor that was killed outright leaves its lock behind; remove it with
#   rmdir "$HOME/unattended_agent_logs/<status file name>.lock"
#
# --allow-push <branch> is the user's own authorisation to push that one branch
# (never forced, never another branch). Without it the agent is told to commit
# locally only.
set -uo pipefail

STATUS="" PROMPT_FILE="" PUSH_BRANCH="" MAX_CALLS=40 STALL_LIMIT=3 CALL_TIMEOUT_S=14400
CLAUDE_BIN="${CLAUDE_BIN:-claude}"
while [ $# -gt 0 ]; do
  case "$1" in
    --status) STATUS="$2"; shift 2 ;;
    --prompt-file) PROMPT_FILE="$2"; shift 2 ;;
    --allow-push) PUSH_BRANCH="$2"; shift 2 ;;
    --max-calls) MAX_CALLS="$2"; shift 2 ;;
    --stall-limit) STALL_LIMIT="$2"; shift 2 ;;
    --call-timeout-s) CALL_TIMEOUT_S="$2"; shift 2 ;;
    *) echo "unknown argument $1" >&2; exit 2 ;;
  esac
done
[ -n "$STATUS" ] && [ -f "$PROMPT_FILE" ] || { echo "need --status and an existing --prompt-file" >&2; exit 2; }

REPO="$(git rev-parse --show-toplevel)" || exit 2
cd "$REPO"
LOG_DIR="${UNATTENDED_LOG_DIR:-$HOME/unattended_agent_logs}"
mkdir -p "$LOG_DIR"
LOCK="$LOG_DIR/$(basename "$STATUS").lock"
mkdir "$LOCK" 2>/dev/null || { echo "another supervisor holds $LOCK" >&2; exit 3; }
trap 'rmdir "$LOCK" 2>/dev/null' EXIT

say() { echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) $*"; }
state() { [ -f "$STATUS" ] && sed -n 's/^STATE:[[:space:]]*//p' "$STATUS" | tail -1 | awk '{print $1}'; }
driver_pid() { [ -f "$STATUS" ] && sed -n 's/^DRIVER_PID:[[:space:]]*//p' "$STATUS" | tail -1 | awk '{print $1}'; }
fingerprint() { echo "$(state)|$(git rev-parse HEAD 2>/dev/null)|$([ -f "$STATUS" ] && cksum "$STATUS")"; }

if [ -n "$PUSH_BRANCH" ]; then
  PUSH_LINE="사용자가 이 실행에 한해 \`$PUSH_BRANCH\` branch를 \`origin\`에 push하는 것을 허락했다(이 supervisor를 --allow-push $PUSH_BRANCH 로 직접 띄웠다). force push와 다른 branch push는 허락되지 않았다."
else
  PUSH_LINE="사용자는 push를 허락하지 않았다. local commit만 하고 상태 파일에 'push 대기'라고 적는다."
fi

stop_stalled() {
  say "stopping: $1"
  printf '\nSTATE: STOPPED supervisor: %s (%s)\n' "$1" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> "$STATUS"
  git add -- "$STATUS" && git commit -q -m "status: 무인 실행 supervisor 중단 — $1" -- "$STATUS"
  [ -n "$PUSH_BRANCH" ] && [ "$(git branch --show-current)" = "$PUSH_BRANCH" ] && git push -q origin "$PUSH_BRANCH"
}

calls=0 stalled=0
while :; do
  st="$(state)"
  case "$st" in
    DONE|STOPPED) say "state $st, supervisor exits"; exit 0 ;;
    MEASURING)
      pid="$(driver_pid)"
      if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
        sleep "${UNATTENDED_POLL_S:-60}"; continue
      fi
      say "measurement driver ${pid:-?} is no longer running" ;;
  esac
  if [ "$calls" -ge "$MAX_CALLS" ]; then stop_stalled "호출 상한 $MAX_CALLS 회 도달"; exit 4; fi
  calls=$((calls + 1))
  before="$(fingerprint)"
  out="$LOG_DIR/call_$(date -u +%Y%m%dT%H%M%SZ)_$calls.log"
  say "call $calls (state ${st:-none}) -> $out"
  prompt="$(cat "$PROMPT_FILE")

$PUSH_LINE
지금은 supervisor의 $calls 번째 호출이다(상한 $MAX_CALLS). 상태 파일: \`$STATUS\`."
  if command -v timeout >/dev/null 2>&1; then
    timeout "$CALL_TIMEOUT_S" "$CLAUDE_BIN" -p "$prompt" --dangerously-skip-permissions > "$out" 2>&1 < /dev/null
  else
    "$CLAUDE_BIN" -p "$prompt" --dangerously-skip-permissions > "$out" 2>&1 < /dev/null
  fi
  say "call $calls ended rc=$? state $(state)"
  if [ "$(fingerprint)" = "$before" ]; then
    stalled=$((stalled + 1))
    if [ "$stalled" -ge "$STALL_LIMIT" ]; then stop_stalled "연속 $STALL_LIMIT 회 호출에서 상태·commit 변화 없음"; exit 5; fi
    sleep "${UNATTENDED_RETRY_S:-120}"
  else
    stalled=0
  fi
done
