#!/usr/bin/env python3
"""G-11 A: development smoke plan (not a confirmatory sample).

One N = 28 plan with the G-10 B law (make_plan.build, cycle_s = analytic
GPU_KV prediction) and development seed 20265900, outside the B seed block
20265100-20265119. Used only for the long-run validity checks of the
exec-timing channel (overlap, attribution, end records, range), never for a
cost ratio.

usage: make_smoke_plan.py --out <abs json>
"""
import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "g10"))
sys.path.insert(0, str(HERE.parent / "multiturn"))
sys.path.insert(0, str(REPO / "experiments/npu/stage3"))
import make_plan as MP  # noqa: E402
from gpu_mt_model import analytic, plan_samples  # noqa: E402
from predict_b import CFGS  # noqa: E402
from predict_blind import GAP  # noqa: E402

SEED = 20265900

ap = argparse.ArgumentParser()
ap.add_argument("--out", required=True, type=Path)
a = ap.parse_args()
pid = "g11smoke-n28"
prov = MP.build(n=28, seed=SEED, plan_id=pid, cycle_s=6.0, gap=GAP)
cyc = analytic(28, CFGS["GPU_KV"], plan_samples([prov]), bound="lo")["cycle_s"]
plan = MP.build(n=28, seed=SEED, plan_id=pid, cycle_s=round(cyc, 3), gap=GAP)
sha = MP.write(plan, a.out)
print(pid, SEED, plan.spec["cycle_s"], sha[:12], MP.max_context_tokens(plan))
