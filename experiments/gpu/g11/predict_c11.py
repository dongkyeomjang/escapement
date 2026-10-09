#!/usr/bin/env python3
"""G-11 C: new plans and two frozen predictors for the long-tool-output check.

Prereg: docs/research/gpu/G11_C_PREREG.md. Run once, before any C lifecycle.

Plans: N = 24 (the G-10 C choice), r = 0..9, seeds 20265200 + r, the G-10 C law
and pairing (SHORT_TOOL later segment 8, LONG_TOOL 512, same plan_id / seed,
cycle_s from the LONG_TOOL plan, analytic GPU_LONG_KV lo); pools GPU_LONG_BASE
3,617 / GPU_LONG_KV 4,379 (g10/predict_c.py constants); every plan must keep
active preemption structurally impossible (blocks needed <= 3,617).

Predictors (both frozen, both bounds):
  current : multiturn/gpu_mt_sim.py + g10/predict_c.StepCostLong(c_long)  (= G-10 C)
  qL      : g11/gpu_mt_sim_qL.py + StepCostQL(c_long, gamma)
            step time = price + c_long * (decode ctx - 128 d) + gamma * sum(chunk x ctx before)
            gamma = G-11 D model M1 fitted on D lifecycles 0, 1 (d_result/analysis.json)
The price function and the cost definition (price over simulated window
steps per window request) are unchanged; only the event timing input differs.

usage: predict_c11.py --out <abs json> [--jobs 24]
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
from pathlib import Path
import statistics
import sys

HERE = Path(__file__).resolve().parent
G10 = HERE.parent / "g10"
MT = HERE.parent / "multiturn"
REPO = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(G10))
sys.path.insert(0, str(MT))
sys.path.insert(0, str(REPO / "experiments/npu/stage3"))

import make_plan as MP  # noqa: E402
from gpu_mt_model import analytic, plan_samples  # noqa: E402
import gpu_mt_sim as S  # noqa: E402
import gpu_mt_sim_qL as SQ  # noqa: E402
import gpu_cost as C  # noqa: E402
from predict_blind import GAP, L_PRICE  # noqa: E402
import predict_c as PC  # noqa: E402

N = 24
REPS = 10
SEED0 = 20265200
BOUNDS = PC.BOUNDS
GRID = PC.GRID
CFGS = PC.CFGS
TOOLS = {"SHORT_TOOL": 8, "LONG_TOOL": PC.long_segment()}
PLAN_DIR = HERE / "plans_c"
CTX = json.loads((G10 / "ctx_long_result" / "summary.json").read_text())
C_LONG = CTX["F1"]["c_ms_per_token"]
DRES = HERE / "d_result" / "analysis.json"
GAMMA = json.loads(DRES.read_text())["fits"]["M1"]["gamma_ms_per_token2"]


class StepCostQL:
    def __init__(self, c: float, gamma: float):
        self.c, self.gamma = c, gamma

    def __call__(self, *, decodes, prefill_tokens, grid, bound, decode_ctx, prefill_qL):
        base = C.step_ms(decodes=decodes, prefill_tokens=prefill_tokens, grid=grid, bound=bound)
        if decodes:
            base += self.c * (decode_ctx - decodes * L_PRICE)
        return base + self.gamma * prefill_qL


def plan_path(r: int, tool: str) -> Path:
    return PLAN_DIR / f"g11c-n{N}-r{r}-{tool.split('_')[0].lower()}.json"


def run_one(job) -> dict:
    r, tool, cname, bound, pred, gamma = job
    from continuum.workload.multiturn import MultiTurnPlan
    cfg = CFGS[cname]
    plan = MultiTurnPlan.from_json(json.loads(plan_path(r, tool).read_text()))
    if pred == "current":
        res = S.simulate(plan, cfg, eviction="lru", bound=bound, step_cost=PC.StepCostLong(C_LONG))
        m = S.window_metrics(res, cfg, bound)
    else:
        res = SQ.simulate(plan, cfg, eviction="lru", bound=bound, step_cost=StepCostQL(C_LONG, gamma))
        m = SQ.window_metrics(res, cfg, bound)
    w0, w1 = res["warmup_end_s"], res["eval_end_s"]
    ws = [s for s in res["steps"] if w0 <= s.start_s < w1]
    price = sum(C.step_ms(decodes=s.decodes, prefill_tokens=s.prefill_tokens, grid=GRID, bound=bound)
                for s in ws) / 1e3
    reqs = [q for q in res["requests"] if w0 <= q.arrival_s < w1]
    later = [q for q in reqs if q.turn > 0]
    waits = sorted(q.admit_s - q.arrival_s for q in reqs)
    nw = m["requests_in_window"]
    return {"rep": r, "tool": tool, "config": cname, "bound": bound, "predictor": pred,
            "reuse": m["reuse"], "reuse_rate": m["reuse_rate"],
            "hit_tokens": m["hit_tokens"], "reusable_tokens": m["reusable_tokens"],
            "token_reuse_ratio": m["token_reuse_ratio"], "hit_shape": m["hit_shape"],
            "prefill_tokens_computed_later": sum(q.prompt - q.hit for q in later),
            "prompt_tokens_later": sum(q.prompt for q in later),
            "requests_in_window": nw, "price_s": price, "price_per_turn_s": price / nw,
            "simwall_per_turn_s": sum(s.duration_s for s in ws) / nw,
            "queue_wait_mean_s": statistics.fmean(waits) if waits else None,
            "max_running": m["max_running"], "warmup_end_s": w0}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--jobs", type=int, default=24)
    a = ap.parse_args()
    from continuum.workload.multiturn import MultiTurnPlan
    PLAN_DIR.mkdir(parents=True, exist_ok=True)
    seg = TOOLS["LONG_TOOL"]
    index = []
    for r in range(REPS):
        pid = f"g11c-n{N}-r{r}"
        seed = SEED0 + r
        prov = MP.build(n=N, seed=seed, plan_id=pid, cycle_s=6.0, gap=GAP, later=f"fixed:{seg}")
        cyc = round(analytic(N, CFGS["GPU_LONG_KV"], plan_samples([prov]), bound="lo")["cycle_s"], 3)
        row = {"plan_id": pid, "rep": r, "seed": seed, "cycle_s": cyc}
        plans = {}
        for tool, sg in TOOLS.items():
            plan = MP.build(n=N, seed=seed, plan_id=pid, cycle_s=cyc, gap=GAP, later=f"fixed:{sg}")
            path = plan_path(r, tool)
            sha = MP.write(plan, path)
            mx = MP.max_context_tokens(plan)
            need = 1 + PC.MAX_SEQS * -(-mx // 16)
            if mx > PC.MAX_LEN or need > PC.BASE_BLOCKS:
                raise SystemExit(f"{pid} {tool}: max context {mx}, blocks {need} > {PC.BASE_BLOCKS} -> C out of scope")
            plans[tool] = MultiTurnPlan.from_json(json.loads(path.read_text()))
            row[tool] = {"file": path.name, "content_sha256": sha,
                         "file_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                         "max_context": mx, "preemption_blocks_needed": need}
        for s1, s2 in zip(plans["SHORT_TOOL"].slots, plans["LONG_TOOL"].slots):
            assert s1.start_s == s2.start_s
            for x, y in zip(s1.sessions, s2.sessions):
                assert x.session_id == y.session_id and len(x.turns) == len(y.turns)
                for t, u in zip(x.turns, y.turns):
                    assert (t.generation_tokens, t.gap_after_s, t.text_seed) == \
                        (u.generation_tokens, u.gap_after_s, u.text_seed)
                    assert t.index > 0 or t.new_segment_tokens == u.new_segment_tokens
        index.append(row)
        print(pid, seed, cyc, row["SHORT_TOOL"]["max_context"], row["LONG_TOOL"]["max_context"],
              row["LONG_TOOL"]["preemption_blocks_needed"], flush=True)
    (PLAN_DIR / "INDEX.json").write_text(json.dumps(index, indent=2) + "\n")
    # regression: the qL simulator with gamma = 0 equals the current predictor
    with ProcessPoolExecutor(4) as ex:
        reg = list(ex.map(run_one, [(0, "LONG_TOOL", c, "lo", p, 0.0) for c in CFGS for p in ("current", "qL")]))
    for i in (0, 2):
        x, y = reg[i], reg[i + 1]
        assert (x["reuse"], x["price_s"], x["simwall_per_turn_s"]) == (y["reuse"], y["price_s"], y["simwall_per_turn_s"]), \
            "qL simulator with gamma 0 differs from the current simulator"
    jobs = [(r, t, cn, b, p, GAMMA) for r in range(REPS) for t in TOOLS for cn in CFGS for b in BOUNDS
            for p in ("current", "qL")]
    with ProcessPoolExecutor(a.jobs) as ex:
        runs = list(ex.map(run_one, jobs))
    cells: dict = {}
    for p in ("current", "qL"):
        for t in TOOLS:
            for b in BOUNDS:
                per = {cn: sorted((x for x in runs if (x["predictor"], x["tool"], x["bound"], x["config"]) == (p, t, b, cn)),
                                  key=lambda x: x["rep"]) for cn in CFGS}
                cell = {cn: PC.pool_cell(rs) for cn, rs in per.items()}
                rat = [k["price_per_turn_s"] / bb["price_per_turn_s"]
                       for k, bb in zip(per["GPU_LONG_KV"], per["GPU_LONG_BASE"])]
                cell["R_PRED"] = {"per_rep": rat, "median": statistics.median(rat)}
                cells.setdefault(p, {}).setdefault(t, {})[b] = cell
    out = {"inputs": {"n": N, "c_long_ms_per_token": C_LONG, "gamma_ms_per_token2": GAMMA,
                      "d_result_sha256": hashlib.sha256(DRES.read_bytes()).hexdigest(),
                      "L_PRICE": L_PRICE, "long_segment": seg,
                      "gpu_long_base_blocks": PC.BASE_BLOCKS, "gpu_long_kv_blocks": PC.KV_BLOCKS,
                      "gpu_cost_sha256": hashlib.sha256((MT / "gpu_cost.py").read_bytes()).hexdigest(),
                      "gpu_mt_sim_sha256": hashlib.sha256((MT / "gpu_mt_sim.py").read_bytes()).hexdigest(),
                      "gpu_mt_sim_qL_sha256": hashlib.sha256((HERE / "gpu_mt_sim_qL.py").read_bytes()).hexdigest(),
                      "regression_gamma0_equal": True, "python": sys.version},
           "plans": index, "cells": cells}
    a.out.write_text(json.dumps(out, indent=1) + "\n")
    print("sha256", hashlib.sha256(a.out.read_bytes()).hexdigest())
    print("gamma", GAMMA, "c_long", C_LONG, "blocks", PC.BASE_BLOCKS, PC.KV_BLOCKS)
    for p in ("current", "qL"):
        for t in TOOLS:
            for b in BOUNDS:
                c = cells[p][t][b]
                print(p, t, b, {cn: (round(c[cn]["reuse_rate"], 3), round(c[cn]["token_reuse_ratio"], 3))
                                for cn in CFGS}, "R", round(c["R_PRED"]["median"], 4))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
