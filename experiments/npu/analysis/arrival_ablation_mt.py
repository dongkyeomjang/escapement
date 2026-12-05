#!/usr/bin/env python3
"""Fixed re-arrival times against completion-driven re-arrival, steady state.

TASK68 switched the completion -> re-arrival feedback off for the two-request
workload at N = 6, 8, 10. This is the same question on the steady-state
multi-turn cells (N = 6..20, three compile configurations, five plans each):
what does the simulator predict when a session's next request is *not* placed
at ``finish + tool gap`` but at a time fixed beforehand?

Three models, one simulator, one cost setting (the ``sim`` predictor of every
preregistration: descriptor semantics, original step and prefill costs):

* ``full``     re-arrival = completion + tool gap (the registered predictor).
* ``fix_ref``  every arrival pinned to the time it has when the *baseline*
               configuration (BASE) is simulated on the same plan. A candidate
               configuration is scored on the baseline's arrival series. For
               BASE itself this is ``full`` by construction.
* ``fix_iso``  every arrival pinned to the time it has when each slot runs
               *alone* (no other session, hence no queueing, no eviction, no
               exclusive-prefill stall from a peer). The series depends on the
               plan only -- neither on the load nor on the configuration.

In both pinned models an arrival is floored at the completion that releases it
(``fixed_arrivals_causal``): a session cannot send a turn before the previous
one returned.

Observed values are read from the committed tables (``results/tables``
P02, P03, P11, P13); nothing is measured here and no raw run is read.

    env -u PYTHONPATH python3 experiments/npu/analysis/arrival_ablation_mt.py --check-only
    env -u PYTHONPATH python3 experiments/npu/analysis/arrival_ablation_mt.py \
        --out-dir docs/research/arrival_ablation
"""

from __future__ import annotations

import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path
import statistics
import sys

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "experiments/npu/stage3"))

import mt_predict as P  # noqa: E402  (puts src/ and the substrate instance on the path)
from rbln_ca25_vllm_rbln_0111 import RBLN_CA25_V2  # noqa: E402
from continuum.sim import SimConfig, simulate  # noqa: E402
from continuum.workload.multiturn import MultiTurnPlan, WindowRule, to_sim_inputs  # noqa: E402

PLAN_DIR = REPO / "experiments/npu/stage3/plans/main"
TABLES = REPO / "results/tables"
CFGS = ("BASE", "BATCHONLY", "TUNED")
MODELS = ("full", "fix_ref", "fix_iso")
EVAL_S = 120.0

# N -> (plan index, committed predictions, key of the ``sim`` predictor, observed table,
#       column of the registered ``sim`` reuse, column of its cost ratio)
SOURCES = {
    6: ("INDEX.json", "PREDICTIONS.json", "sim_observed", "P02", "sim 관측", "비 sim 관측"),
    8: ("INDEX.json", "PREDICTIONS.json", "sim_observed", "P02", "sim 관측", "비 sim 관측"),
    10: ("INDEX.json", "PREDICTIONS.json", "sim_observed", "P02", "sim 관측", "비 sim 관측"),
    12: ("INDEX.json", "PREDICTIONS.json", "sim_observed", "P02", "sim 관측", "비 sim 관측"),
    13: ("INDEX_SIM.json", "PREDICTIONS_SIM.json", "sim", "P11", "sim", "비 sim"),
    14: ("INDEX_HI.json", "PREDICTIONS_HI.json", "sim", "P03", "sim", "비 sim"),
    15: ("INDEX_CTX.json", "PREDICTIONS_CTX.json", "sim", "P13", "sim", "비 sim"),
    16: ("INDEX_HI.json", "PREDICTIONS_HI.json", "sim", "P03", "sim", "비 sim"),
    17: ("INDEX_SIM.json", "PREDICTIONS_SIM.json", "sim", "P11", "sim", "비 sim"),
    18: ("INDEX_CTX.json", "PREDICTIONS_CTX.json", "sim", "P13", "sim", "비 sim"),
    20: ("INDEX_SIM.json", "PREDICTIONS_SIM.json", "sim", "P11", "sim", "비 sim"),
}
# The manuscript's two load regimes (chapter 6, sections 1 and 2).
REGIMES = (("대기열 거의 없음 (N ≤ 10)", (6, 8, 10)),
           ("대기열 형성 (N ≥ 12)", (12, 13, 14, 15, 16, 17, 18, 20)))


