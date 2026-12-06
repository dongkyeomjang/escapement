#!/usr/bin/env python3
"""Fixed re-arrival times against completion-driven re-arrival, GPU steady state.

The block-pool counterpart of ``arrival_ablation_mt.py`` (definitions:
docs/research/ARRIVAL_ABLATION_PLAN.md, section 7.2). Seventeen cells: GTASK11
N = 20, 22, 24 x BASE / POOL / POOL+GRID and N = 26 x BASE / POOL, GTASK20
N = 25, 28 x BASE / POOL / POOL+GRID. Each bundle uses its preregistered main
predictor on the unified simulator's paged engine -- sim LRU for GTASK11, the
context-aware simulator (``ctx``) for GTASK20 -- at both prefill cost bounds.

``full`` is that predictor. ``fix_ref`` pins every arrival to its time in a
BASE simulation of the same plan, ``fix_iso`` to its time when each slot runs
alone; both floor a pinned arrival at the completion that releases it.

Observed values come from committed files only: ``results/tables`` P04 / P14
(reuse, cost ratio) and ``docs/research/gpu/GPU_REUSE_SUPPLEMENT.md`` sections
1.1 and 1.3 (token reuse ratio, turn >= 1 requests in the evaluation window).
The request counts are read off the run logs there, so their ratio between
two configurations does not pass through any cost model.

    env -u PYTHONPATH python3 experiments/npu/analysis/arrival_ablation_gpu.py --check-only
    env -u PYTHONPATH python3 experiments/npu/analysis/arrival_ablation_gpu.py \
        --out-dir docs/research/arrival_ablation/gpu
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import csv
import json
from pathlib import Path
import re
import statistics
import sys

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "tests"))

import gpu_ctx_parity as GC  # noqa: E402
import gpu_sim_parity as GP  # noqa: E402
from continuum.sim import SimConfig, simulate  # noqa: E402
from continuum.sim import paged as PG  # noqa: E402
from continuum.workload.multiturn import MultiTurnPlan, WindowRule, to_sim_inputs  # noqa: E402

MT = REPO / "experiments/gpu/multiturn"
TABLES = REPO / "results/tables"
SUPPLEMENT = REPO / "docs/research/gpu/GPU_REUSE_SUPPLEMENT.md"
MODELS = ("full", "fix_ref", "fix_iso")
BOUNDS = ("lo", "hi")
fsum = GP.fsum
# The manuscript's two GPU load regimes (chapter 6 section 3, chapter 7).
REGIMES = (("동시 실행 상한 부근 (N = 20·22·24)", (20, 22, 24)), ("포화 (N = 25·26·28)", (25, 26, 28)))


def cells() -> list[dict]:
    """One entry per (bundle, N): plans, configurations, registered predictions."""
    out = []
    pred = json.loads((MT / "plans/PREDICTIONS.json").read_text())["cells"]
    idx = json.loads((MT / "plans/main/INDEX.json").read_text())
    for n, by_cfg in pred.items():
        plans = [str(MT / f"plans/main/{e['plan_id']}.json")
                 for e in sorted((e for e in idx if e["n"] == int(n)), key=lambda e: e["rep"])]
        out.append({"bundle": "GTASK11", "n": int(n), "ctx": False, "plans": plans,
                    "configs": {c: e["config"] for c, e in by_cfg.items()},
                    "registered": {b: {c: {"reuse_rate": e[f"sim_lru/{b}"]["reuse_rate"],
                                           "ratio": e[f"sim_lru/{b}"]["ratio_to_base"]}
                                       for c, e in by_cfg.items()} for b in BOUNDS}})
    sel = json.loads((MT / "selection/selection.json").read_text())
    grids = json.loads((MT / "selection/blind_grids.json").read_text())["per_n_grid"]
    ref = json.loads((MT / "plans/blind/PREDICTIONS_BLIND.json").read_text())["cells"]
    common = {"max_num_seqs": sel["max_num_seqs"], "budget": sel["budget"]}
    for n in (25, 28):
        base = list(sel["base_grid"])
        cfgs = {"BASE": {**common, "num_gpu_blocks": sel["base_pool"], "capture_sizes": base},
                "POOL": {**common, "num_gpu_blocks": sel["pool_pool"], "capture_sizes": base},
                "POOL+GRID": {**common, "num_gpu_blocks": sel["pool_pool"],
                              "capture_sizes": grids[str(n)]["grid"]}}
        out.append({"bundle": "GTASK20", "n": n, "ctx": True,
                    "plans": [str(MT / f"plans/blind/gblind-n{n}-r{r}.json") for r in range(5)],
                    "configs": cfgs,
                    "registered": {b: {c: {"reuse_rate": ref[f"ctx/{b}"][str(n)][c]["reuse_rate"],
                                           "ratio": ref[f"ctx/{b}"][str(n)][c]["ratio_to_base"]}
                                       for c in cfgs} for b in BOUNDS}})
    return sorted(out, key=lambda c: c["n"])


def descriptors(cfg: dict, bound: str, ctx: bool):
    """(time descriptor, price descriptor)."""
    args = (cfg["num_gpu_blocks"], cfg["max_num_seqs"], tuple(cfg["capture_sizes"]), cfg["budget"])
    price = GP.descriptor(*args, "lru", bound)
    return (GC.ctx_descriptor(*args, bound) if ctx else price), price


def sim(plan: MultiTurnPlan, cfg: dict, bound: str, ctx: bool, *, windowed: bool, pinned=None,
        members=None):
    d, price = descriptors(cfg, bound, ctx)
    sessions, start, succ, slot_of = to_sim_inputs(plan)
    n_slots = plan.n_slots
    if members is not None:  # one slot on its own
        local = {g: k for k, g in enumerate(members)}
        sessions = [sessions[g] for g in members]
        start = tuple(start[g] for g in members)
        succ = tuple(local[succ[g]] if succ[g] is not None else None for g in members)
        slot_of, n_slots = tuple(0 for _ in members), 1
    kw = {}
    if windowed:
        kw = {"window_rule": WindowRule(cycle_s=float(plan.spec["cycle_s"])),
              "slot_of": tuple(slot_of), "n_slots": n_slots}
    if pinned is not None:
        kw.update(fixed_arrivals=pinned, fixed_arrivals_causal=True)
    res = simulate(d, sessions, SimConfig(max_running_requests=cfg["max_num_seqs"],
                                          session_start_s=start, successor=succ,
                                          semantics="descriptor", **kw))
    return res, d, price


def metrics(res, d, price, ctx: bool) -> dict:
    m = GP.window_metrics(res, d)
    if ctx:  # GTASK20 prices the window's steps with the original cost (gpu_ctx_parity.run_one)
        w0, w1 = res.warmup_end_s, res.eval_end_s
        ws = [s for s in res.steps if w0 <= s.start_s < w1]
        cost = fsum(PG.step_ms(price, decodes=s.decodes, prefill_tokens=s.prefill_tokens) for s in ws) / 1e3
    else:
        cost = m["device_s"]
    return {"hits": m["reuse"][0], "later": m["reuse"][1], "hit_tokens": m["hit_tokens"],
            "reusable_tokens": m["reusable_tokens"], "requests_in_window": m["requests_in_window"],
            "cost_s": cost}


def run_plan(args) -> dict:
    """All three models for one (plan, bound) across the cell's configurations."""
    GP.GPU_ROOT = REPO
    plan_path, configs, bound, ctx, models = args
    plan = MultiTurnPlan.from_json(json.loads(Path(plan_path).read_text()))
    _, _, succ, slot_of = to_sim_inputs(plan)
    followers = {j for j in succ if j is not None}

    def arrivals(res, remap=None):
        return {((remap[r.session] if remap else r.session), r.turn): r.arrival_s
                for r in res.requests
                if r.turn >= 1 or (remap[r.session] if remap else r.session) in followers}

    out = {m: {} for m in models}
    ref = iso = None
    if "fix_ref" in models:
        ref = arrivals(sim(plan, configs["BASE"], bound, ctx, windowed=False)[0])
    if "fix_iso" in models:
        iso = {}
        for slot in sorted(set(slot_of)):
            members = [i for i in range(len(slot_of)) if slot_of[i] == slot]
            iso.update(arrivals(sim(plan, configs["BASE"], bound, ctx, windowed=False,
                                    members=members)[0], remap=members))
    for name, cfg in configs.items():
        out["full"][name] = metrics(*sim(plan, cfg, bound, ctx, windowed=True), ctx)
        if ref is not None and (len(models) > 2 or name == "BASE"):
            out["fix_ref"][name] = metrics(*sim(plan, cfg, bound, ctx, windowed=True, pinned=ref), ctx)
        if iso is not None:
            out["fix_iso"][name] = metrics(*sim(plan, cfg, bound, ctx, windowed=True, pinned=iso), ctx)
    return out


