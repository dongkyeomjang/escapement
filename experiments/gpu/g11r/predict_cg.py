#!/usr/bin/env python3
"""G-11(12/05) work A/C: CTXGROW plans, capacity, N selection, grid, frozen
predictions of the main predictor (``full``) and of the fixed-arrival model
(``fix_ref``), recommendation. Simulator only; run before any CTXGROW lifecycle.

Prereg: docs/research/gpu/G11R_CTXGROW_PREREG.md. Directive §3.

Rules (fixed in this file before it is run; the output is whatever it gives):

* Capacity (§3.3, GTASK08/G10 C rule): W = law max prompt + generation =
  1,600 + 7 x (512 + 256) + 256 = 7,232 -> BASE = 1 + 8 * ceil(W / 16) = 3,617
  blocks (active-request preemption structurally impossible). Every plan is
  checked against its own maximum too. POOL = BASE + DELTA, POOL2 = BASE + 2 DELTA,
  DELTA = 762 (GPU_LONG_KV - GPU_LONG_BASE).
* Main predictor (§3.2, = GTASK25): ``gpu_mt_sim`` LRU with
  ``price + c_long * (decode ctx - 128 * decodes)``, c_long of the G-10 long
  context microbenchmark, bounds lo and hi.
* cycle_s of plan (N, r): analytic v1 GPU instance on that plan, 4,379 blocks
  (= GPU_LONG_KV = BASE + 762), default grid, lo (G10 C rule; independent of DELTA).
* N scan (§3.4): N in SCAN_N, plans r0-r4, BASE, pooled reuse (hits / turn>=1
  summed over the 5 plans). First run scanned N 10-26 and found no N_S (BASE
  reuse >= 0.83 everywhere); the range was extended to 10-40 before any
  measurement (amendment in the prereg). N_A = the N whose BASE reuse lies in
  [0.75, 0.85] at both lo and hi, closest (lo/hi mean) to 0.80; N_S = same with
  [0.40, 0.60] and 0.50. Ties -> smaller N.
* DELTA check (§3.3): POOL reuse of N_A and N_S at lo and hi inside [0.4, 0.9].
  If not, DELTA_ALT is tried in order and the first that satisfies it is used
  (reported; the whole prediction is recomputed with it).
* POOL+GRID grid (rule 6 of GTASK08): B3 DP over the analytic model's h(n) for
  POOL at that N (lo), widths 1..8, 4 widths, plus 16. Analytic h is computed
  from plans r0-r4 of that N.
* Recommendation (§3.6 item 6): per N, candidates whose predicted cost ratio
  to BASE (mean of lo and hi, pooled price per call over r0-r4) is within 1 %
  of the lowest (ratio <= min * 1.01); among them the smallest pool, equal
  pool -> default grid. The argmin without the tolerance is also recorded.
  Both for ``full`` and ``fix_ref``.

usage: predict_cg.py --out <abs dir> [--jobs 24]
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import dataclasses
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
MT = REPO / "experiments/gpu/multiturn"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(MT))
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "src"))

import cg_plan as P  # noqa: E402
from gpu_mt_model import analytic, dp_grid, plan_samples  # noqa: E402
import gpu_mt_sim as S  # noqa: E402
from gpu_mt_sim import GpuConfig  # noqa: E402
import gpu_cost as C  # noqa: E402

CTX_LONG = REPO / "experiments/gpu/g10/ctx_long_result/summary.json"
C_LONG = json.loads(CTX_LONG.read_text())["F1"]["c_ms_per_token"]
L_PRICE = 128
SCAN_N = tuple(range(10, 41))
CYCLE_BLOCKS = 4379
REPS_MAIN, REPS_ALL = 5, 10
SEED0 = 20271200
BOUNDS = ("lo", "hi")
GRID0 = (1, 2, 4, 8, 16)
MAX_SEQS = 8
W_MAX = P.FIRST.high + (P.TURNS - 1) * (P.SEG_MAX + P.GEN.high) + P.GEN.high
BASE_BLOCKS = 1 + MAX_SEQS * math.ceil(W_MAX / 16)
DELTA0 = 762
DELTA_ALT = (762, 500, 1000, 381, 1524)
CFG_NAMES = ("BASE", "POOL", "POOL+GRID", "POOL2")
PLAN_DIR = HERE / "plans"
EVAL_S = 120.0
TOL_REC = 0.01


def seed_of(n: int, r: int) -> int:
    return SEED0 + 20 * n + r


def pid(n: int, r: int) -> str:
    return f"g11r-cg-n{n}-r{r}"


def cfgs(delta: int, grid: tuple[int, ...] | None) -> dict[str, GpuConfig]:
    out = {"BASE": GpuConfig("CG_BASE", BASE_BLOCKS, MAX_SEQS, GRID0),
           "POOL": GpuConfig("CG_POOL", BASE_BLOCKS + delta, MAX_SEQS, GRID0),
           "POOL2": GpuConfig("CG_POOL2", BASE_BLOCKS + 2 * delta, MAX_SEQS, GRID0)}
    if grid is not None:
        out["POOL+GRID"] = GpuConfig("CG_POOL+GRID", BASE_BLOCKS + delta, MAX_SEQS, tuple(grid))
    return out


class StepCostLong:
    """GTASK20 ``ctx`` form with c_long (= experiments/gpu/g10/predict_c.py)."""

    def __init__(self, c: float):
        self.c = c

    def __call__(self, *, decodes, prefill_tokens, grid, bound, decode_ctx):
        base = C.step_ms(decodes=decodes, prefill_tokens=prefill_tokens, grid=grid, bound=bound)
        return base + self.c * (decode_ctx - decodes * L_PRICE) if decodes else base


def load_plan(n: int, r: int):
    from continuum.workload.multiturn import MultiTurnPlan
    return MultiTurnPlan.from_json(json.loads((PLAN_DIR / f"{pid(n, r)}.json").read_text()))


def make_plan(job) -> dict:
    n, r = job
    path = PLAN_DIR / f"{pid(n, r)}.json"
    if path.exists():   # same code, same seed, same cycle rule (cache across reruns)
        plan = load_plan(n, r)
        assert plan.base_seed == seed_of(n, r) and plan.plan_id == pid(n, r)
        cyc = float(plan.spec["cycle_s"])
        sha = json.loads(path.read_text())["_sha256"]
    else:
        prov = P.build(n=n, seed=seed_of(n, r), plan_id=pid(n, r), cycle_s=6.0)
        cfgc = GpuConfig("CYCLE", CYCLE_BLOCKS, MAX_SEQS, GRID0)
        cyc = round(analytic(n, cfgc, plan_samples([prov]), bound="lo")["cycle_s"], 3)
        plan = P.build(n=n, seed=seed_of(n, r), plan_id=pid(n, r), cycle_s=cyc)
        sha = P.write(plan, path)
    mx = P.max_context_tokens(plan)
    need = 1 + MAX_SEQS * -(-mx // 16)
    if need > BASE_BLOCKS:
        raise SystemExit(f"{pid(n, r)}: needs {need} blocks > {BASE_BLOCKS}")
    return {"plan_id": pid(n, r), "n": n, "rep": r, "seed": seed_of(n, r), "cycle_s": cyc,
            "file": path.name, "content_sha256": sha, "file_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "max_context": mx, "preemption_blocks_needed": need, "stats": P.plan_stats(plan)}


def queue_steps(res, w0, w1) -> float | None:
    """Step-weighted mean of #{arrival <= t} - #{admit <= t} at window step starts (GTASK14)."""
    arr = sorted(q.arrival_s for q in res["requests"])
    adm = sorted(q.admit_s for q in res["requests"])
    import bisect
    xs = [bisect.bisect_right(arr, s.start_s) - bisect.bisect_right(adm, s.start_s)
          for s in res["steps"] if w0 <= s.start_s < w1]
    return statistics.fmean(xs) if xs else None


