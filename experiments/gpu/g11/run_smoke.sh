#!/usr/bin/env bash
# G-11 A development smoke: one N28 GPU_BASE lifecycle with the B runner,
# server arguments and exec timing (--stream --exec-timing), then the G-11
# checks. Validity checks only (overlap, attribution, end records, range);
# no cost ratio is computed. --eval-s 200 (B uses 120) so that the process
# device clock passes 200 s inside the window. usage: run_smoke.sh <ABS_RUN_DIR>
set -uo pipefail
RUN="${1:?usage: run_smoke.sh <abs run dir>}"
case "$RUN" in /*) ;; *) echo "run dir must be absolute" >&2; exit 2 ;; esac
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
PY=/home/csdc/kyeom/envs/vllm-0.22.0/bin/python
G="$REPO/experiments/gpu/g11"
mkdir -p "$RUN"
git -C "$REPO" rev-parse HEAD > "$RUN/start_commit.txt"
date -u -Is > "$RUN/start.txt"
env -u PYTHONPATH "$PY" "$G/make_smoke_plan.py" --out "$RUN/plan.json" > "$RUN/plan.stdout" 2>&1
echo "$(date -u -Is) start smoke" | tee -a "$RUN/sequence.log"
rc=0
"$PY" "$REPO/experiments/gpu/multiturn/gpu_mt_runner.py" --plan "$RUN/plan.json" --config BASE --n 28 \
  --out-dir "$RUN/smoke.GPU_BASE" --stream --exec-timing --eval-s 200 > "$RUN/smoke.stdout" 2>&1 || rc=$?
echo "$(date -u -Is) end smoke rc=$rc" | tee -a "$RUN/sequence.log"
env -u PYTHONPATH "$PY" "$G/smoke_check.py" --run "$RUN/smoke.GPU_BASE" --out "$RUN/smoke_check.json" \
  > "$RUN/smoke_check.stdout" 2>&1
echo "$(date -u -Is) checked rc=$?" | tee -a "$RUN/sequence.log"
echo "$(date -u -Is) done" | tee -a "$RUN/sequence.log"
