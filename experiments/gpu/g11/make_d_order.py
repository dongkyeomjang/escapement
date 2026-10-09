#!/usr/bin/env python3
"""G-11 D grid and order: L in {0, 1536, 3584, 5632} (reused prefix), q in
{128, 512, 1024} (new query), d in {0, 4, 7} (concurrent decodes) = 36 cells.
Three lifecycles, each runs all 36 cells once in its own shuffled order
(seed 20265460). Prompt seeds 20265400 + 100000 * life + 1000 * position.
Lifecycle 2 is the pre-specified holdout of the exploratory fit.
"""
import json
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent
Ls, qs, ds = (0, 1536, 3584, 5632), (128, 512, 1024), (0, 4, 7)
cells = [{"cell": f"L{L}q{q}d{d}", "L": L, "q": q, "d": d} for L in Ls for q in qs for d in ds]
for c in cells:
    assert c["L"] % 16 == 0 and c["q"] % 16 == 0
    assert c["q"] + c["d"] <= 2048 and c["L"] + c["q"] <= 8192
rng = random.Random(20265460)
lives = {}
for k in range(3):
    names = [c["cell"] for c in cells]
    rng.shuffle(names)
    lives[str(k)] = names
out = {"seed_base": 20265400, "order_seed": 20265460, "holdout_life": 2,
       "cells": cells, "lifecycles": lives}
(HERE / "d_order.json").write_text(json.dumps(out, indent=1) + "\n")
print(len(cells), lives["0"][:5])