def sim_full(job) -> dict:
    n, r, cname, cfg, bound = job
    plan = load_plan(n, r)
    res = S.simulate(plan, cfg, eviction="lru", bound=bound, step_cost=StepCostLong(C_LONG))
    m = S.window_metrics(res, cfg, bound)
    w0, w1 = res["warmup_end_s"], res["eval_end_s"]
    ws = [s for s in res["steps"] if w0 <= s.start_s < w1]
    price = math.fsum(C.step_ms(decodes=s.decodes, prefill_tokens=s.prefill_tokens, grid=tuple(sorted(cfg.capture_sizes)),
                                bound=bound) for s in ws) / 1e3
    reqs = [q for q in res["requests"] if w0 <= q.arrival_s < w1]
    later = [q for q in reqs if q.turn > 0]
    per_turn = {}
    for k in range(1, P.TURNS):
        xs = [q for q in later if q.turn == k]
        if xs:
            per_turn[k] = {"n": len(xs), "hits": sum(1 for q in xs if q.hit > 0),
                           "hit_tokens": sum(q.hit for q in xs), "reusable_tokens": sum(q.reusable for q in xs),
                           "prompt_sum": sum(q.prompt for q in xs)}
    nw = m["requests_in_window"]
    return {"n": n, "rep": r, "config": cname, "bound": bound,
            "reuse": m["reuse"], "reuse_rate": m["reuse_rate"], "hit_tokens": m["hit_tokens"],
            "reusable_tokens": m["reusable_tokens"], "token_reuse_ratio": m["token_reuse_ratio"],
            "hit_shape": m["hit_shape"], "requests_in_window": nw, "price_s": price, "price_per_turn_s": price / nw,
            "simwall_s": math.fsum(s.duration_s for s in ws),
            "h_decode": dict(Counter(s.decodes for s in ws if s.decodes >= 1)),
            "queue_mean": queue_steps(res, w0, w1),
            "wait_mean_s": statistics.fmean(q.admit_s - q.arrival_s for q in reqs),
            "max_running": m["max_running"], "per_turn": per_turn, "warmup_end_s": w0}