def descriptor(cfg: str):
    grid, batch = P.CONFIGS[cfg]
    return RBLN_CA25_V2.with_config(grid=tuple(grid), max_running=batch, reuse_capacity=batch)


def load_plans(n: int) -> list[MultiTurnPlan]:
    idx = json.loads((PLAN_DIR / SOURCES[n][0]).read_text())
    return [MultiTurnPlan.from_json(json.loads((PLAN_DIR / f"{e['plan_id']}.json").read_text()))
            for e in sorted((e for e in idx if e["n"] == n and e["rep"] < 5),
                            key=lambda e: e["rep"])]


def run(plan: MultiTurnPlan, cfg: str, pinned: dict | None):
    sessions, start, succ, slot_of = to_sim_inputs(plan)
    batch = P.CONFIGS[cfg][1]
    kw = {} if pinned is None else {"fixed_arrivals": pinned, "fixed_arrivals_causal": True}
    res = simulate(descriptor(cfg), sessions,
                   SimConfig(max_running_requests=batch, session_start_s=start, successor=succ,
                             semantics="descriptor", **kw))
    return res, slot_of


def summarise(plan: MultiTurnPlan, res, slot_of) -> dict:
    """Same window and the same sums as ``predict_v11.sim_plan``."""
    rule = WindowRule(cycle_s=float(plan.spec["cycle_s"]), eval_s=EVAL_S)
    w0 = rule.warmup_end([(slot_of[r.session_index], r.finish_s) for r in res.requests],
                         plan.n_slots)
    if w0 is None:
        raise RuntimeError("simulated run never left warm-up")
    w1 = w0 + EVAL_S
    reqs = [r for r in res.requests if w0 <= r.arrival_s < w1]
    later = [r for r in reqs if r.turn > 0]
    dec = [s for s in res.decode_steps if w0 <= s.start_s < w1]
    pre = [s for s in res.prefill_steps if w0 <= s.start_s < w1]
    n_req = len(reqs)
    return {"hits": sum(1 for r in later if r.cached_tokens > 0), "later": len(later),
            "device_per_turn_s": (sum(s.duration_s for s in dec)
                                  + sum(s.duration_s for s in pre)) / n_req,
            "requests_in_window": n_req,
            "mean_wait_s": statistics.fmean(r.admit_s - r.arrival_s for r in reqs)}


def arrivals_of(res, followers: set[int]) -> dict:
    return {(r.session_index, r.turn): r.arrival_s for r in res.requests
            if r.turn >= 1 or r.session_index in followers}


def isolated_arrivals(plan: MultiTurnPlan) -> dict:
    """Arrival of every request when each slot is simulated on its own."""
    sessions, start, succ, slot_of = to_sim_inputs(plan)
    followers = {j for j in succ if j is not None}
    out = {}
    for slot in sorted(set(slot_of)):
        members = [i for i in range(len(sessions)) if slot_of[i] == slot]
        local = {g: k for k, g in enumerate(members)}
        sub_succ = tuple(local[succ[g]] if succ[g] is not None else None for g in members)
        res = simulate(descriptor("BASE"), [sessions[g] for g in members],
                       SimConfig(max_running_requests=P.CONFIGS["BASE"][1],
                                 session_start_s=tuple(start[g] for g in members),
                                 successor=sub_succ, semantics="descriptor"))
        for r in res.requests:
            g = members[r.session_index]
            if r.turn >= 1 or g in followers:
                out[(g, r.turn)] = r.arrival_s
    return out