def pool(per: list[dict]) -> dict:
    n = sum(p["requests_in_window"] for p in per)
    return {"reuse_rate": sum(p["hits"] for p in per) / sum(p["later"] for p in per),
            "token_ratio": sum(p["hit_tokens"] for p in per) / sum(p["reusable_tokens"] for p in per),
            "turn_ge1": sum(p["later"] for p in per),
            "cost_per_turn_s": fsum(p["cost_s"] for p in per) / n}


def observed() -> dict:
    """{(n, cfg): {reuse, ratio, token_ratio, turn_ge1}}."""
    out: dict = {}
    for table in ("P04", "P14"):
        with open(TABLES / f"{table}.csv", newline="") as f:
            for row in csv.DictReader(f):
                cfg, _, nn = row["cell"].partition(".n")
                out[(int(nn), cfg)] = {"reuse": float(row["재사용 관측"]),
                                       "ratio": float(row["비 m"]) if row["비 m"] else None}
    num = lambda s: int(s.replace(",", ""))  # noqa: E731
    for line in SUPPLEMENT.read_text().splitlines():
        c = [x.strip() for x in line.strip().strip("|").split("|")]
        if len(c) < 5 or not c[0].startswith("GTASK") or not c[1].isdigit():
            continue
        key = (int(c[1]), c[2])
        if len(c) == 8 and re.fullmatch(r"[\d,]+", c[3]):          # section 1.1
            out[key]["token_ratio"] = num(c[3]) / num(c[4])
        m = re.fullmatch(r"([\d,]+)/([\d,]+) = [\d.]+", c[-1])       # section 1.3, pooled column
        if m and len(c) == 9 and " / " not in c[3]:
            out[key]["turn_ge1"] = num(m.group(2))
    missing = [k for k, v in out.items() if "token_ratio" not in v or "turn_ge1" not in v]
    if missing:
        raise SystemExit(f"supplement rows not found for {missing}")
    return out