# ---------------------------------------------------------------- unified engine (work C)

def _descriptor(cfg: GpuConfig, bound: str):
    import gpu_sim_parity as GP
    from continuum.substrate import ContextCost, Provenance
    GP.GPU_ROOT = REPO
    d = GP.descriptor(cfg.num_gpu_blocks, cfg.max_num_seqs, tuple(cfg.capture_sizes), cfg.budget, "lru", bound)
    prov = dict(d.provenance)
    prov["context_cost"] = Provenance("class", "GTASK25/G-10 ctx_long", "measured",
                                      "c_long ms/token over 128 tokens/request")
    cd = dataclasses.replace(d, context_cost=ContextCost(per_token=C_LONG, unit="ms",
                                                         reference_tokens_per_decode=L_PRICE), provenance=prov)
    return cd, d


def unified(job) -> dict:
    """model in {full, fix_ref}; fix_ref pins every arrival to BASE's full run
    of the same plan (run without the window rule so every request has a time),
    causal floor on (ARRIVAL_ABLATION_PLAN.md §2)."""
    n, r, cname, cfg, bound, model, base_cfg = job
    import gpu_sim_parity as GP
    from continuum.sim import SimConfig, simulate
    from continuum.sim import paged as PG
    from continuum.workload.multiturn import WindowRule, to_sim_inputs
    plan = load_plan(n, r)
    sessions, start, succ, slot_of = to_sim_inputs(plan)
    common = dict(max_running_requests=cfg.max_num_seqs, session_start_s=start, successor=succ,
                  semantics="descriptor", slot_of=tuple(slot_of), n_slots=plan.n_slots)
    kw = {}
    if model == "fix_ref":
        bd, _ = _descriptor(base_cfg, bound)
        ref = simulate(bd, sessions, SimConfig(**common))
        followers = {j for j in succ if j is not None}
        kw = {"fixed_arrivals": {(q.session, q.turn): q.arrival_s for q in ref.requests
                                 if q.turn >= 1 or q.session in followers},
              "fixed_arrivals_causal": True}
    d, price_d = _descriptor(cfg, bound)
    res = simulate(d, sessions, SimConfig(window_rule=WindowRule(cycle_s=float(plan.spec["cycle_s"])), **common, **kw))
    m = GP.window_metrics(res, d)
    w0, w1 = res.warmup_end_s, res.eval_end_s
    ws = [s for s in res.steps if w0 <= s.start_s < w1]
    price = GP.fsum(PG.step_ms(price_d, decodes=s.decodes, prefill_tokens=s.prefill_tokens) for s in ws) / 1e3
    reqs = [q for q in res.requests if w0 <= q.arrival_s < w1]
    later = [q for q in reqs if q.turn > 0]
    ht = sum(q.hit for q in later)
    rt = sum(q.reusable for q in later)
    return {"n": n, "rep": r, "config": cname, "bound": bound, "model": model,
            "reuse": m["reuse"], "reuse_rate": m["reuse_rate"], "requests_in_window": m["requests_in_window"],
            "price_s": price, "price_per_turn_s": price / m["requests_in_window"],
            "hit_tokens": ht, "reusable_tokens": rt}