def cell_models(n: int) -> dict:
    """{model: {cfg: [per-plan summary]}} for one N."""
    out = {m: {c: [] for c in CFGS} for m in MODELS}
    for plan in load_plans(n):
        _, _, succ, _ = to_sim_inputs(plan)
        followers = {j for j in succ if j is not None}
        base_res, slot_of = run(plan, "BASE", None)
        ref = arrivals_of(base_res, followers)
        iso = isolated_arrivals(plan)
        for cfg in CFGS:
            full_res = base_res if cfg == "BASE" else run(plan, cfg, None)[0]
            out["full"][cfg].append(summarise(plan, full_res, slot_of))
            out["fix_ref"][cfg].append(summarise(plan, run(plan, cfg, ref)[0], slot_of))
            out["fix_iso"][cfg].append(summarise(plan, run(plan, cfg, iso)[0], slot_of))
    return out


def pooled(per: list[dict]) -> dict:
    return {"reuse_rate": sum(p["hits"] for p in per) / sum(p["later"] for p in per),
            "per_rep_device_per_turn_s": [p["device_per_turn_s"] for p in per],
            "mean_wait_s": statistics.fmean(p["mean_wait_s"] for p in per)}


def ratio(cfg_per: list[dict], base_per: list[dict]) -> float:
    """Predicted cost ratio as every preregistration computed it
    (``ratio_to_base``): request-weighted device time per turn over the plans
    of the cell, configuration over baseline."""
    def wmean(per):
        return (sum(p["device_per_turn_s"] * p["requests_in_window"] for p in per)
                / sum(p["requests_in_window"] for p in per))
    return wmean(cfg_per) / wmean(base_per)


def observed() -> dict:
    """{(n, cfg): {reuse, ratio, sim_reuse, sim_ratio}} from the committed tables."""
    out = {}
    for n, (_, _, _, table, reuse_col, ratio_col) in SOURCES.items():
        with open(TABLES / f"{table}.csv", newline="") as f:
            for row in csv.DictReader(f):
                cfg, _, nn = row["cell"].partition(".n")
                if cfg in CFGS and nn == str(n):
                    out[(n, cfg)] = {
                        "reuse": float(row["재사용 관측"]),
                        "ratio": float(row["비 m"]) if row["비 m"] else None,
                        "sim_reuse": float(row[reuse_col]),
                        "sim_ratio": float(row[ratio_col]) if row[ratio_col] else None}
    return out


def check(models: dict, obs: dict) -> list[str]:
    """``full`` must reproduce the registered ``sim`` predictor."""
    bad = []
    for n, per_model in models.items():
        pred = json.loads((PLAN_DIR / SOURCES[n][1]).read_text())["cells"][str(n)]
        for cfg in CFGS:
            got = pooled(per_model["full"][cfg])
            want = pred[cfg][SOURCES[n][2]]
            if abs(got["reuse_rate"] - want["reuse_rate"]) > 1e-9:
                bad.append(f"N{n} {cfg} reuse {got['reuse_rate']:.6f} != registered {want['reuse_rate']:.6f}")
            o = obs[(n, cfg)]
            if abs(got["reuse_rate"] - o["sim_reuse"]) > 5.1e-4:
                bad.append(f"N{n} {cfg} reuse {got['reuse_rate']:.4f} != table {o['sim_reuse']}")
            if cfg != "BASE":
                r = ratio(per_model["full"][cfg], per_model["full"]["BASE"])
                tol = 5.1e-4 if len(f"{o['sim_ratio']}".split(".")[1]) <= 3 else 5.1e-5
                if abs(r - o["sim_ratio"]) > tol:
                    bad.append(f"N{n} {cfg} ratio {r:.5f} != table {o['sim_ratio']}")
            if cfg == "BASE":
                a, b = per_model["full"][cfg], per_model["fix_ref"][cfg]
                if any(x != y for x, y in zip(a, b)):
                    bad.append(f"N{n} BASE: fix_ref differs from full")
    return bad


