#!/usr/bin/env python3
"""Workload-fixed arrival times (``fix_iso``) on the CTXGROW cells, recorded
before the measured values of that run are available.

The GPU session preregistered ``full`` and ``fix_ref`` for CTXGROW
(``experiments/gpu/g11r/plans/PREDICTIONS_CTXGROW.json``, commit ``a541581`` on
``gpu-a6000``). This adds the third model of ARRIVAL_ABLATION_PLAN.md section 2
for the same plans, configurations, cost bounds and aggregation: every arrival
pinned to the time it has when each slot runs alone, floored at the completion
that releases it. Nothing else differs from ``predict_cg.unified``.

Inputs are read from a git ref (plans, configurations, c_long, the committed
predictions); the script touches no measured file. ``full`` is recomputed and
must equal the committed ``unified_full`` values.

    env -u PYTHONPATH python3 experiments/npu/analysis/arrival_ablation_ctxgrow.py \
        --ref origin/gpu-a6000 --out-dir docs/research/arrival_ablation/ctxgrow
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import dataclasses
import json
import math
from pathlib import Path
import statistics
import subprocess
import sys

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "tests"))

import gpu_sim_parity as GP  # noqa: E402
from continuum.sim import SimConfig, simulate  # noqa: E402
from continuum.sim import paged as PG  # noqa: E402
from continuum.substrate import ContextCost, Provenance  # noqa: E402
from continuum.workload.multiturn import MultiTurnPlan, WindowRule, to_sim_inputs  # noqa: E402

G = "experiments/gpu/g11r/plans"
CFG_NAMES = ("BASE", "POOL", "POOL+GRID", "POOL2")
BOUNDS = ("lo", "hi")
L_PRICE = 128
TOL_REC = 0.01
REP_SETS = (("r0-4", range(5)), ("r0-9", range(10)), ("r5-9", range(5, 10)))


def show(ref: str, path: str) -> str:
    return subprocess.run(["git", "-C", str(REPO), "show", f"{ref}:{path}"],
                          check=True, capture_output=True, text=True).stdout


def descriptor(cfg: dict, bound: str, c_long: float):
    """``predict_cg._descriptor``: (time descriptor with c_long, price descriptor)."""
    GP.GPU_ROOT = REPO
    d = GP.descriptor(cfg["num_gpu_blocks"], cfg["max_num_seqs"], tuple(cfg["capture_sizes"]),
                      cfg["budget"], "lru", bound)
    prov = dict(d.provenance)
    prov["context_cost"] = Provenance("class", "GTASK25/G-10 ctx_long", "measured",
                                      "c_long ms/token over 128 tokens/request")
    return dataclasses.replace(d, context_cost=ContextCost(per_token=c_long, unit="ms",
                                                           reference_tokens_per_decode=L_PRICE),
                               provenance=prov), d


def run_plan(job) -> list[dict]:
    n, r, plan_json, cfgs, bound, c_long = job
    plan = MultiTurnPlan.from_json(plan_json)
    sessions, start, succ, slot_of = to_sim_inputs(plan)
    followers = {j for j in succ if j is not None}
    seqs = cfgs["BASE"]["max_num_seqs"]
    # each slot on its own, BASE configuration, run to the end
    iso = {}
    bd, _ = descriptor(cfgs["BASE"], bound, c_long)
    for slot in sorted(set(slot_of)):
        members = [i for i in range(len(sessions)) if slot_of[i] == slot]
        local = {g: k for k, g in enumerate(members)}
        res = simulate(bd, [sessions[g] for g in members], SimConfig(
            max_running_requests=seqs, session_start_s=tuple(start[g] for g in members),
            successor=tuple(local[succ[g]] if succ[g] is not None else None for g in members),
            semantics="descriptor"))
        for q in res.requests:
            g = members[q.session]
            if q.turn >= 1 or g in followers:
                iso[(g, q.turn)] = q.arrival_s
    out = []
    common = dict(max_running_requests=seqs, session_start_s=start, successor=succ,
                  semantics="descriptor", slot_of=tuple(slot_of), n_slots=plan.n_slots)
    for cname in CFG_NAMES:
        d, price_d = descriptor(cfgs[cname], bound, c_long)
        for model, kw in (("full", {}),
                          ("fix_iso", {"fixed_arrivals": iso, "fixed_arrivals_causal": True})):
            res = simulate(d, sessions, SimConfig(
                window_rule=WindowRule(cycle_s=float(plan.spec["cycle_s"])), **common, **kw))
            m = GP.window_metrics(res, d)
            w0, w1 = res.warmup_end_s, res.eval_end_s
            ws = [s for s in res.steps if w0 <= s.start_s < w1]
            price = GP.fsum(PG.step_ms(price_d, decodes=s.decodes, prefill_tokens=s.prefill_tokens)
                            for s in ws) / 1e3
            later = [q for q in res.requests if w0 <= q.arrival_s < w1 and q.turn > 0]
            out.append({"n": n, "rep": r, "config": cname, "bound": bound, "model": model,
                        "reuse": m["reuse"], "requests_in_window": m["requests_in_window"],
                        "turn_ge1": len(later), "price_s": price,
                        "hit_tokens": sum(q.hit for q in later),
                        "reusable_tokens": sum(q.reusable for q in later)})
    return out


def pool(us: list[dict], ub: list[dict]) -> dict:
    ppt = math.fsum(u["price_s"] for u in us) / sum(u["requests_in_window"] for u in us)
    bpt = math.fsum(u["price_s"] for u in ub) / sum(u["requests_in_window"] for u in ub)
    return {"reuse_rate": sum(u["reuse"][0] for u in us) / sum(u["reuse"][1] for u in us),
            "token_reuse_ratio": sum(u["hit_tokens"] for u in us) / sum(u["reusable_tokens"] for u in us),
            "price_per_turn_s": ppt, "R_PRED_pooled": ppt / bpt,
            "requests_in_window": sum(u["requests_in_window"] for u in us),
            "calls_ratio": sum(u["requests_in_window"] for u in us) / sum(u["requests_in_window"] for u in ub),
            "turn_ge1": sum(u["turn_ge1"] for u in us),
            "turn_ge1_ratio": sum(u["turn_ge1"] for u in us) / sum(u["turn_ge1"] for u in ub)}


def recommend(ratio: dict, pools: dict) -> dict:
    """predict_cg.recommend: within 1 % of the lowest, then smallest pool, then default grid."""
    lo = min(ratio.values())
    ok = [c for c in ratio if ratio[c] <= lo * (1 + TOL_REC)]
    rec = sorted(ok, key=lambda c: (pools[c], 0 if c != "POOL+GRID" else 1, CFG_NAMES.index(c)))[0]
    return {"recommended": rec, "within_1pct": ok,
            "argmin": min(ratio, key=lambda c: (ratio[c], CFG_NAMES.index(c))), "ratio_mean_lohi": ratio}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--ref", default="origin/gpu-a6000")
    ap.add_argument("--out-dir", type=Path, required=True)
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    ref_sha = subprocess.run(["git", "-C", str(REPO), "rev-parse", a.ref], check=True,
                             capture_output=True, text=True).stdout.strip()
    configs = json.loads(show(a.ref, f"{G}/CONFIGS.json"))
    committed = json.loads(show(a.ref, f"{G}/PREDICTIONS_CTXGROW.json"))
    c_long = json.loads(show(a.ref, "experiments/gpu/g10/ctx_long_result/summary.json"))["F1"]["c_ms_per_token"]
    ns = sorted(int(n) for n in configs)
    jobs = [(n, r, json.loads(show(a.ref, f"{G}/g11r-cg-n{n}-r{r}.json")), configs[str(n)], b, c_long)
            for n in ns for r in range(10) for b in BOUNDS]
    with ProcessPoolExecutor(a.workers) as ex:
        runs = [u for chunk in ex.map(run_plan, jobs, chunksize=1) for u in chunk]

    def sel(n, cn, b, model, reps):
        return sorted((u for u in runs if (u["n"], u["config"], u["bound"], u["model"]) == (n, cn, b, model)
                       and u["rep"] in reps), key=lambda u: u["rep"])

    bad = []
    out = {"ref": a.ref, "ref_commit": ref_sha, "c_long_ms_per_token": c_long, "cells": {}, "selection": {}}
    for n in ns:
        pools = {cn: configs[str(n)][cn]["num_gpu_blocks"] for cn in CFG_NAMES}
        for key, reps in REP_SETS:
            for b in BOUNDS:
                cell = {}
                for cn in CFG_NAMES:
                    cell[cn] = {m: pool(sel(n, cn, b, m, reps), sel(n, "BASE", b, m, reps))
                                for m in ("full", "fix_iso")}
                    want = committed["cells"][str(n)][key][b][cn]["unified_full"]
                    got = cell[cn]["full"]
                    for k in ("reuse_rate", "token_reuse_ratio", "R_PRED_pooled", "requests_in_window"):
                        if abs(got[k] - want[k]) > 1e-12:
                            bad.append(f"N{n} {key} {b} {cn} {k}: {got[k]!r} != {want[k]!r}")
                out["cells"].setdefault(str(n), {}).setdefault(key, {})[b] = cell
            ratio = {cn: statistics.fmean(out["cells"][str(n)][key][b][cn]["fix_iso"]["R_PRED_pooled"]
                                          for b in BOUNDS) for cn in CFG_NAMES}
            out["selection"].setdefault(str(n), {})[key] = {"fix_iso": recommend(ratio, pools)}
    print(f"regression: full reproduces committed unified_full, {len(bad)} mismatches")
    for x in bad[:20]:
        print("  " + x)
    if bad:
        return 1
    a.out_dir.mkdir(parents=True, exist_ok=True)
    (a.out_dir / "PREDICTIONS_CTXGROW_FIX_ISO.json").write_text(json.dumps(out, indent=1) + "\n")

    def avg(n, cn, m, k, key="r0-4"):
        return statistics.fmean(out["cells"][str(n)][key][b][cn][m][k] for b in BOUNDS)

    L = ["# CTXGROW — 워크로드로 고정한 재도착 시각 모형(`fix_iso`)의 예측\n",
         "`experiments/npu/analysis/arrival_ablation_ctxgrow.py`의 출력이다. 손으로 고치지 않는다. "
         f"입력은 `{a.ref}`(`{ref_sha[:7]}`)의 plan·구성·`c_long`이며 측정 파일은 읽지 않았다. "
         "`full`은 그 commit의 `unified_full`을 재현한다. 값은 prefill 비용 하한·상한 두 설정의 평균, plan r0–r4.\n",
         "| N | 구성 | 요청 단위 재사용률: 완료 기반 / 워크로드 고정 | token 단위: 완료 기반 / 워크로드 고정 | 비용 비: 완료 기반 / 워크로드 고정 | 호출 수 비: 완료 기반 / 워크로드 고정 |",
         "|---|---|---|---|---|---|"]
    for n in ns:
        for cn in CFG_NAMES:
            L.append(f"| {n} | {cn} | " + " | ".join(
                f"{avg(n, cn, 'full', k):.3f} / {avg(n, cn, 'fix_iso', k):.3f}"
                for k in ("reuse_rate", "token_reuse_ratio", "R_PRED_pooled", "calls_ratio")) + " |")
    L += ["", "## 추천 구성 (예측 비용 비가 최저의 1 % 이내인 후보 중 pool이 가장 작은 것)\n",
          "| N | 워크로드 고정 모형의 추천 | 1 % 이내 후보 | 허용 폭 없는 최저 |", "|---|---|---|---|"]
    for n in ns:
        s = out["selection"][str(n)]["r0-4"]["fix_iso"]
        L.append(f"| {n} | {s['recommended']} | {', '.join(s['within_1pct'])} | {s['argmin']} |")
    L.append("")
    (a.out_dir / "CTXGROW_FIX_ISO.md").write_text("\n".join(L))
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