# ---------------------------------------------------------------- aggregation

def pool_full(rs: list) -> dict:
    hits, tot = sum(x["reuse"][0] for x in rs), sum(x["reuse"][1] for x in rs)
    ht, rt = sum(x["hit_tokens"] for x in rs), sum(x["reusable_tokens"] for x in rs)
    h = Counter()
    for x in rs:
        h.update({int(k): v for k, v in x["h_decode"].items()})
    hs = sum(h.values())
    pt = defaultdict(lambda: Counter())
    for x in rs:
        for k, v in x["per_turn"].items():
            pt[int(k)].update(v)
    return {"reuse": [hits, tot], "reuse_rate": hits / tot, "hit_tokens": ht, "reusable_tokens": rt,
            "token_reuse_ratio": ht / rt,
            "price_per_turn_s": math.fsum(x["price_s"] for x in rs) / sum(x["requests_in_window"] for x in rs),
            "simwall_per_turn_s": math.fsum(x["simwall_s"] for x in rs) / sum(x["requests_in_window"] for x in rs),
            "requests_in_window": sum(x["requests_in_window"] for x in rs),
            "h_decode": {k: v / hs for k, v in sorted(h.items())},
            "queue_mean": statistics.fmean(x["queue_mean"] for x in rs),
            "wait_mean_s": statistics.fmean(x["wait_mean_s"] for x in rs),
            "per_turn": {k: {"reuse_rate": v["hits"] / v["n"], "token_ratio": v["hit_tokens"] / v["reusable_tokens"]
                             if v["reusable_tokens"] else None, "mean_prompt": v["prompt_sum"] / v["n"], "n": v["n"]}
                         for k, v in sorted(pt.items())},
            "per_rep": [{k: x[k] for k in ("rep", "reuse_rate", "token_reuse_ratio", "price_per_turn_s",
                                           "requests_in_window", "queue_mean", "max_running")} for x in rs]}