def build(models: dict, obs: dict) -> dict:
    cells = []
    for n in sorted(models):
        for cfg in CFGS:
            o = obs[(n, cfg)]
            row = {"n": n, "config": cfg, "obs_reuse": o["reuse"], "obs_ratio": o["ratio"]}
            for m in MODELS:
                p = pooled(models[n][m][cfg])
                row[f"{m}_reuse"] = p["reuse_rate"]
                row[f"{m}_reuse_err"] = p["reuse_rate"] - o["reuse"]
                row[f"{m}_wait_s"] = p["mean_wait_s"]
                if cfg != "BASE":
                    r = ratio(models[n][m][cfg], models[n][m]["BASE"])
                    row[f"{m}_ratio"] = r
                    row[f"{m}_ratio_err"] = r - o["ratio"]
            cells.append(row)

    def mae(rows, key):
        v = [abs(r[key]) for r in rows if key in r]
        return statistics.fmean(v) if v else None

    regimes = []
    for name, ns in REGIMES + (("전체", tuple(sorted(models))),):
        rows = [r for r in cells if r["n"] in ns]
        reg = {"regime": name, "n_values": list(ns), "cells": len(rows)}
        for m in MODELS:
            reg[f"{m}_reuse_mae"] = mae(rows, f"{m}_reuse_err")
            reg[f"{m}_reuse_max"] = max(abs(r[f"{m}_reuse_err"]) for r in rows)
            reg[f"{m}_ratio_mae"] = mae(rows, f"{m}_ratio_err")
            reg[f"{m}_ratio_max"] = max(abs(r[f"{m}_ratio_err"]) for r in rows
                                        if f"{m}_ratio_err" in r)
        regimes.append(reg)

    selection = []
    for n in sorted(models):
        obs_r = {c: (1.0 if c == "BASE" else obs[(n, c)]["ratio"]) for c in CFGS}
        best = min(obs_r, key=obs_r.get)
        row = {"n": n, "obs_best": best, "obs_best_ratio": obs_r[best]}
        for m in MODELS:
            pr = {c: (1.0 if c == "BASE" else ratio(models[n][m][c], models[n][m]["BASE"]))
                  for c in CFGS}
            pick = min(pr, key=pr.get)
            row[f"{m}_pick"] = pick
            row[f"{m}_pick_pred_ratio"] = pr[pick]
            row[f"{m}_regret"] = obs_r[pick] / obs_r[best] - 1.0
            row[f"{m}_saving_err"] = (1.0 - pr[pick]) - (1.0 - obs_r[pick])
        selection.append(row)
    return {"cells": cells, "regimes": regimes, "selection": selection}


def f(x, nd=3):
    return "—" if x is None else f"{x:.{nd}f}"


