#!/usr/bin/env python3
"""G-11 A: development audit of the 120 G-10 lifecycles (B 80, C 40) with the
quantisation-aware checks. Not a judgment; G-10 verdict files are untouched.

Per lifecycle: G-10 strict overlap count (0.01 ms), G-10 post-hoc count
(0.01 + ulp32(s_cur)), new count (gap > tau), join/range errors, DIRECT sum.
Then the unchanged G-10 judges are re-run with direct_ok = G-11 validity, and
the resulting ratios are compared with the G-10 post-hoc ratios.

usage: audit_g10.py --b-run <abs> --c-run <abs> --out <abs json>
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import importlib
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
G10 = HERE.parent / "g10"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(G10))
sys.path.insert(0, str(HERE.parent / "multiturn"))

import exec_check as E  # noqa: E402


def one(run: Path) -> tuple[str, dict]:
    return run.name, E.check_run(run)


def rejudge(which: str, run_dir: Path, checks: dict, out_tmp: Path) -> dict:
    J = importlib.import_module(f"judge_{which}")
    orig = J.load

    def load(d: Path, *a, **k):
        L = orig(d, *a, **k)
        c = checks[d.name]
        # DIRECT sums must be the same numbers the G-10 channel used
        assert abs(c["direct_sum_ms"] / 1e3 / L["x"]["eval_requests"] - L["x"]["direct_per_turn_s"]) < 1e-9
        L["direct_ok"] = c["direct_valid"]
        return L

    J.load = load
    argv = [f"judge_{which}.py", "--run-dir", str(run_dir), "--out", str(out_tmp)]
    if which == "b":
        argv += ["--jobs", "8"]
    sys.argv = argv
    J.main()
    res = json.loads(out_tmp.read_text())
    out_tmp.unlink()
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--b-run", required=True, type=Path)
    ap.add_argument("--c-run", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args()
    runs = sorted(d for r in (a.b_run, a.c_run) for d in r.iterdir()
                  if d.is_dir() and (d / "windows.json").exists())
    with ProcessPoolExecutor(16) as ex:
        checks = dict(ex.map(one, runs))
    out = {"status": "DEVELOPMENT AUDIT (G-11 A; not a judgment, G-10 verdicts unchanged)",
           "lifecycles": checks}
    tot = {k: sum(c["overlaps"][k] for c in checks.values()) for k in ("strict_0p01", "posthoc_f32", "tau")}
    out["totals"] = {"lifecycles": len(checks), "overlaps": tot,
                     "lifecycles_strict_flagged": sum(c["overlaps"]["strict_0p01"] > 0 for c in checks.values()),
                     "lifecycles_tau_flagged": sum(c["overlaps"]["tau"] > 0 for c in checks.values()),
                     "join_errors": sum(not c["join_ok"] for c in checks.values()),
                     "range_fail": sum(c["range_ok"] is False for c in checks.values()),
                     "nonpositive": sum(c["errors"]["nonpositive"] for c in checks.values()),
                     "direct_valid": sum(c["direct_valid"] for c in checks.values()),
                     "max_gap_ms": max(c["max_gap_ms"] for c in checks.values()),
                     "max_gap_over_tau": max(c["max_gap_over_tau"] for c in checks.values()),
                     "max_s_ms": max(c["max_s_ms"] for c in checks.values())}
    bchk = {k: v for k, v in checks.items() if k.startswith("n2") and "TOOL" not in k}
    cchk = {k: v for k, v in checks.items() if "TOOL" in k}
    rb = rejudge("b", a.b_run, bchk, a.out.with_suffix(".b.tmp.json"))
    rc = rejudge("c", a.c_run, cchk, a.out.with_suffix(".c.tmp.json"))
    pb = json.loads((G10 / "b_result" / "posthoc_f32.json").read_text())["judge_output"]
    pc = json.loads((G10 / "c_result" / "posthoc_f32.json").read_text())["judge_output"]
    cmp_ = {}
    for n in ("28", "25"):
        cmp_[f"B_N{n}"] = {k: {"g11": rb["cells"][n]["median"][k], "g10_posthoc": pb["cells"][n]["median"][k]}
                           for k in rb["cells"][n]["median"]}
        cmp_[f"B_N{n}"]["used"] = [rb["used"][f"n{n}.{c}.r{r}"] == pb["used"][f"n{n}.{c}.r{r}"]
                                   for c in ("GPU_BASE", "GPU_KV") for r in range(10)].count(True)
    for t in ("SHORT_TOOL", "LONG_TOOL"):
        cmp_[f"C_{t}"] = {k: {"g11": rc["cost"][t]["median"][k], "g10_posthoc": pc["cost"][t]["median"][k]}
                          for k in rc["cost"][t]["median"]}
    out["ratio_comparison"] = cmp_
    out["verdicts_under_g11_check"] = {"B": rb["verdict"], "C": rc["verdict"]}
    a.out.write_text(json.dumps(out, indent=1, default=str) + "\n")
    print(json.dumps(out["totals"], indent=1))
    for k, v in cmp_.items():
        print(k, {m: (round(x["g11"], 6) if isinstance(x, dict) and x["g11"] is not None else x,
                      round(x["g10_posthoc"], 6) if isinstance(x, dict) and x["g10_posthoc"] is not None else None)
                  if isinstance(x, dict) else x for m, x in v.items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
