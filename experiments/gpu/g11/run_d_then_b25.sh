#!/usr/bin/env bash
# G-11: D (run_d.sh) then the optional B N25 block (run_b11.sh optional) in the
# same B run dir as the N28 block. usage: run_d_then_b25.sh <ABS_D_DIR> <ABS_B_DIR>
set -uo pipefail
D="${1:?d dir}"; B="${2:?b dir}"
G="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
mkdir -p "$D"
echo "$(date -u -Is) chain start" >> "$D/chain.log"
"$G/run_d.sh" "$D" > "$D/outer.log" 2>&1
echo "$(date -u -Is) D finished rc=$?" >> "$D/chain.log"
"$G/run_b11.sh" "$B" optional > "$B/outer.optional.log" 2>&1
echo "$(date -u -Is) B N25 finished rc=$?" >> "$D/chain.log"
