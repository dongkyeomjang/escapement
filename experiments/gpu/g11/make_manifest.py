#!/usr/bin/env python3
"""G-11: input / script manifest (path, SHA256, last commit) frozen with each
preregistration. Items = the G-10 manifest inputs + the G-11 files.

usage: make_manifest.py --out <abs json> [--extra rel/path ...]
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "g10"))
import make_input_manifest as G10M  # noqa: E402

G11 = [
    ("G-11 quantisation-aware exec checks", "experiments/gpu/g11/exec_check.py"),
    ("G-11 synthetic fixtures", "experiments/gpu/g11/test_exec_check.py"),
    ("G-11 audit of G-10 lifecycles", "experiments/gpu/g11/audit_g10.py"),
    ("G-11 smoke plan / driver / check", "experiments/gpu/g11/make_smoke_plan.py"),
    ("G-11 smoke driver", "experiments/gpu/g11/run_smoke.sh"),
    ("G-11 smoke check", "experiments/gpu/g11/smoke_check.py"),
    ("G-11 B predictor (copy of g10/predict_b.py)", "experiments/gpu/g11/predict_b11.py"),
    ("G-11 B predictions", "experiments/gpu/g11/plans_b/PREDICTIONS_B11.json"),
    ("G-11 B plan index", "experiments/gpu/g11/plans_b/INDEX.json"),
    ("G-11 B order", "experiments/gpu/g11/plans_b/ORDER_B11.json"),
    ("G-11 B order script", "experiments/gpu/g11/make_b11_order.py"),
    ("G-11 B judge", "experiments/gpu/g11/judge_b11.py"),
    ("G-11 B driver", "experiments/gpu/g11/run_b11.sh"),
    ("G-10 B judge (copied)", "experiments/gpu/g10/judge_b.py"),
    ("G-10 B predictor (copied)", "experiments/gpu/g10/predict_b.py"),
    ("G-10 exec metrics (window steps, DIRECT sums)", "experiments/gpu/g10/exec_measure.py"),
    ("G-10 common (bootstrap, sign test, boundary)", "experiments/gpu/g10/g10_common.py"),
]

ap = argparse.ArgumentParser()
ap.add_argument("--out", required=True, type=Path)
ap.add_argument("--extra", nargs="*", default=[])
a = ap.parse_args()
rows = []
for role, rel in G10M.ITEMS + G11 + [("extra", e) for e in a.extra]:
    p = G10M.REPO / rel
    rows.append({"role": role, "path": rel, "exists": p.exists(),
                 "sha256": hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None,
                 "last_commit": G10M.git("log", "-1", "--format=%h %cI", "--", rel) or "uncommitted"})
out = {"head": G10M.git("rev-parse", "HEAD"), "branch": G10M.git("branch", "--show-current"),
       "dirty_at_generation": G10M.git("status", "--porcelain").splitlines(), "items": rows}
a.out.write_text(json.dumps(out, indent=1) + "\n")
print(sum(r["exists"] for r in rows), "/", len(rows), "exist")