def to_markdown(res: dict) -> str:
    L = ["# 재도착 시각 고정 모형 대 완료 시각 기반 모형 — 정상 상태 NPU 33개 조건\n",
         "`experiments/npu/analysis/arrival_ablation_mt.py`의 출력이다. 손으로 고치지 않는다. "
         "사후 절제이며 판정은 없다. 정의는 [ARRIVAL_ABLATION_PLAN.md](../ARRIVAL_ABLATION_PLAN.md).\n",
         "## 1. 부하 영역별 예측 오차\n",
         "| 부하 영역 | 조건 수 | 재사용률 MAE: 전체 | 기준 일정 고정 | 단독 일정 고정 | 비용 비 MAE: 전체 | 기준 일정 고정 | 단독 일정 고정 |",
         "|---|---|---|---|---|---|---|---|"]
    for r in res["regimes"]:
        L.append(f"| {r['regime']} | {r['cells']} | {f(r['full_reuse_mae'])} | {f(r['fix_ref_reuse_mae'])} | "
                 f"{f(r['fix_iso_reuse_mae'])} | {f(r['full_ratio_mae'])} | {f(r['fix_ref_ratio_mae'])} | "
                 f"{f(r['fix_iso_ratio_mae'])} |")
    L += ["", "최대 절대 오차:\n",
          "| 부하 영역 | 재사용률: 전체 | 기준 일정 고정 | 단독 일정 고정 | 비용 비: 전체 | 기준 일정 고정 | 단독 일정 고정 |",
          "|---|---|---|---|---|---|---|"]
    for r in res["regimes"]:
        L.append(f"| {r['regime']} | {f(r['full_reuse_max'])} | {f(r['fix_ref_reuse_max'])} | "
                 f"{f(r['fix_iso_reuse_max'])} | {f(r['full_ratio_max'])} | {f(r['fix_ref_ratio_max'])} | "
                 f"{f(r['fix_iso_ratio_max'])} |")
    L += ["", "## 2. 조건별\n",
          "| N | 구성 | 재사용 관측 | 전체 | 기준 고정 | 단독 고정 | 비용 비 관측 | 전체 | 기준 고정 | 단독 고정 |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for r in res["cells"]:
        L.append(f"| {r['n']} | {r['config']} | {f(r['obs_reuse'])} | {f(r['full_reuse'])} | "
                 f"{f(r['fix_ref_reuse'])} | {f(r['fix_iso_reuse'])} | {f(r['obs_ratio'])} | "
                 f"{f(r.get('full_ratio'))} | {f(r.get('fix_ref_ratio'))} | {f(r.get('fix_iso_ratio'))} |")
    L += ["", "## 3. 구성 선택\n",
          "각 모형이 예측 비용 비가 가장 낮다고 본 구성, 그 구성의 관측 비용 비가 관측 최저보다 "
          "얼마나 높은지(격차), 예측 절감률 − 그 구성의 관측 절감률(절감 오차).\n",
          "| N | 관측 최저 (비) | 전체: 선택 | 격차 | 절감 오차 | 기준 고정: 선택 | 격차 | 절감 오차 | 단독 고정: 선택 | 격차 | 절감 오차 |",
          "|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in res["selection"]:
        L.append(f"| {r['n']} | {r['obs_best']} ({f(r['obs_best_ratio'])}) | "
                 + " | ".join(f"{r[m + '_pick']} | {f(r[m + '_regret'])} | {r[m + '_saving_err']:+.3f}"
                              for m in MODELS) + " |")
    L.append("")
    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check-only", action="store_true",
                    help="only verify that `full` reproduces the registered `sim` predictor")
    ap.add_argument("--out-dir", type=Path)
    args = ap.parse_args()
    obs = observed()
    if args.check_only:
        models = {}
        for n in SOURCES:
            per = {"full": {c: [] for c in CFGS}, "fix_ref": {"BASE": []}}
            for plan in load_plans(n):
                _, _, succ, _ = to_sim_inputs(plan)
                base_res, slot_of = run(plan, "BASE", None)
                pin = arrivals_of(base_res, {j for j in succ if j is not None})
                per["fix_ref"]["BASE"].append(summarise(plan, run(plan, "BASE", pin)[0], slot_of))
                for cfg in CFGS:
                    res = base_res if cfg == "BASE" else run(plan, cfg, None)[0]
                    per["full"][cfg].append(summarise(plan, res, slot_of))
            models[n] = per
    else:
        models = {n: cell_models(n) for n in SOURCES}
    bad = check(models, obs)
    print(f"regression: {33 * 2 + 22 + 11 - len(bad)} checks passed, {len(bad)} failed")
    for b in bad:
        print("  " + b)
    if bad:
        return 1
    if args.check_only:
        return 0
    res = build(models, obs)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "arrival_ablation.json").write_text(json.dumps(res, indent=1) + "\n")
    (args.out_dir / "ARRIVAL_ABLATION.md").write_text(to_markdown(res))
    with open(args.out_dir / "arrival_ablation_cells.csv", "w", newline="") as fh:
        keys = sorted({k for r in res["cells"] for k in r}, key=lambda k: (k not in ("n", "config"), k))
        w = csv.DictWriter(fh, fieldnames=keys, lineterminator="\n")
        w.writeheader()
        w.writerows(res["cells"])
    print(f"wrote {args.out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