def recommend(ratio: dict[str, float], pools: dict[str, int], grids_default: dict[str, bool]) -> dict:
    lo = min(ratio.values())
    ok = [c for c in ratio if ratio[c] <= lo * (1 + TOL_REC)]
    rec = sorted(ok, key=lambda c: (pools[c], 0 if grids_default[c] else 1, CFG_NAMES.index(c)))[0]
    return {"recommended": rec, "within_1pct": ok, "argmin": min(ratio, key=lambda c: (ratio[c], CFG_NAMES.index(c))),
            "ratio_mean_lohi": ratio}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--jobs", type=int, default=24)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    PLAN_DIR.mkdir(parents=True, exist_ok=True)
    ex = ProcessPoolExecutor(a.jobs)
    log = {"inputs": {"c_long_ms_per_token": C_LONG, "ctx_long_sha256": hashlib.sha256(CTX_LONG.read_bytes()).hexdigest(),
                      "segment_table_sha256": hashlib.sha256(P.SEG_TABLE.read_bytes()).hexdigest(),
                      "gap_file_sha256": hashlib.sha256(Path(P.GAP_FILE).read_bytes()).hexdigest(),
                      "W_max": W_MAX, "base_blocks": BASE_BLOCKS, "python": sys.version,
                      "code_sha256": {f: hashlib.sha256(p.read_bytes()).hexdigest() for f, p in
                                      {"predict_cg.py": HERE / "predict_cg.py", "cg_plan.py": HERE / "cg_plan.py",
                                       "gpu_mt_sim.py": MT / "gpu_mt_sim.py", "gpu_cost.py": MT / "gpu_cost.py",
                                       "gpu_mt_model.py": MT / "gpu_mt_model.py",
                                       "paged.py": REPO / "src/continuum/sim/paged.py"}.items()}}}
    # --- scan with DELTA0 plans (cycle_s depends on POOL = BASE + delta)
    index = list(ex.map(make_plan, [(n, r) for n in SCAN_N for r in range(REPS_MAIN)]))
    for delta in DELTA_ALT:
        c0 = cfgs(delta, None)
        jobs = [(n, r, cn, c0[cn], b) for n in SCAN_N for r in range(REPS_MAIN) for cn in ("BASE", "POOL")
                for b in BOUNDS]
        runs = list(ex.map(sim_full, jobs))
        scan = []
        for n in SCAN_N:
            row = {"n": n}
            for cn in ("BASE", "POOL"):
                for b in BOUNDS:
                    rs = [x for x in runs if (x["n"], x["config"], x["bound"]) == (n, cn, b)]
                    row[f"{cn}_{b}"] = sum(x["reuse"][0] for x in rs) / sum(x["reuse"][1] for x in rs)
                    row[f"{cn}_{b}_queue"] = statistics.fmean(x["queue_mean"] for x in rs)
            scan.append(row)

        def pick(lo_, hi_, mid):
            el = [s for s in scan if all(lo_ <= s[f"BASE_{b}"] <= hi_ for b in BOUNDS)]
            return min(el, key=lambda s: (abs((s["BASE_lo"] + s["BASE_hi"]) / 2 - mid), s["n"]))["n"] if el else None
        n_a, n_s = pick(0.75, 0.85, 0.80), pick(0.40, 0.60, 0.50)
        ok = n_a is not None and n_s is not None and all(
            0.4 <= s[f"POOL_{b}"] <= 0.9 for s in scan if s["n"] in (n_a, n_s) for b in BOUNDS)
        log.setdefault("delta_tries", []).append({"delta": delta, "scan": scan, "N_A": n_a, "N_S": n_s, "ok": ok})
        print("delta", delta, "N_A", n_a, "N_S", n_s, "ok", ok, flush=True)
        for s in scan:
            print({k: (round(v, 3) if isinstance(v, float) else v) for k, v in s.items()}, flush=True)
        if ok or n_a is None or n_s is None:
            break
    index += list(ex.map(make_plan, [(n, r) for n in (n_a, n_s) if n is not None
                                     for r in range(REPS_MAIN, REPS_ALL)]))
    log["plans"] = index
    log["delta"], log["N_A"], log["N_S"] = delta, n_a, n_s
    if not ok:
        (a.out / "PREDICT_LOG.json").write_text(json.dumps(log, indent=1) + "\n")
        print("NO VALID DESIGN", flush=True)
        return 3
    ns = (n_a, n_s)
    # --- grids (rule 6)
    grids = {}
    for n in ns:
        st = plan_samples([load_plan(n, r) for r in range(REPS_MAIN)])
        an = analytic(n, cfgs(delta, None)["POOL"], st, bound="lo")
        grids[n] = {"grid": list(dp_grid(an["h"], top=MAX_SEQS, k=4)), "h": an["h"]}
    log["grids"] = {str(n): g for n, g in grids.items()}
    # --- full predictions, r0-r9
    jobs = [(n, r, cn, cfgs(delta, grids[n]["grid"])[cn], b) for n in ns for r in range(REPS_ALL)
            for cn in CFG_NAMES for b in BOUNDS]
    runs = list(ex.map(sim_full, jobs))
    # --- unified engine: full (reproduction check) and fix_ref
    ujobs = [(n, r, cn, cfgs(delta, grids[n]["grid"])[cn], b, mdl, cfgs(delta, None)["BASE"])
             for n in ns for r in range(REPS_ALL) for cn in CFG_NAMES for b in BOUNDS for mdl in ("full", "fix_ref")]
    uruns = list(ex.map(unified, ujobs))
    repro_bad = []
    for u in uruns:
        if u["model"] != "full":
            continue
        g = next(x for x in runs if (x["n"], x["rep"], x["config"], x["bound"]) == (u["n"], u["rep"], u["config"], u["bound"]))
        for k in ("reuse", "requests_in_window"):
            if g[k] != u[k]:
                repro_bad.append((u["n"], u["rep"], u["config"], u["bound"], k, g[k], u[k]))
        if abs(g["price_per_turn_s"] - u["price_per_turn_s"]) > 1e-9:
            repro_bad.append((u["n"], u["rep"], u["config"], u["bound"], "price", g["price_per_turn_s"], u["price_per_turn_s"]))
    for u in uruns:
        if u["model"] == "fix_ref" and u["config"] == "BASE":
            f = next(x for x in uruns if x["model"] == "full" and (x["n"], x["rep"], x["config"], x["bound"]) ==
                     (u["n"], u["rep"], "BASE", u["bound"]))
            if (f["reuse"], f["requests_in_window"]) != (u["reuse"], u["requests_in_window"]):
                repro_bad.append((u["n"], u["rep"], "BASE", u["bound"], "fix_ref!=full", f["reuse"], u["reuse"]))
    log["unified_reproduction"] = {"checked": sum(1 for u in uruns if u["model"] == "full"), "mismatches": repro_bad[:50],
                                   "n_mismatch": len(repro_bad)}
    print("unified reproduction mismatches", len(repro_bad), flush=True)
    pools = {cn: c.num_gpu_blocks for cn, c in cfgs(delta, grids[ns[0]]["grid"]).items()}
    gdef = {"BASE": True, "POOL": True, "POOL2": True, "POOL+GRID": False}
    pred = {"rule": "see predict_cg.py docstring", "delta": delta, "N_A": n_a, "N_S": n_s,
            "configs": {str(n): {cn: dataclasses.asdict(c) for cn, c in cfgs(delta, grids[n]["grid"]).items()} for n in ns},
            "cells": {}, "selection": {}}
    for n in ns:
        for reps_key, reps in (("r0-4", range(REPS_MAIN)), ("r0-9", range(REPS_ALL)), ("r5-9", range(REPS_MAIN, REPS_ALL))):
            for b in BOUNDS:
                cell = {}
                for cn in CFG_NAMES:
                    rs = sorted((x for x in runs if (x["n"], x["config"], x["bound"]) == (n, cn, b) and x["rep"] in reps),
                                key=lambda x: x["rep"])
                    cell[cn] = pool_full(rs)
                for cn in CFG_NAMES:
                    base_rs = cell["BASE"]["per_rep"]
                    per = [x["price_per_turn_s"] / y["price_per_turn_s"] for x, y in zip(cell[cn]["per_rep"], base_rs)]
                    cell[cn]["R_PRED_per_rep"] = per
                    cell[cn]["R_PRED_median"] = statistics.median(per)
                    cell[cn]["R_PRED_pooled"] = cell[cn]["price_per_turn_s"] / cell["BASE"]["price_per_turn_s"]
                    cell[cn]["calls_ratio"] = cell[cn]["requests_in_window"] / cell["BASE"]["requests_in_window"]
                    cell[cn]["regime"] = "queue" if cell[cn]["queue_mean"] >= 0.1 else "no_queue"
                    for mdl in ("full", "fix_ref"):
                        us = [u for u in uruns if (u["n"], u["config"], u["bound"], u["model"]) == (n, cn, b, mdl)
                              and u["rep"] in reps]
                        ub = [u for u in uruns if (u["n"], u["config"], u["bound"], u["model"]) == (n, "BASE", b, mdl)
                              and u["rep"] in reps]
                        hits, tot = sum(u["reuse"][0] for u in us), sum(u["reuse"][1] for u in us)
                        ppt = math.fsum(u["price_s"] for u in us) / sum(u["requests_in_window"] for u in us)
                        bpt = math.fsum(u["price_s"] for u in ub) / sum(u["requests_in_window"] for u in ub)
                        tok = (sum(u["hit_tokens"] for u in us) / sum(u["reusable_tokens"] for u in us)
                               if us and us[0]["hit_tokens"] is not None else None)
                        cell[cn][f"unified_{mdl}"] = {
                            "reuse_rate": hits / tot, "token_reuse_ratio": tok, "price_per_turn_s": ppt,
                            "R_PRED_pooled": ppt / bpt,
                            "R_PRED_median": statistics.median(
                                [u["price_per_turn_s"] / v["price_per_turn_s"] for u, v in
                                 zip(sorted(us, key=lambda u: u["rep"]), sorted(ub, key=lambda u: u["rep"]))]),
                            "requests_in_window": sum(u["requests_in_window"] for u in us),
                            "calls_ratio": sum(u["requests_in_window"] for u in us) / sum(u["requests_in_window"] for u in ub)}
                pred["cells"].setdefault(str(n), {}).setdefault(reps_key, {})[b] = cell
            for mdl in ("full", "fix_ref"):
                def rr(cn, b):
                    c = pred["cells"][str(n)][reps_key][b][cn]
                    return c["R_PRED_pooled"] if mdl == "full" else c["unified_fix_ref"]["R_PRED_pooled"]
                ratio = {cn: (rr(cn, "lo") + rr(cn, "hi")) / 2 for cn in CFG_NAMES}
                pred["selection"].setdefault(str(n), {}).setdefault(reps_key, {})[mdl] = recommend(ratio, pools, gdef)
    (a.out / "PREDICT_LOG.json").write_text(json.dumps(log, indent=1) + "\n")
    (PLAN_DIR / "INDEX.json").write_text(json.dumps(
        [e for e in index if e["n"] in ns], indent=1) + "\n")
    (PLAN_DIR / "CONFIGS.json").write_text(json.dumps(pred["configs"], indent=1) + "\n")
    (PLAN_DIR / "PREDICTIONS_CTXGROW.json").write_text(json.dumps(pred, indent=1) + "\n")
    sel = {str(n): {"full": pred["selection"][str(n)]["r0-4"]["full"],
                    "fix_ref": pred["selection"][str(n)]["r0-4"]["fix_ref"],
                    "r0-9_full": pred["selection"][str(n)]["r0-9"]["full"]} for n in ns}
    (PLAN_DIR / "SELECTION_CTXGROW.json").write_text(json.dumps(sel, indent=1) + "\n")
    # drop scan-only plan files of other N
    for e in index:
        if e["n"] not in ns:
            (PLAN_DIR / e["file"]).unlink()
    print(json.dumps(sel, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
