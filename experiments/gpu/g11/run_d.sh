#!/usr/bin/env bash
# G-11 D (prereg docs/research/gpu/G11_D_PREREG.md). usage: run_d.sh <ABS_RUN_DIR>
# 1. lifecycles 0, 1, 2 (d_run.py, order d_order.json); 2. an INVALID lifecycle
# is kept as life<K>.invalid1 and rerun ONCE after the three; 3. d_analyze.py
# once; 4. commit ONLY experiments/gpu/g11/d_result/analysis.json. Do not edit
# the scripts while it runs.
set -uo pipefail
RUN="${1:?usage: run_d.sh <abs run dir>}"
case "$RUN" in /*) ;; *) echo "run dir must be absolute" >&2; exit 2 ;; esac
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
PY=/home/csdc/kyeom/envs/vllm-0.22.0/bin/python
G="$REPO/experiments/gpu/g11"
mkdir -p "$RUN"
git -C "$REPO" rev-parse HEAD > "$RUN/start_commit.txt"
date -u -Is > "$RUN/start.txt"
valid() { env -u PYTHONPATH "$PY" -c "import json,sys;print(json.load(open(sys.argv[1]))['valid'])" "$1" 2>/dev/null; }
REDO=""
for K in 0 1 2; do
  echo "$(date -u -Is) start life$K" | tee -a "$RUN/sequence.log"
  "$PY" "$G/d_run.py" --life "$K" --out-dir "$RUN/life$K" > "$RUN/life$K.stdout" 2>&1
  v=$(valid "$RUN/life$K/summary.json")
  echo "$(date -u -Is) end life$K valid=$v" | tee -a "$RUN/sequence.log"
  [ "$v" = "True" ] || REDO="$REDO $K"
done
for K in $REDO; do
  mv "$RUN/life$K" "$RUN/life$K.invalid1"; mv "$RUN/life$K.stdout" "$RUN/life$K.invalid1.stdout"
  echo "$(date -u -Is) rerun life$K" | tee -a "$RUN/sequence.log"
  "$PY" "$G/d_run.py" --life "$K" --out-dir "$RUN/life$K" > "$RUN/life$K.stdout" 2>&1
  echo "$(date -u -Is) end rerun life$K valid=$(valid "$RUN/life$K/summary.json")" | tee -a "$RUN/sequence.log"
done
rc=0
env -u PYTHONPATH "$PY" "$G/d_analyze.py" --run-dir "$RUN" --out "$RUN/analysis.json" > "$RUN/analyze.stdout" 2>&1 || rc=$?
echo "$(date -u -Is) analyzed rc=$rc" | tee -a "$RUN/sequence.log"
mkdir -p "$G/d_result"
cp "$RUN/analysis.json" "$G/d_result/analysis.json"
cd "$REPO"
if [ "$(git branch --show-current)" = "gpu-a6000" ]; then
  before=$(git rev-parse HEAD)
  rc=0
  git add -- experiments/gpu/g11/d_result/analysis.json >> "$RUN/commit.log" 2>&1 || rc=$?
  if [ "$rc" = 0 ]; then
    git commit -m "exp(gpu): G-11 D 긴 prefix prefill/mixed 통제 측정과 분석 자동 commit — 기계 생성, 해석 전 (GTASK28)

run dir $RUN

Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>" -- \
      experiments/gpu/g11/d_result/analysis.json >> "$RUN/commit.log" 2>&1 || rc=$?
  fi
  after=$(git rev-parse HEAD)
  [ "$before" = "$after" ] && [ "$rc" = 0 ] && rc=99
  echo "$(date -u -Is) commit rc=$rc $(git rev-parse --short HEAD)" | tee -a "$RUN/sequence.log"
fi
echo "$(date -u -Is) done" | tee -a "$RUN/sequence.log"
