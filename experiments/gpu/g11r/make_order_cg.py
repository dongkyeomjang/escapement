#!/usr/bin/env python3
"""G-11(12/05) CTXGROW run order (prereg G11R_CTXGROW_PREREG.md §5).

required: r0-r4; in round r the two N blocks in random order, inside each block
the four candidates in a random permutation (40 lifecycles).
extra (after the required bundle is judged): r5-r9 of {recommended, POOL, BASE}
per N (POOL+GRID instead of the recommendation when the recommendation is POOL),
both N, same randomisation (30 lifecycles). Seed 20271260.

usage: make_order_cg.py
"""
import json
from pathlib import Path
import random

HERE = Path(__file__).resolve().parent
PL = HERE / "plans"
SEED = 20271260
CFGS = ("BASE", "POOL", "POOL+GRID", "POOL2")


def main() -> int:
    pred = json.loads((PL / "PREDICTIONS_CTXGROW.json").read_text())
    sel = json.loads((PL / "SELECTION_CTXGROW.json").read_text())
    ns = [pred["N_A"], pred["N_S"]]
    rng = random.Random(SEED)
    out = {"seed": SEED, "required": [], "extra": [], "extra_configs": {}}
    for r in range(5):
        for n in rng.sample(ns, 2):
            for c in rng.sample(CFGS, 4):
                out["required"].append({"tag": f"n{n}.CG_{c}.r{r}", "plan": str(PL / f"g11r-cg-n{n}-r{r}.json"),
                                        "config": f"CG_{c}", "n": n})
    for n in ns:
        rec = sel[str(n)]["full"]["recommended"]
        third = "POOL+GRID" if rec == "POOL" else rec
        out["extra_configs"][str(n)] = sorted({third, "POOL", "BASE"}, key=CFGS.index)
    for r in range(5, 10):
        for n in rng.sample(ns, 2):
            cs = out["extra_configs"][str(n)]
            for c in rng.sample(cs, len(cs)):
                out["extra"].append({"tag": f"n{n}.CG_{c}.r{r}", "plan": str(PL / f"g11r-cg-n{n}-r{r}.json"),
                                     "config": f"CG_{c}", "n": n})
    (PL / "ORDER_CG.json").write_text(json.dumps(out, indent=1) + "\n")
    print(len(out["required"]), len(out["extra"]), out["extra_configs"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
