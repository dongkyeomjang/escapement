#!/usr/bin/env python3
"""Directive G-11 task B (post_hoc, no measurement): re-aggregate existing GPU
lifecycle logs against the preregistered primary predictors.

Sets (cells, lifecycles = the verdict's ``used``):
* GTASK11  main 20260930T1411Z, N 20/22/24/26 x BASE/POOL/POOL+GRID, primary
  predictor ``analytic`` (GPU_MULTITURN_PREREG 5.1), ``sim_lru`` reported too;
* GTASK20  blind 20261002T0655Z, N 25/28, primary ``ctx`` (sim LRU);
* GTASK24  g10 B, N 28/25 x GPU_BASE/GPU_KV, 10 plans, ``ctx`` (sim LRU);
* GTASK25  g10 C, N 24 x SHORT/LONG x GPU_LONG_BASE/GPU_LONG_KV, ``ctx`` with
  c_long (sim LRU).

Observed (``GPU_REUSE_SUPPLEMENT.md`` 1.1): evaluation-window turn >= 1 rows,
cached = client ``cached_tokens`` (absent -> 0 only with the details flag),
reusable (cap) = ``min((prev prompt + prev gen - 1)//16, (prompt - 1)//16)*16``,
token ratio = sum cached / sum reusable, request reuse = cached > 0 share.
Totals per lifecycle are asserted equal to ``gpu_mt_measure.lifecycle_metrics``.

Predicted: the committed predictor code is re-run on the committed plans with
the committed inputs. Before any per-turn value is used, the recomputed
per-replicate / pooled values are compared with the committed prediction
files (exact equality). The analytic model's per-turn split is taken from
its own final fixed-point iteration (``lru_survival`` calls recorded, no
code change); its token ratio is the model's own request-mean survival
fraction (a token-weighted variant is reported next to it).

usage: reagg_b.py --out <abs json> --csv-dir <abs dir> [--jobs 12]
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
import csv
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import sys

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
MT = REPO / "experiments/gpu/multiturn"
G10 = REPO / "experiments/gpu/g10"
for p in (REPO / "src", MT, REPO / "experiments/npu/stage3", G10):
    sys.path.insert(0, str(p))

import gpu_mt_measure as M  # noqa: E402
import gpu_mt_model as AM  # noqa: E402
import gpu_mt_sim as S  # noqa: E402

BLOCK = 16
RES = REPO / "results/gpu"
RUNS = {"GTASK11": RES / "multiturn/main/20260930T1411Z",
        "GTASK20": RES / "multiturn/blind/20261002T0655Z",
        "GTASK24": RES / "g10/b/chain_20261008T1232Z",
        "GTASK25": RES / "g10/c/chain_20261008T1232Z"}
VERDICT = {"GTASK11": RUNS["GTASK11"] / "verdict.json",
           "GTASK20": RUNS["GTASK20"] / "verdict.json",
           "GTASK24": G10 / "b_result/verdict.json",
           "GTASK25": G10 / "c_result/verdict.json"}
PRED = {"GTASK11": MT / "plans/PREDICTIONS.json",
        "GTASK20": MT / "plans/blind/PREDICTIONS_BLIND.json",
        "GTASK24": G10 / "plans_b/PREDICTIONS_B.json",
        "GTASK25": G10 / "plans_c/PREDICTIONS_C.json"}
BOUNDS = ("lo", "hi")


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


# ---------------------------------------------------------------- cells
def cell_list() -> list[dict]:
    """(set, N, tool, config, reps, lifecycle tag pattern)"""
    out = []
    for n in (20, 22, 24, 26):
        for c in ("BASE", "POOL", "POOL+GRID") if n != 26 else ("BASE", "POOL"):
            out.append({"set": "GTASK11", "N": n, "tool": "-", "config": c, "reps": 5,
                        "tag": f"n{n}.{c}.r{{r}}", "primary": "analytic"})
    for n in (25, 28):
        for c in ("BASE", "POOL", "POOL+GRID"):
            out.append({"set": "GTASK20", "N": n, "tool": "-", "config": c, "reps": 5,
                        "tag": f"n{n}.{c}.r{{r}}", "primary": "ctx"})
    for n in (28, 25):
        for c in ("GPU_BASE", "GPU_KV"):
            out.append({"set": "GTASK24", "N": n, "tool": "-", "config": c, "reps": 10,
                        "tag": f"n{n}.{c}.r{{r}}", "primary": "ctx"})
    for t in ("SHORT_TOOL", "LONG_TOOL"):
        for c in ("GPU_LONG_BASE", "GPU_LONG_KV"):
            out.append({"set": "GTASK25", "N": 24, "tool": t, "config": c, "reps": 5,
                        "tag": f"n24.{t}.{c}.r{{r}}", "primary": "ctx(c_long)"})
    return out


def key(c: dict) -> str:
    return f"{c['set']}/N{c['N']}/{c['tool']}/{c['config']}"


# ---------------------------------------------------------------- observed
def observe(run: Path) -> dict:
    m = M.lifecycle_metrics(run)
    rows = [json.loads(l) for l in (run / "requests.jsonl").read_text().splitlines() if l.strip()]
    win = json.loads((run / "windows.json").read_text())
    w0, w1 = win["warmup_end_s"], win["eval_end_s"]
    details = m["checks"]["details_flag_in_log"]
    prev = {(r["session"], r["turn"]): r for r in rows}
    turns: dict[int, Counter] = defaultdict(Counter)
    n_window = 0
    for r in rows:
        if not (w0 <= r["sent_s"] < w1):
            continue
        n_window += 1
        k = r["turn"]
        t = turns[k]
        t["n"] += 1
        t["prompt"] += r["prompt_tokens"]
        if k == 0:
            continue
        p = prev[(r["session"], k - 1)]
        cached = r["cached_tokens"] if r["cached_tokens"] is not None else (0 if details else None)
        if cached is None:
            raise RuntimeError(f"cached unknown {r['request_id']}")
        shared = p["prompt_tokens"] + p["requested_generation_tokens"]
        cap = min((shared - 1) // BLOCK, (r["prompt_tokens"] - 1) // BLOCK) * BLOCK
        t["hit"] += int(cached > 0)
        t["cached"] += cached
        t["reusable"] += cap
    later = [t for k, t in turns.items() if k > 0]
    tot = [sum(t["hit"] for t in later), sum(t["n"] for t in later)]
    assert tot == m["reuse"], run
    assert sum(t["cached"] for t in later) == m["hit_tokens"], run
    assert sum(t["reusable"] for t in later) == m["reusable_tokens"], run
    assert n_window == m["eval_requests"], run
    return {"run": run.name, "valid": m["valid"],
            "preemptions": m["metric_delta"].get("vllm:num_preemptions_total", 0.0),
            "eval_requests": m["eval_requests"], "reuse": m["reuse"], "hit_tokens": m["hit_tokens"],
            "reusable_tokens": m["reusable_tokens"],
            "turns": {k: dict(v) for k, v in sorted(turns.items())}}


# ---------------------------------------------------------------- predicted (sim)
def _sim_turns(res: dict) -> tuple[dict, dict]:
    w0, w1 = res["warmup_end_s"], res["eval_end_s"]
    turns: dict[int, Counter] = defaultdict(Counter)
    for q in res["requests"]:
        if not (w0 <= q.arrival_s < w1):
            continue
        t = turns[q.turn]
        t["n"] += 1
        t["prompt"] += q.prompt
        if q.turn > 0:
            t["hit"] += int(q.hit > 0)
            t["cached"] += q.hit
            t["reusable"] += q.reusable
    return {k: dict(v) for k, v in sorted(turns.items())}


def sim_job(job) -> dict:
    sset, n, tool, cname, r, bound, kind = job
    from continuum.workload.multiturn import MultiTurnPlan
    if sset == "GTASK11":
        import predict_mt as PM
        sel = json.loads((MT / "selection/selection.json").read_text())
        cfg = PM.configs(sel, n)[cname]
        plan = MultiTurnPlan.from_json(json.loads((MT / f"plans/main/gmain-n{n}-r{r}.json").read_text()))
        res = S.simulate(plan, cfg, eviction="lru", bound=bound)
    elif sset == "GTASK20":
        import predict_blind as PB
        sel = json.loads((MT / "selection/selection.json").read_text())
        grids = json.loads((MT / "selection/blind_grids.json").read_text())["per_n_grid"]
        cfg = PB.cfgs(sel, n, grids)[cname]
        plan = MultiTurnPlan.from_json(json.loads((PB.PLAN_DIR / f"gblind-n{n}-r{r}.json").read_text()))
        cost = PB.StepCost("ctx", None, seed=PB.SEED0 + 1000 * n + 10 * r + PB.CONFIGS.index(cname))
        res = S.simulate(plan, cfg, eviction="lru", bound=bound, step_cost=cost)
    elif sset == "GTASK24":
        import predict_b as PBB
        from predict_blind import StepCost
        cfg = PBB.CFGS[cname]
        plan = MultiTurnPlan.from_json(json.loads((PBB.PLAN_DIR / f"g10b-n{n}-r{r}.json").read_text()))
        res = S.simulate(plan, cfg, eviction="lru", bound=bound, step_cost=StepCost("ctx", None, seed=0))
    else:
        import predict_c as PC
        c_long = json.loads(PRED["GTASK25"].read_text())["inputs"]["c_long_ms_per_token"]
        cfg = PC.CFGS[cname]
        plan = MultiTurnPlan.from_json(json.loads(PC.plan_path(n, r, tool).read_text()))
        res = S.simulate(plan, cfg, eviction="lru", bound=bound, step_cost=PC.StepCostLong(c_long))
    m = S.window_metrics(res, cfg, bound)
    return {"job": list(job), "reuse": m["reuse"], "reuse_rate": m["reuse_rate"],
            "hit_tokens": m["hit_tokens"], "reusable_tokens": m["reusable_tokens"],
            "token_reuse_ratio": m["token_reuse_ratio"], "requests_in_window": m["requests_in_window"],
            "turns": _sim_turns(res)}


# ---------------------------------------------------------------- predicted (analytic)
def analytic_job(job) -> dict:
    """GTASK11 analytic per cell, with its last fixed-point iteration split per turn."""
    n, cname, bound = job
    import predict_mt as PM
    from continuum.workload.multiturn import MultiTurnPlan
    sel = json.loads((MT / "selection/selection.json").read_text())
    cfg = PM.configs(sel, n)[cname]
    plans = [MultiTurnPlan.from_json(json.loads((MT / f"plans/main/gmain-n{n}-r{r}.json").read_text()))
             for r in range(5)]
    st = AM.plan_samples(plans)
    calls: list = []
    orig = AM.lru_survival

    def rec(**kw):
        out = orig(**kw)
        calls.append(out)
        return out
    AM.lru_survival = rec
    try:
        a = AM.analytic(n, cfg, st, bound=bound)
    finally:
        AM.lru_survival = orig
    # rebuild the model's group dict in the same order (gpu_mt_model.analytic)
    groups: dict = {}
    for _, _, u, gap in st["later"]:
        k = (4 * round(u / 4), round(gap, 2) if gap < 1 else float(f"{gap:.2g}"))
        groups[k] = groups.get(k, 0) + 1
    last = calls[-len(groups):]
    dist = dict(zip(groups, last))
    hits = toks = 0.0
    for gk, wgt in groups.items():
        d = dist[gk]
        hits += wgt * (1.0 - d[0])
        toks += wgt * (sum(k * pk for k, pk in enumerate(d)) / gk[0] if gk[0] else 0.0)
    split_new_p, split_new_t = hits / len(st["later"]), toks / len(st["later"])
    # per-request turn index, in plan_samples order
    turn_of, ctx_of = [], []
    for plan in plans:
        for s in plan.slots:
            for x in s.sessions:
                ctx = 0
                for t in x.turns:
                    prompt = ctx + t.new_segment_tokens
                    if t.index != 0:
                        turn_of.append(t.index)
                        ctx_of.append(prompt)
                    ctx = prompt + t.generation_tokens
    assert len(turn_of) == len(st["later"])
    per = defaultdict(lambda: {"n": 0, "p_hit": 0.0, "frac": 0.0, "exp_blocks": 0.0, "u_blocks": 0,
                               "prompt": 0})
    for k, (p, _, u, gap), c in zip(turn_of, st["later"], ctx_of):
        gk = (4 * round(u / 4), round(gap, 2) if gap < 1 else float(f"{gap:.2g}"))
        d = dist[gk]
        e = sum(j * pk for j, pk in enumerate(d))
        x = per[k]
        x["n"] += 1
        x["p_hit"] += 1.0 - d[0]
        x["frac"] += e / gk[0] if gk[0] else 0.0
        x["exp_blocks"] += e
        x["u_blocks"] += gk[0]
        x["prompt"] += c
    return {"job": list(job), "reuse_rate": a["reuse_rate"], "token_reuse_ratio": a["token_reuse_ratio"],
            "split_new_p": split_new_p, "split_new_t": split_new_t, "n_later": len(st["later"]),
            "iterations": len(calls) / len(groups),
            "turns": {k: per[k] for k in sorted(per)}}


# ---------------------------------------------------------------- main
def git_head() -> str:
    return subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True,
                          text=True).stdout.strip()


def pool_turns(items: list[dict]) -> dict[int, Counter]:
    out: dict[int, Counter] = defaultdict(Counter)
    for it in items:
        for k, v in it["turns"].items():
            out[int(k)].update(v)
    return out


def rate(a, b):
    return a / b if b else None


def sub(a, b):
    return None if a is None or b is None else a - b


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--csv-dir", required=True, type=Path)
    ap.add_argument("--jobs", type=int, default=12)
    a = ap.parse_args()
    cells = cell_list()
    preds = {s: json.loads(p.read_text()) for s, p in PRED.items()}
    verdicts = {s: json.loads(p.read_text()) for s, p in VERDICT.items()}

    # observed jobs
    obs_jobs, missing = {}, []
    for c in cells:
        used = verdicts[c["set"]]["used"]
        for r in range(c["reps"]):
            tag = c["tag"].format(r=r)
            if tag not in used or not (RUNS[c["set"]] / used[tag] / "requests.jsonl").exists():
                missing.append(f"{key(c)} r{r}")
                continue
            obs_jobs[(key(c), r)] = RUNS[c["set"]] / used[tag]
    # predicted jobs
    sim_jobs = []
    for c in cells:
        for r in range(c["reps"]):
            for b in BOUNDS:
                sim_jobs.append((c["set"], c["N"], c["tool"], c["config"], r, b, c["primary"]))
    an_jobs = [(c["N"], c["config"], b) for c in cells if c["set"] == "GTASK11" for b in BOUNDS]
    with ProcessPoolExecutor(a.jobs) as ex:
        f_obs = {k: ex.submit(observe, p) for k, p in obs_jobs.items()}
        f_sim = [ex.submit(sim_job, j) for j in sim_jobs]
        f_an = [ex.submit(analytic_job, j) for j in an_jobs]
        obs = {k: f.result() for k, f in f_obs.items()}
        sims = [f.result() for f in f_sim]
        ans = [f.result() for f in f_an]
    print("observed lifecycles", len(obs), "missing", missing, flush=True)

    # ---------------- reproduction checks
    repro = []

    def chk(sset, what, got, want, kind="reproduce_committed"):
        repro.append({"set": sset, "kind": kind, "item": what, "recomputed": got, "committed": want,
                      "equal": got == want,
                      "abs_diff": abs(got - want) if isinstance(got, float) and isinstance(want, float) else None})

    simd = {tuple(x["job"][:6]): x for x in sims}
    for c in cells:
        s, n, t, cn = c["set"], c["N"], c["tool"], c["config"]
        for b in BOUNDS:
            rs = [simd[(s, n, t, cn, r, b)] for r in range(c["reps"])]
            pooled = [sum(x["reuse"][0] for x in rs), sum(x["reuse"][1] for x in rs)]
            tag = f"{key(c)}/{b}"
            if s == "GTASK11":
                P = preds[s]["cells"][str(n)][cn][f"sim_lru/{b}"]
                chk(s, f"{tag} sim_lru reuse_rate", pooled[0] / pooled[1], P["reuse_rate"])
                chk(s, f"{tag} sim_lru per_rep reuse_rate", [x["reuse_rate"] for x in rs],
                    [x["reuse_rate"] for x in P["per_rep"]])
                chk(s, f"{tag} sim_lru per_rep token_reuse_ratio", [x["token_reuse_ratio"] for x in rs],
                    [x["token_reuse_ratio"] for x in P["per_rep"]])
                chk(s, f"{tag} sim_lru token_reuse_ratio",
                    sum(x["hit_tokens"] for x in rs) / sum(x["reusable_tokens"] for x in rs),
                    P["token_reuse_ratio"])
                chk(s, f"{tag} sim_lru per_rep requests_in_window", [x["requests_in_window"] for x in rs],
                    [x["requests_in_window"] for x in P["per_rep"]])
            elif s == "GTASK20":
                P = preds[s]["cells"][f"ctx/{b}"][str(n)][cn]
                chk(s, f"{tag} ctx reuse", pooled, P["reuse"])
                chk(s, f"{tag} ctx per_rep reuse_rate", [x["reuse_rate"] for x in rs],
                    [x["reuse_rate"] for x in P["per_rep"]])
            else:
                P = (preds[s]["cells"][b][str(n)][cn] if s == "GTASK24"
                     else preds[s]["cells"][str(n)][t][b][cn])
                chk(s, f"{tag} ctx reuse", pooled, P["reuse"])
                for f in ("reuse", "hit_tokens", "reusable_tokens", "requests_in_window"):
                    chk(s, f"{tag} ctx per_rep {f}", [x[f] for x in rs], [x[f] for x in P["per_rep"]])
                chk(s, f"{tag} ctx token_reuse_ratio",
                    sum(x["hit_tokens"] for x in rs) / sum(x["reusable_tokens"] for x in rs),
                    P["token_reuse_ratio"])
    and_ = {tuple(x["job"]): x for x in ans}
    for (n, cn, b), x in and_.items():
        P = preds["GTASK11"]["cells"][str(n)][cn][f"analytic/{b}"]
        tag = f"GTASK11/N{n}/-/{cn}/{b}"
        chk("GTASK11", f"{tag} analytic reuse_rate", x["reuse_rate"], P["reuse_rate"])
        chk("GTASK11", f"{tag} analytic token_reuse_ratio", x["token_reuse_ratio"], P["token_reuse_ratio"])
        chk("GTASK11", f"{tag} analytic per-turn split sums to returned value (reuse; iterations "
            f"{x['iterations']:g})", x["split_new_p"], x["reuse_rate"], "split_identity")
        chk("GTASK11", f"{tag} analytic per-turn split sums to returned value (token; iterations "
            f"{x['iterations']:g})", x["split_new_t"], x["token_reuse_ratio"], "split_identity")
    n_fail = sum(not r_["equal"] for r_ in repro if r_["kind"] == "reproduce_committed")
    n_split = sum(not r_["equal"] for r_ in repro if r_["kind"] == "split_identity")
    print("split identity mismatches", n_split, flush=True)
    print("reproduction checks", len(repro), "failed", n_fail, flush=True)
    for r_ in repro:
        if not r_["equal"]:
            print("  FAIL", r_["item"], r_["recomputed"], r_["committed"], flush=True)

    # ---------------- observed cross-check against verdicts
    xcheck = []
    for c in cells:
        L = [obs[(key(c), r)] for r in range(c["reps"]) if (key(c), r) in obs]
        L = [x for x in L if x["valid"]]
        hits, tot = sum(x["reuse"][0] for x in L), sum(x["reuse"][1] for x in L)
        ht, rt = sum(x["hit_tokens"] for x in L), sum(x["reusable_tokens"] for x in L)
        v = verdicts[c["set"]]
        if c["set"] in ("GTASK11", "GTASK20"):
            want = v["observed"][f"{c['N']}/{c['config']}"]["reuse"]
            xcheck.append({"cell": key(c), "item": "reuse", "ours": [hits, tot], "verdict": want,
                           "equal": [hits, tot] == want})
            if c["set"] == "GTASK11":
                w = v["observed"][f"{c['N']}/{c['config']}"]["token_reuse_ratio"]
                xcheck.append({"cell": key(c), "item": "token_reuse_ratio", "ours": ht / rt, "verdict": w,
                               "equal": ht / rt == w})
        elif c["set"] == "GTASK24":
            w = v["cells"][str(c["N"])]["reuse_queue_report"][c["config"]]
            xcheck.append({"cell": key(c), "item": "reuse_rate", "ours": hits / tot, "verdict": w["reuse_obs"],
                           "equal": hits / tot == w["reuse_obs"]})
            xcheck.append({"cell": key(c), "item": "token_reuse_ratio", "ours": ht / rt,
                           "verdict": w["token_reuse_obs"], "equal": ht / rt == w["token_reuse_obs"]})
        else:
            w = v["cells"][f"{c['tool']}/{c['config']}"]
            xcheck.append({"cell": key(c), "item": "reuse", "ours": [hits, tot], "verdict": w["reuse"],
                           "equal": [hits, tot] == w["reuse"]})
            xcheck.append({"cell": key(c), "item": "token_reuse_ratio", "ours": ht / rt,
                           "verdict": w["token_reuse_ratio"], "equal": ht / rt == w["token_reuse_ratio"]})
    print("observed vs verdict", sum(x["equal"] for x in xcheck), "/", len(xcheck), flush=True)

    # ---------------- tables
    cell_rows, turn_rows, call_rows = [], [], []
    for c in cells:
        s = c["set"]
        L = [obs[(key(c), r)] for r in range(c["reps"]) if (key(c), r) in obs and obs[(key(c), r)]["valid"]]
        ot = pool_turns(L)
        o_hits, o_n = sum(x["reuse"][0] for x in L), sum(x["reuse"][1] for x in L)
        o_c, o_u = sum(x["hit_tokens"] for x in L), sum(x["reusable_tokens"] for x in L)
        row = {"set": s, "N": c["N"], "tool": c["tool"], "config": c["config"], "primary": c["primary"],
               "replicates_obs": len(L), "obs_hits": o_hits, "obs_n": o_n, "obs_reuse_rate": rate(o_hits, o_n),
               "obs_cached": o_c, "obs_reusable_cap": o_u, "obs_token_ratio": rate(o_c, o_u)}
        pt_by_b = {}
        for b in BOUNDS:
            if s == "GTASK11":
                x = and_[(c["N"], c["config"], b)]
                pr, ptk = x["reuse_rate"], x["token_reuse_ratio"]
                src = "committed (analytic, request-mean survival fraction)"
            else:
                rs = [simd[(s, c["N"], c["tool"], c["config"], r, b)] for r in range(c["reps"])]
                pr = sum(x["reuse"][0] for x in rs) / sum(x["reuse"][1] for x in rs)
                ptk = sum(x["hit_tokens"] for x in rs) / sum(x["reusable_tokens"] for x in rs)
                src = "recomputed (sim, reuse reproduced exactly)" if s == "GTASK20" else "committed"
            row[f"pred_reuse_{b}"] = pr
            row[f"pred_token_{b}"] = ptk
            row[f"err_reuse_{b}"] = pr - row["obs_reuse_rate"]
            row[f"err_token_{b}"] = ptk - row["obs_token_ratio"]
            row["pred_token_source"] = src
        if s == "GTASK11":
            for b in BOUNDS:
                rs = [simd[(s, c["N"], c["tool"], c["config"], r, b)] for r in range(c["reps"])]
                pr = sum(x["reuse"][0] for x in rs) / sum(x["reuse"][1] for x in rs)
                ptk = sum(x["hit_tokens"] for x in rs) / sum(x["reusable_tokens"] for x in rs)
                row[f"sim_lru_reuse_{b}"], row[f"sim_lru_token_{b}"] = pr, ptk
                row[f"sim_lru_err_reuse_{b}"] = pr - row["obs_reuse_rate"]
                row[f"sim_lru_err_token_{b}"] = ptk - row["obs_token_ratio"]
        cell_rows.append(row)

        # per turn
        predictors = ["analytic", "sim_lru"] if s == "GTASK11" else [c["primary"]]
        for pname in predictors:
            pt = {}
            for b in BOUNDS:
                if pname == "analytic":
                    x = and_[(c["N"], c["config"], b)]
                    pt[b] = {int(k): v for k, v in x["turns"].items()}
                else:
                    rs = [simd[(s, c["N"], c["tool"], c["config"], r, b)] for r in range(c["reps"])]
                    pt[b] = pool_turns(rs)
            for k in sorted(set(ot) | set(pt["lo"]) | set(pt["hi"])):
                if k == 0:
                    continue
                o = ot.get(k, Counter())
                tr = {"set": s, "N": c["N"], "tool": c["tool"], "config": c["config"], "predictor": pname,
                      "predictor_role": "primary" if pname == c["primary"] else "secondary",
                      "turn": k, "obs_n": o.get("n", 0), "obs_hits": o.get("hit", 0),
                      "obs_reuse_rate": rate(o.get("hit", 0), o.get("n", 0)),
                      "obs_cached": o.get("cached", 0), "obs_reusable_cap": o.get("reusable", 0),
                      "obs_token_ratio": rate(o.get("cached", 0), o.get("reusable", 0)),
                      "obs_mean_prompt": rate(o.get("prompt", 0), o.get("n", 0))}
                for b in BOUNDS:
                    p = pt[b].get(k)
                    if pname == "analytic":
                        if p is None:
                            pr = ptk = ptw = pc = None
                            pn = 0
                        else:
                            pn = p["n"]
                            pr, ptk = p["p_hit"] / p["n"], p["frac"] / p["n"]
                            ptw = p["exp_blocks"] / p["u_blocks"] if p["u_blocks"] else None
                            pc = p["prompt"] / p["n"]
                    else:
                        p = p or Counter()
                        pn = p.get("n", 0)
                        pr = rate(p.get("hit", 0), pn)
                        ptk = rate(p.get("cached", 0), p.get("reusable", 0))
                        ptw = ptk
                        pc = rate(p.get("prompt", 0), pn)
                    tr[f"pred_n_{b}"] = pn
                    tr[f"pred_reuse_{b}"] = pr
                    tr[f"pred_token_{b}"] = ptk
                    tr[f"pred_token_weighted_{b}"] = ptw
                    tr[f"pred_mean_prompt_{b}"] = pc
                    tr[f"err_reuse_{b}"] = sub(pr, tr["obs_reuse_rate"])
                    tr[f"err_token_{b}"] = sub(ptk, tr["obs_token_ratio"])
                turn_rows.append(tr)

        # calls (GTASK24 / 25)
        if s in ("GTASK24", "GTASK25"):
            for r in range(c["reps"]):
                x = obs.get((key(c), r))
                prs = {b: simd[(s, c["N"], c["tool"], c["config"], r, b)]["requests_in_window"] for b in BOUNDS}
                call_rows.append({"set": s, "N": c["N"], "tool": c["tool"], "config": c["config"], "rep": r,
                                  "lifecycle": x["run"] if x else None,
                                  "valid": x["valid"] if x else None,
                                  "obs_eval_requests": x["eval_requests"] if x else None,
                                  "pred_requests_lo": prs["lo"], "pred_requests_hi": prs["hi"]})

    # paired call ratios
    ratio_rows = []
    pairs = {"GTASK24": ("GPU_BASE", "GPU_KV"), "GTASK25": ("GPU_LONG_BASE", "GPU_LONG_KV")}
    for s, (cb, ck) in pairs.items():
        groups = sorted({(x["N"], x["tool"]) for x in call_rows if x["set"] == s})
        for n, t in groups:
            reps = sorted({x["rep"] for x in call_rows if (x["set"], x["N"], x["tool"]) == (s, n, t)})
            for r in reps:
                xb = next(x for x in call_rows if (x["set"], x["N"], x["tool"], x["config"], x["rep"]) == (s, n, t, cb, r))
                xk = next(x for x in call_rows if (x["set"], x["N"], x["tool"], x["config"], x["rep"]) == (s, n, t, ck, r))
                ok = xb["valid"] and xk["valid"]
                ratio_rows.append({"set": s, "N": n, "tool": t, "rep": r,
                                   "obs_base": xb["obs_eval_requests"], "obs_kv": xk["obs_eval_requests"],
                                   "obs_ratio_kv_over_base": xk["obs_eval_requests"] / xb["obs_eval_requests"] if ok else None,
                                   "pred_ratio_lo": xk["pred_requests_lo"] / xb["pred_requests_lo"],
                                   "pred_ratio_hi": xk["pred_requests_hi"] / xb["pred_requests_hi"]})
    call_summary = []
    for s, (cb, ck) in pairs.items():
        for n, t in sorted({(x["N"], x["tool"]) for x in ratio_rows if x["set"] == s}):
            rr = [x for x in ratio_rows if (x["set"], x["N"], x["tool"]) == (s, n, t)]
            ob = [x["obs_ratio_kv_over_base"] for x in rr if x["obs_ratio_kv_over_base"] is not None]
            sb = {c_: [x for x in call_rows if (x["set"], x["N"], x["tool"], x["config"]) == (s, n, t, c_)]
                  for c_ in (cb, ck)}
            d = {"set": s, "N": n, "tool": t, "replicates": len(ob)}
            for c_, nm in ((cb, "base"), (ck, "kv")):
                v = [x for x in sb[c_] if x["valid"]]
                d[f"obs_{nm}_sum"] = sum(x["obs_eval_requests"] for x in v)
                d[f"obs_{nm}_min"] = min(x["obs_eval_requests"] for x in v)
                d[f"obs_{nm}_max"] = max(x["obs_eval_requests"] for x in v)
                for b in BOUNDS:
                    d[f"pred_{nm}_sum_{b}"] = sum(x[f"pred_requests_{b}"] for x in sb[c_])
            d["obs_ratio_pooled"] = d["obs_kv_sum"] / d["obs_base_sum"]
            d["obs_ratio_median"] = statistics.median(ob)
            d["obs_ratio_min"], d["obs_ratio_max"] = min(ob), max(ob)
            for b in BOUNDS:
                d[f"pred_ratio_pooled_{b}"] = d[f"pred_kv_sum_{b}"] / d[f"pred_base_sum_{b}"]
                d[f"pred_ratio_median_{b}"] = statistics.median(x[f"pred_ratio_{b}"] for x in rr)
                d[f"err_ratio_pooled_{b}"] = d[f"pred_ratio_pooled_{b}"] - d["obs_ratio_pooled"]
            call_summary.append(d)

    # posthoc_timing cross-check (GTASK25 eval_requests / pred_requests)
    pt_json = G10 / "c_result/posthoc_timing.json"
    ptj = json.loads(pt_json.read_text())
    pt_check = []
    for cname_, cc in ptj["cells"].items():
        t, cfgn = cname_.split("/")
        for row in cc["rows"]:
            x = next(y for y in call_rows if (y["set"], y["tool"], y["config"], y["rep"]) ==
                     ("GTASK25", t, cfgn, row["rep"]))
            pt_check.append({"cell": cname_, "rep": row["rep"],
                             "equal": (row["eval_requests"] == x["obs_eval_requests"]
                                       and row["pred_requests"] == [x["pred_requests_lo"], x["pred_requests_hi"]])})
    print("posthoc_timing call counts equal", sum(x["equal"] for x in pt_check), "/", len(pt_check))

    inputs = {}
    for s in PRED:
        inputs[str(PRED[s].relative_to(REPO))] = sha(PRED[s])
        inputs[str(VERDICT[s].relative_to(REPO))] = sha(VERDICT[s])
    for p in (MT / "gpu_mt_sim.py", MT / "gpu_mt_model.py", MT / "gpu_mt_measure.py", MT / "gpu_cost.py",
              MT / "predict_mt.py", MT / "predict_blind.py", G10 / "predict_b.py", G10 / "predict_c.py",
              MT / "selection/selection.json", MT / "selection/blind_grids.json", pt_json,
              MT / "reuse_supplement.py", Path(__file__)):
        inputs[str(p.relative_to(REPO))] = sha(p)
    raw_digest = hashlib.sha256()
    for k in sorted(obs_jobs):
        d = obs_jobs[k]
        for f in ("requests.jsonl", "windows.json", "server.log", "provenance.json"):
            raw_digest.update(sha(d / f).encode())
    out = {"status": "post_hoc", "git_head": git_head(), "python": sys.version,
           "inputs_sha256": inputs,
           "raw_lifecycles": {f"{k[0]}/r{k[1]}": str(v.relative_to(REPO)) for k, v in sorted(obs_jobs.items())},
           "raw_digest_sha256_of_file_sha256s": raw_digest.hexdigest(),
           "missing_lifecycles": missing,
           "reproduction": {"n": len(repro), "failed_reproduce_committed": n_fail,
                            "split_identity_mismatch": n_split, "checks": repro},
           "observed_vs_verdict": xcheck, "posthoc_timing_check": pt_check,
           "cells": cell_rows, "turns": turn_rows, "calls": call_rows, "call_ratios": ratio_rows,
           "call_summary": call_summary}
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(out, indent=1) + "\n")

    def wcsv(name, rows):
        p = a.csv_dir / name
        cols = []
        for r_ in rows:
            for k in r_:
                if k not in cols:
                    cols.append(k)
        with p.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            for r_ in rows:
                w.writerow({k: ("" if r_.get(k) is None else
                                (f"{r_[k]:.6f}" if isinstance(r_.get(k), float) else r_[k])) for k in cols})
        print("wrote", p)
    wcsv("G11R_B_CELLS.csv", cell_rows)
    wcsv("G11R_B_TURNS.csv", turn_rows)
    wcsv("G11R_B_CALLS.csv", call_rows + [])
    wcsv("G11R_B_CALL_RATIOS.csv", ratio_rows)
    wcsv("G11R_B_REPRO.csv", [{k: (json.dumps(v) if isinstance(v, list) else v) for k, v in r_.items()}
                               for r_ in repro])
    print("sha256", sha(a.out))
    return 1 if n_fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
