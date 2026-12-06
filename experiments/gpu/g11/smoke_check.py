#!/usr/bin/env python3
"""G-11 A: validity checks of one long development smoke lifecycle.

Pass conditions (all):
  - lifecycle valid (gpu_mt_measure), preemption 0
  - window steps cross 131,072 ms on the [GEXEC] s clock and the last window
    step has s >= 200,000 ms; window contains mixed steps and full-width decode
  - window: G-11 direct_valid (join 1:1, no missing/duplicate/reversed,
    nonpositive 0, overlap gap > tau 0, range ok)
  - whole process: every [GSTEP] except at most the trailing ones not yet
    drained at shutdown has exactly one [GEXEC]; no interior missing record
No cost ratio is computed.

usage: smoke_check.py --run <abs lifecycle dir> --out <abs json>
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "multiturn"))
import exec_check as E  # noqa: E402
import gpu_mt_measure as M  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--run", required=True, type=Path)
ap.add_argument("--out", required=True, type=Path)
a = ap.parse_args()

m = M.lifecycle_metrics(a.run)
pre = m["metric_delta"].get("vllm:num_preemptions_total", 0.0)
w = E.check_run(a.run)
steps, _, _ = E.X.window_steps(a.run)
types = {}
for e, d, p in steps:
    types[E.X.step_type(d, p)] = types.get(E.X.step_type(d, p), 0) + 1
full8 = sum(1 for e, d, p in steps if p == 0 and d == 8)
lines = (a.run / "server.log").read_text(errors="replace").splitlines()
recs, err0 = E.parse_gexec(lines)
allt = [E.X._tkey(e["t"]) for e in E.parse(a.run / "server.log") if e["kind"] == "STEP"]
have = {r["t"] for r in recs}
miss_idx = [i for i, t in enumerate(allt) if t not in have]
trailing = 0
for i in reversed(range(len(allt))):
    if allt[i] in have:
        break
    trailing += 1
interior_missing = len(miss_idx) - trailing
whole = E.check_steps(allt[:len(allt) - trailing], recs, err0, len(allt) - len(set(allt)))
s_win = [r["s"] for r in recs if r["t"] in {E.X._tkey(e["t"]) for e, _, _ in steps}]
cond = {
    "lifecycle_valid": bool(m["valid"]),
    "preemption_0": pre == 0,
    "crosses_2^17": min(s_win) < 131072.0 < max(s_win),
    "last_window_s_ge_200000": max(s_win) >= 200000.0,
    "mixed_steps_present": types.get("mixed", 0) > 0,
    "full_width_decode_present": full8 > 0,
    "window_direct_valid": w["direct_valid"],
    "whole_process_interior_missing_0": interior_missing == 0,
    "whole_process_overlap_tau_0": whole["overlaps"]["tau"] == 0,
}
out = {"status": "DEVELOPMENT SMOKE (validity checks only; no cost ratio)",
       "pass": all(cond.values()), "conditions": cond,
       "window": w, "window_step_types": types, "window_full8_decode_steps": full8,
       "window_s_range_ms": [min(s_win), max(s_win)],
       "whole_process": {"gstep": len(allt), "gexec": len(recs), "trailing_undrained": trailing,
                         "interior_missing": interior_missing, "overlaps": whole["overlaps"],
                         "errors": whole["errors"], "range_ok": whole["range_ok"],
                         "max_gap_over_tau": whole["max_gap_over_tau"], "max_s_ms": whole["max_s_ms"]},
       "lifecycle": {"valid": m["valid"], "invalid_reasons": m["invalid_reasons"], "preemptions": pre,
                     "eval_requests": m["eval_requests"]}}
a.out.write_text(json.dumps(out, indent=1, default=str) + "\n")
print(json.dumps({"pass": out["pass"], **cond}, indent=1))
print("window", {k: w[k] for k in ("steps", "joined", "overlaps", "max_gap_over_tau", "range_ok")}, types)
print("whole", out["whole_process"])
