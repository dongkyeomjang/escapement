#!/usr/bin/env bash
# G-11 B (prereg docs/research/gpu/G11_B_PREREG.md). usage: run_b11.sh <ABS_RUN_DIR> <required|optional>
# 1. the block's lifecycles from plans_b/ORDER_B11.json, each --stream --exec-timing;
# 2. after each lifecycle the G-11 check (judge_b11.load):
#    - preemption > 0: kept as a scope result, never rerun;
#    - valid but DIRECT invalid under the G-11 check: ONE immediate independent
#      reproduction (.retry1, same plan). If that is DIRECT-invalid too, the defect
#      is systematic: the block STOPS (BLOCKED), no further lifecycle is started;
#    - INVALID (execution) without preemption: rerun once after the block (.retry1);
# 3. judge_b11.py once over the run dir (both blocks when the optional one ran);
# 4. commit ONLY experiments/gpu/g11/b_result/verdict_<block>.json to local gpu-a6000.
# Do not edit the scripts while it runs.
set -uo pipefail
RUN="${1:?usage: run_b11.sh <abs run dir> <required|optional>}"
BLOCK="${2:?block}"
case "$RUN" in /*) ;; *) echo "run dir must be absolute" >&2; exit 2 ;; esac
case "$BLOCK" in required|optional) ;; *) echo "block must be required|optional" >&2; exit 2 ;; esac
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
PY=/home/csdc/kyeom/envs/vllm-0.22.0/bin/python
G="$REPO/experiments/gpu/g11"
MT="$REPO/experiments/gpu/multiturn"
mkdir -p "$RUN"
git -C "$REPO" rev-parse HEAD > "$RUN/start_commit.$BLOCK.txt"
date -u -Is > "$RUN/start.$BLOCK.txt"
env -u PYTHONPATH "$PY" - "$G/plans_b/ORDER_B11.json" "$BLOCK" > "$RUN/order.$BLOCK.tsv" <<'PYEOF'
import json, sys
for e in json.load(open(sys.argv[1])):
    if e["block"] == sys.argv[2]:
        print(e["tag"], e["plan"], e["config"], e["n"])
PYEOF
run_one() {  # tag plan cfg n dir
  echo "$(date -u -Is) start $5" | tee -a "$RUN/sequence.log"
  rc=0
  "$PY" "$MT/gpu_mt_runner.py" --plan "$2" --config "$3" --n "$4" --out-dir "$RUN/$5" --stream --exec-timing \
    > "$RUN/$5.stdout" 2>&1 || rc=$?
  echo "$(date -u -Is) end $5 rc=$rc" | tee -a "$RUN/sequence.log"
}
classify() {  # dir -> prints OK | SCOPE | INVALID | DIRECT_BAD
  env -u PYTHONPATH "$PY" - "$RUN/$1" "$G" <<'PYEOF' 2>> "$RUN/driver.log"
import sys
from pathlib import Path
p, g = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(g))
if not (p / "windows.json").exists():
    print("INVALID"); raise SystemExit
try:
    import judge_b11 as J
    L = J.load(p)
except Exception as ex:
    print(f"# {p.name} metrics error {ex!r}", file=sys.stderr)
    print("INVALID"); raise SystemExit
if L["preemptions"] > 0:
    print("SCOPE")
elif not L["valid"]:
    print("INVALID")
elif not L["direct_ok"]:
    print("DIRECT_BAD")
else:
    print("OK")
PYEOF
}
: > "$RUN/retry.$BLOCK.tsv"
STOP=0
while read -r tag plan cfg n; do
  run_one "$tag" "$plan" "$cfg" "$n" "$tag"
  c=$(classify "$tag")
  echo "$(date -u -Is) class $tag $c" | tee -a "$RUN/sequence.log"
  if [ "$c" = "DIRECT_BAD" ]; then
    run_one "$tag" "$plan" "$cfg" "$n" "$tag.retry1"
    c2=$(classify "$tag.retry1")
    echo "$(date -u -Is) class $tag.retry1 $c2" | tee -a "$RUN/sequence.log"
    if [ "$c2" = "DIRECT_BAD" ]; then
      echo "$(date -u -Is) STOP systematic DIRECT check defect reproduced ($tag) -> BLOCKED" | tee -a "$RUN/sequence.log"
      STOP=1
      break
    fi
  elif [ "$c" = "INVALID" ]; then
    echo "$tag $plan $cfg $n" >> "$RUN/retry.$BLOCK.tsv"
  fi
done < "$RUN/order.$BLOCK.tsv"
if [ "$STOP" = 0 ]; then
  while read -r tag plan cfg n; do
    [ -z "$tag" ] && continue
    run_one "$tag" "$plan" "$cfg" "$n" "$tag.retry1"
    echo "$(date -u -Is) class $tag.retry1 $(classify "$tag.retry1")" | tee -a "$RUN/sequence.log"
  done < "$RUN/retry.$BLOCK.tsv"
fi
rc=0
env -u PYTHONPATH "$PY" "$G/judge_b11.py" --run-dir "$RUN" --out "$RUN/verdict_$BLOCK.json" \
  > "$RUN/judge_$BLOCK.stdout" 2>&1 || rc=$?
echo "$(date -u -Is) judged $BLOCK rc=$rc stop=$STOP" | tee -a "$RUN/sequence.log"
OUT="$G/b_result"
mkdir -p "$OUT"
cp "$RUN/verdict_$BLOCK.json" "$OUT/verdict_$BLOCK.json"
cd "$REPO"
if [ "$(git branch --show-current)" = "gpu-a6000" ]; then
  before=$(git rev-parse HEAD)
  rc=0
  git add -- "experiments/gpu/g11/b_result/verdict_$BLOCK.json" >> "$RUN/commit.log" 2>&1 || rc=$?
  if [ "$rc" = 0 ]; then
    git commit -m "exp(gpu): G-11 B $BLOCK 블록 측정과 판정 자동 commit — 기계 생성, 해석 전 (stop=$STOP)

run dir $RUN

Co-Authored-By: Claude Opus 5.5 (1M context) <noreply@anthropic.com>" -- \
      "experiments/gpu/g11/b_result/verdict_$BLOCK.json" >> "$RUN/commit.log" 2>&1 || rc=$?
  fi
  after=$(git rev-parse HEAD)
  [ "$before" = "$after" ] && [ "$rc" = 0 ] && rc=99
  echo "$(date -u -Is) commit rc=$rc $(git rev-parse --short HEAD)" | tee -a "$RUN/sequence.log"
else
  echo "$(date -u -Is) not on gpu-a6000, no commit" | tee -a "$RUN/sequence.log"
fi
echo "$(date -u -Is) done $BLOCK" | tee -a "$RUN/sequence.log"
