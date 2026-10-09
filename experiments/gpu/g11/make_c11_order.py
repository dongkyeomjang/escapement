#!/usr/bin/env python3
"""G-11 C order (seed 20265260; rule of g10/make_c_order.py): N = 24, replicates
r = 0..9 in shuffled order; inside a replicate the four cells (SHORT_TOOL,
LONG_TOOL) x (GPU_LONG_BASE, GPU_LONG_KV) in a permutation, ten distinct
permutations drawn without replacement from the 24. Every lifecycle streams
and runs the exec-timing layer. Runner configuration names are the
GPU_LONG_* names of multiturn/configs.py (G10_C CONFIGS.json pools).
"""
import itertools
import json
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent
n = 24
cells = [(t, c) for t in ("SHORT_TOOL", "LONG_TOOL") for c in ("GPU_LONG_BASE", "GPU_LONG_KV")]
rng = random.Random(20265260)
perms = rng.sample(list(itertools.permutations(cells)), 10)
reps = list(range(10))
rng.shuffle(reps)
order = []
for r, perm in zip(reps, perms):
    for t, c in perm:
        f = HERE / "plans_c" / f"g11c-n{n}-r{r}-{t.split('_')[0].lower()}.json"
        order.append({"tag": f"n{n}.{t}.{c}.r{r}", "plan": str(f), "config": c, "tool": t, "n": n, "rep": r})
(HERE / "plans_c" / "ORDER_C11.json").write_text(json.dumps(order, indent=1) + "\n")
print(len(order), order[0]["tag"])
