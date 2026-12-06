#!/usr/bin/env bash
# G-11(12/05) CTXGROW driver (prereg docs/research/gpu/G11R_CTXGROW_PREREG.md §5).
# Required bundle: plans/ORDER_CG.json "required" (40 lifecycles, --stream --exec-timing)
#   -> rerun once (.retry1, after the order) a lifecycle that is INVALID without
#      preemption, or valid with an incomplete / overlapping DIRECT channel
#      (float32-aware rule); a lifecycle with preemption is never rerun
#   -> judge_cg.py --bundle required once -> commit ONLY result/verdict_required.json
#      to local gpu-a6000 (+ push origin gpu-a6000 when ALLOW_PUSH=1).
# Extra bundle (starts only after the required commit): "extra" (30 lifecycles),
#   same retry rule, judge_cg.py --bundle extra, commit result/verdict_extra.json.
# usage: ALLOW_PUSH=0|1 run_cg.sh <ABS_RUN_DIR>. Do not edit the scripts while it runs.
set -uo pipefail
RUN="${1:?usage: run_cg.sh <abs run dir>}"
case "$RUN" in /*) ;; *) echo "run dir must be absolute" >&2; exit 2 ;; esac
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
PY=/home/csdc/kyeom/envs/vllm-0.22.0/bin/python
D="$REPO/experiments/gpu/g11r"
MT="$REPO/experiments/gpu/multiturn"
ALLOW_PUSH="${ALLOW_PUSH:-0}"
mkdir -p "$RUN"
git -C "$REPO" rev-parse HEAD > "$RUN/start_commit.txt"
date -u -Is > "$RUN/start.txt"
echo "$(date -u -Is) driver start pid=$$ head=$(cat "$RUN/start_commit.txt")" | tee -a "$RUN/sequence.log"

order() {  # bundle -> order_<bundle>.tsv
  env -u PYTHONPATH "$PY" - "$D/plans/ORDER_CG.json" "$1" > "$RUN/order_$1.tsv" <<'PYEOF'
import json, sys
for e in json.load(open(sys.argv[1]))[sys.argv[2]]:
    print(e["tag"], e["plan"], e["config"], e["n"])
PYEOF
}
run_one() {  # tag plan cfg n dir
  echo "$(date -u -Is) start $5" | tee -a "$RUN/sequence.log"
  rc=0
  "$PY" "$MT/gpu_mt_runner.py" --plan "$2" --config "$3" --n "$4" --out-dir "$RUN/$5" --stream --exec-timing \
    > "$RUN/$5.stdout" 2>&1 || rc=$?
  echo "$(date -u -Is) end $5 rc=$rc" | tee -a "$RUN/sequence.log"
}
retry_list() {  # bundle
  env -u PYTHONPATH "$PY" - "$RUN" "$D" "$1" <<'PYEOF' > "$RUN/retry_$1.txt" 2>> "$RUN/driver.log"
import sys
from pathlib import Path
run, d, bundle = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
sys.path.insert(0, str(d))
import judge_cg as J
for line in (run / f"order_{bundle}.tsv").read_text().splitlines():
    tag, plan, cfg, n = line.split()
    p = run / tag
    retry = True
    if (p / "windows.json").exists():
        try:
            L = J.load(p)
            retry = (not L["valid"] and L["preemptions"] == 0) or (L["valid"] and L["preemptions"] == 0 and not L["direct_ok"])
        except Exception as ex:
            print(f"# {tag} metrics error {ex!r}", file=sys.stderr)
    if retry:
        print(tag, plan, cfg, n)
PYEOF
}
commit_file() {  # path msg
  cd "$REPO"
  if [ "$(git branch --show-current)" != "gpu-a6000" ]; then
    echo "$(date -u -Is) not on gpu-a6000, no commit" | tee -a "$RUN/sequence.log"; return
  fi
  before=$(git rev-parse HEAD); rc=0
  git add -- "$1" >> "$RUN/commit.log" 2>&1 || rc=$?
  if [ "$rc" = 0 ]; then
    git commit -m "$2

run dir $RUN

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>" -- "$1" >> "$RUN/commit.log" 2>&1 || rc=$?
  fi
  after=$(git rev-parse HEAD)
  [ "$before" = "$after" ] && [ "$rc" = 0 ] && rc=99
  echo "$(date -u -Is) commit rc=$rc $(git rev-parse --short HEAD)" | tee -a "$RUN/sequence.log"
  if [ "$rc" = 0 ] && [ "$ALLOW_PUSH" = 1 ]; then
    prc=0; git push origin gpu-a6000 >> "$RUN/commit.log" 2>&1 || prc=$?
    echo "$(date -u -Is) push rc=$prc" | tee -a "$RUN/sequence.log"
  fi
}
bundle() {  # required|extra
  b=$1
  order "$b"
  while read -r tag plan cfg n; do run_one "$tag" "$plan" "$cfg" "$n" "$tag"; done < "$RUN/order_$b.tsv"
  retry_list "$b"
  while read -r tag plan cfg n; do
    [ -z "$tag" ] && continue
    run_one "$tag" "$plan" "$cfg" "$n" "$tag.retry1"
  done < "$RUN/retry_$b.txt"
  rc=0
  env -u PYTHONPATH "$PY" "$D/judge_cg.py" --run-dir "$RUN" --out "$RUN/verdict_$b.json" --bundle "$b" \
    > "$RUN/judge_$b.stdout" 2>&1 || rc=$?
  echo "$(date -u -Is) judged $b rc=$rc" | tee -a "$RUN/sequence.log"
  mkdir -p "$D/result"
  if [ -f "$RUN/verdict_$b.json" ]; then
    cp "$RUN/verdict_$b.json" "$D/result/verdict_$b.json"
    commit_file "experiments/gpu/g11r/result/verdict_$b.json" \
      "exp(gpu): G-11(12/05) CTXGROW $b 묶음 측정과 일괄 판정 자동 commit — 기계 생성, 해석 전 (judge rc=$rc)"
  fi
}
bundle required
bundle extra
echo "$(date -u -Is) done" | tee -a "$RUN/sequence.log"
