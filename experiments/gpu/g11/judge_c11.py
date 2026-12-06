#!/usr/bin/env python3
"""G-11 C verdicts (from g10/judge_c.py): reuse (requests, tokens) and cost ratio
under long tool outputs, two frozen predictors on the same new observations.

Prereg: docs/research/gpu/G11_C_PREREG.md. Predictions plans_c/PREDICTIONS_C11.json.
Runs once. Differences from G-10 C: 10 paired replicates, two predictors
("current" = G-10 C form, "qL" = time model with the G-11 D prefix term),
reference cost channel fixed to DIRECT with the G-11 check (g11/exec_check),
bootstrap seed 20265250, primary bound lo fixed before measurement (hi judged
and reported as well), and the adoption rule of the new time model.

Criteria per predictor and bound (G-10 C section 6 unchanged):
  C1 request reuse |pred - obs| <= 0.05 in every cell
  C2 token reuse   |pred - obs| <= 0.05 in every cell
  C3 request reuse skill: sum |err| <= 0.5 * sum |0.84718 - obs|; token skill NA
  C4 cost ratio: per tool condition |median R_PRED - median R_DIRECT| <= 0.03
  C5 cost skill: sum |R_PRED - R_DIRECT| <= 0.5 * sum |1 - R_DIRECT|
Adoption of qL: C1-C5 all PASS at the primary bound AND qL request-reuse MAE
and max |err| both below the current predictor's at the primary bound.

usage: judge_c11.py --run-dir <abs> --out <abs json>
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import statistics
import sys

HERE = Path(__file__).resolve().parent
MT = HERE.parent / "multiturn"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "g10"))
sys.path.insert(0, str(MT))

import gpu_mt_measure as M  # noqa: E402
from exec_measure import exec_metrics  # noqa: E402
import g10_common as G  # noqa: E402
import exec_check as EC  # noqa: E402

PRED = HERE / "plans_c" / "PREDICTIONS_C11.json"
TOOLS = ("SHORT_TOOL", "LONG_TOOL")
CFGS = ("GPU_LONG_BASE", "GPU_LONG_KV")
BOUNDS = ("lo", "hi")
PRIMARY = "lo"
PREDICTORS = ("current", "qL")
REPS = 10
NULL_REUSE = 0.84718
TOL_REUSE, TOL_COST = 0.05, 0.03
BOOT_SEED = 20265250


def load(d: Path) -> dict:
    m = M.lifecycle_metrics(d)
    x = exec_metrics(d, m)
    ck = EC.check_run(d)
    rows = [json.loads(l) for l in (d / "requests.jsonl").read_text().splitlines() if l.strip()]
    win = json.loads((d / "windows.json").read_text())
    w0, w1 = win["warmup_end_s"], win["eval_end_s"]
    later = [r for r in rows if w0 <= r["sent_s"] < w1 and r["turn"] > 0]
    ctx = sorted(r["prompt_tokens"] for r in later if r["prompt_tokens"] is not None)
    prompt_later = sum(ctx)
    return {"dir": d.name, "valid": m["valid"],
            "preemptions": m["metric_delta"].get("vllm:num_preemptions_total", 0.0),
            "reasons": m["invalid_reasons"] + m["checks"]["invalid_reasons_runner"], "m": m, "x": x,
            "check": ck, "direct_ok": bool(x["direct_complete"] and ck["direct_valid"]),
            "prompt_later": prompt_later, "prefill_computed_later": prompt_later - m["hit_tokens"],
            "ctx_quantiles": {q: ctx[int(q * (len(ctx) - 1))] for q in (0.05, 0.5, 0.95)} if ctx else None,
            "ctx_max": max((r["prompt_tokens"] + r["requested_generation_tokens"] for r in rows
                            if r["prompt_tokens"] is not None), default=None),
            "truncated": sum(1 for r in rows if r["prompt_tokens"] is not None
                             and r["prompt_tokens"] != r["sent_prompt_len"]),
            "admission": G.admission_delay(d)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args()
    PJ = json.loads(PRED.read_text())
    n = PJ["inputs"]["n"]
    runs, hist = {}, {}
    for t in TOOLS:
        for c in CFGS:
            for r in range(REPS):
                tag = f"n{n}.{t}.{c}.r{r}"
                for d in (a.run_dir / tag, a.run_dir / f"{tag}.retry1"):
                    if not (d / "windows.json").exists():
                        continue
                    try:
                        L = load(d)
                    except Exception as ex:
                        hist.setdefault(tag, []).append({"dir": d.name, "valid": False, "reasons": [repr(ex)]})
                        continue
                    hist.setdefault(tag, []).append(
                        {k: L[k] for k in ("dir", "valid", "preemptions", "reasons", "direct_ok", "truncated")}
                        | {"g11_check": {k: L["check"][k] for k in ("errors", "overlaps", "max_gap_over_tau",
                                                                    "range_ok", "join_ok", "direct_valid", "max_s_ms")}})
                    cur = runs.get(tag)
                    if L["preemptions"] > 0 and cur is None:
                        runs[tag] = L
                    elif L["valid"] and (cur is None or (cur["preemptions"] == 0 and not cur["direct_ok"]
                                                          and L["direct_ok"])):
                        runs[tag] = L
    scope = sorted(k for k, v in runs.items() if v["preemptions"] > 0)
    out: dict = {"n": n, "ref_channel": "DIRECT", "primary_bound": PRIMARY, "validity": hist,
                 "used": {k: v["dir"] for k, v in runs.items()}, "preemption_scope_violation": scope}
    ok = lambda L: L is not None and L["valid"] and L["preemptions"] == 0  # noqa: E731
    obs = {}
    for t in TOOLS:
        for c in CFGS:
            Ls = [L for L in (runs.get(f"n{n}.{t}.{c}.r{r}") for r in range(REPS)) if ok(L)]
            if not Ls:
                continue
            hits, tot = sum(L["m"]["reuse"][0] for L in Ls), sum(L["m"]["reuse"][1] for L in Ls)
            ht, rt = sum(L["m"]["hit_tokens"] for L in Ls), sum(L["m"]["reusable_tokens"] for L in Ls)
            shape = {}
            for L in Ls:
                for k, v in L["m"]["hit_shape"].items():
                    shape[k] = shape.get(k, 0) + v
            obs[f"{t}/{c}"] = {"replicates": len(Ls), "reuse": [hits, tot], "reuse_rate": hits / tot,
                               "hit_tokens": ht, "reusable_tokens": rt, "token_reuse_ratio": ht / rt,
                               "hit_shape": shape, "partial_fraction": shape.get("partial", 0) / tot,
                               "prefill_tokens_computed_later": sum(L["prefill_computed_later"] for L in Ls),
                               "prompt_tokens_later": sum(L["prompt_later"] for L in Ls),
                               "ctx_quantiles_per_rep": [L["ctx_quantiles"] for L in Ls],
                               "ctx_max": max(L["ctx_max"] for L in Ls),
                               "truncated": sum(L["truncated"] for L in Ls),
                               "admission_delay_mean_s": statistics.fmean(L["admission"]["mean_s"] for L in Ls),
                               "reuse_rate_per_rep": [L["m"]["reuse"][0] / L["m"]["reuse"][1] for L in Ls]}
    out["observed"] = obs
    full = len(obs) == 4
    null_sum = sum(abs(NULL_REUSE - v["reuse_rate"]) for v in obs.values())
    # observed cost ratios (shared by both predictors)
    cost_obs = {}
    for t in TOOLS:
        rows = []
        for r in range(REPS):
            kb, kk = runs.get(f"n{n}.{t}.GPU_LONG_BASE.r{r}"), runs.get(f"n{n}.{t}.GPU_LONG_KV.r{r}")
            if not (ok(kb) and ok(kk)):
                continue
            row = {"rep": r}
            for b in BOUNDS:
                row[f"R_RECON_{b}"] = kk["x"]["recon_per_turn_s"][b] / kb["x"]["recon_per_turn_s"][b]
            if kb["direct_ok"] and kk["direct_ok"]:
                row["R_DIRECT"] = kk["x"]["direct_per_turn_s"] / kb["x"]["direct_per_turn_s"]
            row["abs"] = {c: {"recon_lo_s": L["x"]["recon_per_turn_s"]["lo"], "recon_hi_s": L["x"]["recon_per_turn_s"]["hi"],
                              "direct_s": L["x"]["direct_per_turn_s"], "by_type": L["x"]["by_type"]}
                          for c, L in (("GPU_LONG_BASE", kb), ("GPU_LONG_KV", kk))}
            rows.append(row)
        ent = {"rows": rows, "replicates_judged": [x["rep"] for x in rows if "R_DIRECT" in x]}
        for k in ("R_DIRECT", "R_RECON_lo", "R_RECON_hi"):
            v = [x[k] for x in rows if k in x]
            ent[f"median_{k}"] = statistics.median(v) if v else None
        rd = [x["R_DIRECT"] for x in rows if "R_DIRECT" in x]
        if rd:
            ent["direct_ci95"] = list(G.boot_ci(rd, BOOT_SEED))
            ent["sign_test"] = G.sign_test(rd)
        cost_obs[t] = ent
    out["cost_observed"] = cost_obs
    preds, ver = {}, {}
    for pn in PREDICTORS:
        P = PJ["cells"][pn]
        pv: dict = {"reuse_cells": len(obs)}
        cells = {}
        for key, o in obs.items():
            t, c = key.split("/")
            cells[key] = {}
            for b in BOUNDS:
                p = P[t][b][c]
                cells[key][b] = {"reuse_rate": p["reuse_rate"], "token_reuse_ratio": p["token_reuse_ratio"],
                                 "partial_fraction": p["partial_fraction"],
                                 "prefill_tokens_computed_later": p["prefill_tokens_computed_later"],
                                 "queue_wait_mean_s": p["queue_wait_mean_s"],
                                 "err_req": p["reuse_rate"] - o["reuse_rate"],
                                 "err_tok": p["token_reuse_ratio"] - o["token_reuse_ratio"]}
        for b in BOUNDS:
            er = [cells[k][b]["err_req"] for k in cells]
            et = [cells[k][b]["err_tok"] for k in cells]
            pv[f"C1_reuse_req_{b}"] = {"mae": statistics.fmean(abs(e) for e in er) if er else None,
                                       "max": max((abs(e) for e in er), default=None),
                                       "pass": full and all(abs(e) <= TOL_REUSE for e in er)}
            pv[f"C2_reuse_tok_{b}"] = {"mae": statistics.fmean(abs(e) for e in et) if et else None,
                                       "max": max((abs(e) for e in et), default=None),
                                       "pass": full and all(abs(e) <= TOL_REUSE for e in et)}
            s = sum(abs(e) for e in er)
            pv[f"C3_reuse_skill_{b}"] = {"err_sum": s, "baseline_err_sum": null_sum, "baseline": NULL_REUSE,
                                         "verdict": "NA" if null_sum <= 1e-12 else ("PASS" if s <= 0.5 * null_sum else "FAIL")}
            pv[f"C3_token_skill_{b}"] = "NA (no preregistered baseline for the token metric)"
            checks = []
            for t in TOOLS:
                ent = cost_obs[t]
                jr = [x for x in ent["rows"] if "R_DIRECT" in x]
                if not jr:
                    checks.append(None)
                    continue
                rp = statistics.median(P[t][b]["R_PRED"]["per_rep"][x["rep"]] for x in jr)
                rr = statistics.median(x["R_DIRECT"] for x in jr)
                checks.append({"tool": t, "R_PRED": rp, "R_DIRECT": rr, "diff": rp - rr,
                               "pass": abs(rp - rr) <= TOL_COST})
            pv[f"C4_cost_{b}"] = ("NA" if any(x is None for x in checks) else
                                  {"checks": checks, "pass": all(x["pass"] for x in checks)})
            if any(x is None for x in checks):
                pv[f"C5_cost_skill_{b}"] = "NA"
            else:
                e, e0 = sum(abs(x["diff"]) for x in checks), sum(abs(1 - x["R_DIRECT"]) for x in checks)
                pv[f"C5_cost_skill_{b}"] = {"err_sum": e, "baseline_err_sum": e0,
                                            "verdict": "NA" if e0 <= 1e-12 else ("PASS" if e <= 0.5 * e0 else "FAIL")}
        preds[pn] = cells
        ver[pn] = pv

    def all_pass(pv, b):
        c4 = pv[f"C4_cost_{b}"]
        return (pv[f"C1_reuse_req_{b}"]["pass"] and pv[f"C2_reuse_tok_{b}"]["pass"]
                and pv[f"C3_reuse_skill_{b}"]["verdict"] == "PASS" and isinstance(c4, dict) and c4["pass"]
                and isinstance(pv[f"C5_cost_skill_{b}"], dict) and pv[f"C5_cost_skill_{b}"]["verdict"] == "PASS")

    q, c = ver["qL"], ver["current"]
    for b in BOUNDS:
        ver[f"all_pass_{b}"] = {pn: all_pass(ver[pn], b) for pn in PREDICTORS}
    ver["adoption_qL"] = {
        "primary_bound": PRIMARY,
        "qL_all_pass_primary": all_pass(q, PRIMARY),
        "mae_lower": q[f"C1_reuse_req_{PRIMARY}"]["mae"] < c[f"C1_reuse_req_{PRIMARY}"]["mae"],
        "max_lower": q[f"C1_reuse_req_{PRIMARY}"]["max"] < c[f"C1_reuse_req_{PRIMARY}"]["max"]}
    ver["adoption_qL"]["adopt"] = all(v for k, v in ver["adoption_qL"].items() if k != "primary_bound")
    if scope:
        ver["scope"] = "SCOPE_VIOLATION (preemption observed)"
    out["predicted"] = preds
    out["verdict"] = ver
    a.out.write_text(json.dumps(out, indent=1, default=str) + "\n")
    print(json.dumps(ver, indent=1, default=str))
    for k, v in obs.items():
        print(k, round(v["reuse_rate"], 3), round(v["token_reuse_ratio"], 3),
              {pn: {b: (round(preds[pn][k][b]["reuse_rate"], 3), round(preds[pn][k][b]["token_reuse_ratio"], 3))
                    for b in BOUNDS} for pn in PREDICTORS})
    for t in TOOLS:
        print(t, {k: v for k, v in cost_obs[t].items() if k.startswith("median_")})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