def mean(xs):
    return statistics.fmean(xs)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check-only", action="store_true")
    ap.add_argument("--out-dir", type=Path)
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    obs = observed()
    models = ("full", "fix_ref") if a.check_only else MODELS
    cs = cells()
    jobs = [(p, c["configs"], b, c["ctx"], models) for c in cs for b in BOUNDS for p in c["plans"]]
    with ProcessPoolExecutor(a.workers) as ex:
        res = list(ex.map(run_plan, jobs, chunksize=1))
    it = iter(res)
    per = {(c["n"], b): [next(it) for _ in c["plans"]] for c in cs for b in BOUNDS}

    def cell(n, b, model, cfg):
        return pool([r[model][cfg] for r in per[(n, b)]])

    bad = []
    for c in cs:
        for b in BOUNDS:
            base = cell(c["n"], b, "full", "BASE")
            for cfg in c["configs"]:
                got = cell(c["n"], b, "full", cfg)
                want = c["registered"][b][cfg]
                if got["reuse_rate"] != want["reuse_rate"]:
                    bad.append(f"N{c['n']} {cfg} {b} reuse {got['reuse_rate']!r} != {want['reuse_rate']!r}")
                r = got["cost_per_turn_s"] / base["cost_per_turn_s"]
                if abs(r - want["ratio"]) > 1e-12:
                    bad.append(f"N{c['n']} {cfg} {b} ratio {r!r} != {want['ratio']!r}")
            if [r["fix_ref"]["BASE"] for r in per[(c["n"], b)]] != [r["full"]["BASE"] for r in per[(c["n"], b)]]:
                bad.append(f"N{c['n']} BASE {b}: fix_ref differs from full")
    checks = sum(2 * len(c["configs"]) + 1 for c in cs) * len(BOUNDS)
    print(f"regression: {checks - len(bad)} checks passed, {len(bad)} failed")
    for x in bad:
        print("  " + x)
    if bad:
        return 1
    if a.check_only:
        return 0

    rows = []
    for c in cs:
        n = c["n"]
        for cfg in c["configs"]:
            o = obs[(n, cfg)]
            row = {"bundle": c["bundle"], "n": n, "config": cfg, "obs_reuse": o["reuse"],
                   "obs_token_ratio": o["token_ratio"], "obs_ratio": o["ratio"],
                   "obs_calls_ratio": o["turn_ge1"] / obs[(n, "BASE")]["turn_ge1"]}
            for m in MODELS:
                p = {b: cell(n, b, m, cfg) for b in BOUNDS}
                pb = {b: cell(n, b, m, "BASE") for b in BOUNDS}
                row[f"{m}_reuse"] = mean(p[b]["reuse_rate"] for b in BOUNDS)
                row[f"{m}_token_ratio"] = mean(p[b]["token_ratio"] for b in BOUNDS)
                row[f"{m}_calls_ratio"] = mean(p[b]["turn_ge1"] / pb[b]["turn_ge1"] for b in BOUNDS)
                row[f"{m}_reuse_err"] = row[f"{m}_reuse"] - o["reuse"]
                row[f"{m}_token_err"] = row[f"{m}_token_ratio"] - o["token_ratio"]
                if cfg != "BASE":
                    row[f"{m}_ratio"] = mean(p[b]["cost_per_turn_s"] / pb[b]["cost_per_turn_s"] for b in BOUNDS)
                    row[f"{m}_ratio_err"] = row[f"{m}_ratio"] - o["ratio"]
                    row[f"{m}_calls_err"] = row[f"{m}_calls_ratio"] - row["obs_calls_ratio"]
            rows.append(row)

    def stat(sub, key, fn):
        v = [abs(r[key]) for r in sub if key in r]
        return fn(v) if v else None

    regimes = []
    for name, ns in REGIMES + (("전체", tuple(c["n"] for c in cs)),):
        for scope, sub in (("모든 구성", [r for r in rows if r["n"] in ns]),
                           ("BASE 제외", [r for r in rows if r["n"] in ns and r["config"] != "BASE"])):
            reg = {"regime": name, "scope": scope, "cells": len(sub)}
            for m in MODELS:
                for k in ("reuse_err", "token_err", "ratio_err", "calls_err"):
                    reg[f"{m}_{k}_mae"] = stat(sub, f"{m}_{k}", mean)
                    reg[f"{m}_{k}_max"] = stat(sub, f"{m}_{k}", max)
            regimes.append(reg)

    selection = []
    for c in cs:
        n = c["n"]
        obs_r = {cfg: (1.0 if cfg == "BASE" else obs[(n, cfg)]["ratio"]) for cfg in c["configs"]}
        best = min(obs_r, key=obs_r.get)
        row = {"n": n, "obs_best": best, "obs_best_ratio": obs_r[best]}
        for m in MODELS:
            pr = {r["config"]: r.get(f"{m}_ratio", 1.0) for r in rows if r["n"] == n}
            pick = min(pr, key=pr.get)
            row[f"{m}_pick"] = pick
            row[f"{m}_regret"] = obs_r[pick] / obs_r[best] - 1.0
            row[f"{m}_saving_err"] = (1.0 - pr[pick]) - (1.0 - obs_r[pick])
        selection.append(row)

    out = {"cells": rows, "regimes": regimes, "selection": selection}
    a.out_dir.mkdir(parents=True, exist_ok=True)
    (a.out_dir / "arrival_ablation_gpu.json").write_text(json.dumps(out, indent=1) + "\n")
    with open(a.out_dir / "arrival_ablation_gpu_cells.csv", "w", newline="") as fh:
        keys = sorted({k for r in rows for k in r}, key=lambda k: (k not in ("bundle", "n", "config"), k))
        w = csv.DictWriter(fh, fieldnames=keys, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

    def f(x, nd=3):
        return "—" if x is None else f"{x:.{nd}f}"

    L = ["# 재도착 시각 고정 모형 대 완료 시각 기반 모형 — 정상 상태 GPU 17개 조건\n",
         "`experiments/npu/analysis/arrival_ablation_gpu.py`의 출력이다. 손으로 고치지 않는다. "
         "이미 측정된 조건에 대한 계산이며 판정은 없다. 정의는 `docs/research/ARRIVAL_ABLATION_PLAN.md` §7.2. "
         "예측은 prefill 비용 하한·상한 두 설정의 평균이다.\n",
         "## 1. 부하 영역별 평균 절대 오차 (전체 / 기준 일정 고정 / 단독 일정 고정)\n",
         "| 부하 영역 | 범위 | 조건 수 | 요청 단위 재사용률 | token 단위 재사용 비율 | 비용 비 | turn ≥ 1 요청 수 비 |",
         "|---|---|---|---|---|---|---|"]
    for r in regimes:
        L.append(f"| {r['regime']} | {r['scope']} | {r['cells']} | " + " | ".join(
            " / ".join(f(r[f"{m}_{k}_mae"]) for m in MODELS)
            for k in ("reuse_err", "token_err", "ratio_err", "calls_err")) + " |")
    L += ["", "최대 절대 오차:\n",
          "| 부하 영역 | 범위 | 요청 단위 재사용률 | token 단위 재사용 비율 | 비용 비 | turn ≥ 1 요청 수 비 |",
          "|---|---|---|---|---|---|"]
    for r in regimes:
        L.append(f"| {r['regime']} | {r['scope']} | " + " | ".join(
            " / ".join(f(r[f"{m}_{k}_max"]) for m in MODELS)
            for k in ("reuse_err", "token_err", "ratio_err", "calls_err")) + " |")
    L += ["", "BASE에서는 기준 일정 고정 모형이 전체 모형과 같다. 비용 비와 요청 수 비는 BASE가 아닌 조건의 값이다. "
          "요청 수 비의 관측값은 로그에서 센 평가 구간 turn ≥ 1 요청 수의 구성/BASE이며 비용 모형과 무관하다.\n",
          "## 2. 조건별\n",
          "| N | 구성 | 재사용 관측 | 전체 | 기준 고정 | 단독 고정 | token 비율 관측 | 전체 | 기준 고정 | 비용 비 관측 | 전체 | 기준 고정 | 단독 고정 | 요청 수 비 관측 | 전체 | 기준 고정 | 단독 고정 |",
          "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        L.append(f"| {r['n']} | {r['config']} | {f(r['obs_reuse'])} | {f(r['full_reuse'])} | {f(r['fix_ref_reuse'])} | "
                 f"{f(r['fix_iso_reuse'])} | {f(r['obs_token_ratio'])} | {f(r['full_token_ratio'])} | "
                 f"{f(r['fix_ref_token_ratio'])} | {f(r['obs_ratio'])} | {f(r.get('full_ratio'))} | "
                 f"{f(r.get('fix_ref_ratio'))} | {f(r.get('fix_iso_ratio'))} | {f(r['obs_calls_ratio'])} | "
                 f"{f(r['full_calls_ratio'])} | {f(r['fix_ref_calls_ratio'])} | {f(r['fix_iso_calls_ratio'])} |")
    L += ["", "## 3. 구성 선택\n",
          "| N | 관측 최저 (비) | 전체: 선택 | 격차 | 절감 오차 | 기준 고정: 선택 | 격차 | 절감 오차 | 단독 고정: 선택 | 격차 | 절감 오차 |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in selection:
        L.append(f"| {r['n']} | {r['obs_best']} ({f(r['obs_best_ratio'])}) | " + " | ".join(
            f"{r[m + '_pick']} | {f(r[m + '_regret'])} | {r[m + '_saving_err']:+.3f}" for m in MODELS) + " |")
    L.append("")
    (a.out_dir / "ARRIVAL_ABLATION_GPU.md").write_text("\n".join(L))
    print(f"wrote {a.out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
