#!/usr/bin/env python3
"""G-11(12/05) work A + C verdicts for CTXGROW (prereg docs/research/gpu/G11R_CTXGROW_PREREG.md §6).

Predictions: plans/PREDICTIONS_CTXGROW.json, recommendation plans/SELECTION_CTXGROW.json
(both committed before the measurement). Runs once per bundle.

--bundle required: cells N_A, N_S x {BASE, POOL, POOL+GRID, POOL2} x r0-r4 -> all verdicts.
--bundle extra:    adds r5-r9 of the extra-bundle configurations -> 10-pair report of
                   selection gap and gain (report; the verdicts of the required bundle stand).

Reference cost channel: DIRECT_EXEC with the overlap tolerance
0.01 ms + float32 spacing at s (directive §3.2, preregistered before any CTXGROW data);
the G-10 rule (0.01 ms) is reported side by side. A replicate's paired DIRECT ratio
needs both lifecycles DIRECT-valid. A cell with < 3 DIRECT-valid paired replicates is
`NA` for DIRECT and judged on RECON, marked "공통 비용 모형 아래".

usage: judge_cg.py --run-dir <abs> --out <abs json> --bundle required|extra
"""

from __future__ import annotations

import argparse
from bisect import bisect_right
import json
from pathlib import Path
import random
import statistics
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
G10 = HERE.parent / "g10"
MT = HERE.parent / "multiturn"
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(G10))
sys.path.insert(0, str(MT))
sys.path.insert(0, str(HERE.parent / "obs"))

import gpu_mt_measure as M  # noqa: E402
import exec_measure as X  # noqa: E402
import g10_common as G  # noqa: E402
from main_judge import decode_h  # noqa: E402
from parse_obs import parse  # noqa: E402

PRED = HERE / "plans" / "PREDICTIONS_CTXGROW.json"
SEL = HERE / "plans" / "SELECTION_CTXGROW.json"
CFGS = ("BASE", "POOL", "POOL+GRID", "POOL2")
RUNNER = {c: f"CG_{c}" for c in CFGS}
BOUNDS = ("lo", "hi")
NULL_REUSE = 0.84718                # NPU TASK82 constant (GPU prereg rev 1 §7.2)
NULL_TOKEN = 7091984 / 10468912     # GTASK11 BASE N20-26 observed Σcached / Σcap (GPU_REUSE_SUPPLEMENT §1.1)
TOL_CELL, TOL_MEAN = 0.10, 0.05
TOL_COST, TOL_STRONG, TOL_SEL = 0.03, 0.01, 0.01
Q_THRESH = 0.1
MIN_DIRECT = 3
BOOT, BOOT_SEED = 10_000, 20271250
TOL_OVL = 0.01


def tag(n: int, c: str, r: int) -> str:
    return f"n{n}.{RUNNER[c]}.r{r}"


def overlaps_f32(run: Path) -> dict:
    """Overlap count with tolerance 0.01 ms + float32 spacing at s (= g10/posthoc_f32.recount)."""
    steps, _, _ = X.window_steps(run)
    gx = X.gexec(run / "server.log")
    strict = f32 = 0
    pe = None
    for e, _, _ in steps:
        x = gx.get(X._tkey(e["t"]))
        if x is None:
            pe = None
            continue
        if pe is not None:
            if x["s"] < pe - TOL_OVL:
                strict += 1
            if pe - x["s"] > TOL_OVL + float(np.spacing(np.float32(x["s"]))):
                f32 += 1
        pe = x["s"] + x["prep"] + x["run"]
    return {"strict": strict, "f32": f32}


def queue_obs(run: Path) -> float | None:
    """Step-weighted mean waiting-queue length over the window steps (GTASK14 /
    obs_dynamics rule: sent but not yet LOOKUP-ed, sampled at each [GSTEP] wall)."""
    import boundary_sensitivity as BS
    rows = [json.loads(l) for l in (run / "requests.jsonl").read_text().splitlines() if l.strip()]
    win = json.loads((run / "windows.json").read_text())
    ev = parse(run / "server.log")
    smap = BS.sid_map(ev, rows)
    cid2sid = {r["request_id"]: s for s, r in smap.items()}
    lw = {}
    for e in ev:
        if e["kind"] == "LOOKUP":
            lw.setdefault(e["req"], e["wall"])
    o = win["origin_wall"]
    steps, _, _ = X.window_steps(run)
    sends = sorted(o + r["sent_s"] for r in rows)
    admits = sorted(lw[cid2sid[r["request_id"]]] for r in rows if r["request_id"] in cid2sid
                    and cid2sid[r["request_id"]] in lw)
    q = [bisect_right(sends, e["wall"]) - bisect_right(admits, e["wall"]) for e, _, _ in steps]
    return statistics.fmean(q) if q else None


def load(d: Path) -> dict:
    m = M.lifecycle_metrics(d)
    x = X.exec_metrics(d, m)
    ov = overlaps_f32(d)
    rows = [json.loads(l) for l in (d / "requests.jsonl").read_text().splitlines() if l.strip()]
    win = json.loads((d / "windows.json").read_text())
    w0, w1 = win["warmup_end_s"], win["eval_end_s"]
    wl = None
    try:
        from main_judge import window_lines
        wl = window_lines(d)
    except Exception:
        wl = None
    return {"dir": d.name, "valid": m["valid"],
            "preemptions": m["metric_delta"].get("vllm:num_preemptions_total", 0.0),
            "reasons": m["invalid_reasons"] + m["checks"]["invalid_reasons_runner"], "m": m, "x": x,
            "overlaps_strict": ov["strict"], "overlaps_f32": ov["f32"],
            "direct_ok": x["direct_complete"] and ov["f32"] == 0 and x["nonpositive"] == 0,
            "direct_ok_g10": x["direct_complete"] and x["overlaps"] == 0 and x["nonpositive"] == 0,
            "calls": sum(1 for r in rows if w0 <= r["sent_s"] < w1),
            "truncated": sum(1 for r in rows if r["prompt_tokens"] is not None
                             and r["prompt_tokens"] != r["sent_prompt_len"]),
            "h": decode_h(d, wl) if wl else None, "queue": queue_obs(d)}


def boot_joint(rows: list[dict], fn, seed: int):
    """Percentile CI of fn(resampled rows); rows = replicate rows resampled together."""
    rng = random.Random(seed)
    vals = []
    for _ in range(BOOT):
        s = rng.choices(rows, k=len(rows))
        v = fn(s)
        if v is not None:
            vals.append(v)
    vals.sort()
    if not vals:
        return None
    return [vals[int(0.025 * len(vals))], vals[int(0.975 * len(vals)) - 1]]


def tvd(p: dict, q: dict) -> float:
    p = {int(k): v for k, v in p.items()}
    q = {int(k): v for k, v in q.items()}
    ks = set(p) | set(q)
    return 0.5 * sum(abs(p.get(k, 0.0) - q.get(k, 0.0)) for k in ks)


def norm(h: dict) -> dict:
    s = sum(h.values())
    return {int(k): v / s for k, v in h.items()} if s else {}


def final_label(base_pass: bool, skill: str) -> str:
    if not base_pass:
        return "FAIL"
    return {"PASS": "PASS", "NOT_INFORMATIVE": "PASS (skill NOT_INFORMATIVE)"}.get(
        skill, "NOT_CONFIRMED (base PASS, skill FAIL)")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--bundle", required=True, choices=("required", "extra"))
    a = ap.parse_args()
    PJ = json.loads(PRED.read_text())
    SJ = json.loads(SEL.read_text())
    NS = (PJ["N_A"], PJ["N_S"])
    reps = range(5) if a.bundle == "required" else range(10)
    OJ = json.loads((HERE / "plans" / "ORDER_CG.json").read_text())
    # configurations judged on all replicates of this bundle (extra: the extra-bundle set)
    CS = {n: tuple(CFGS) if a.bundle == "required" else tuple(OJ["extra_configs"][str(n)]) for n in NS}

    def pk(n, c):  # prediction block matching the replicates a cell can have
        return "r0-4" if (a.bundle == "required" or c not in CS[n]) else "r0-9"
    runs, hist = {}, {}
    for n in NS:
        for c in CFGS:
            for r in reps:
                t = tag(n, c, r)
                for d in (a.run_dir / t, a.run_dir / f"{t}.retry1"):
                    if not (d / "windows.json").exists():
                        continue
                    try:
                        L = load(d)
                    except Exception as ex:
                        hist.setdefault(t, []).append({"dir": d.name, "valid": False, "reasons": [repr(ex)]})
                        continue
                    hist.setdefault(t, []).append({k: L[k] for k in ("dir", "valid", "preemptions", "reasons", "direct_ok",
                                                                     "direct_ok_g10", "overlaps_strict", "overlaps_f32",
                                                                     "truncated")} | {"missing_window": L["x"]["missing_window"]})
                    cur = runs.get(t)
                    if L["preemptions"] > 0 and cur is None:
                        runs[t] = L
                    elif L["valid"] and L["preemptions"] == 0 and (
                            cur is None or (cur["preemptions"] == 0 and not cur["direct_ok"] and L["direct_ok"])):
                        runs[t] = L
    ok = lambda L: L is not None and L["valid"] and L["preemptions"] == 0  # noqa: E731
    out: dict = {"bundle": a.bundle, "N": list(NS), "validity": hist,
                 "used": {k: v["dir"] for k, v in runs.items()},
                 "preemption_lifecycles": sorted(k for k, v in runs.items() if v["preemptions"] > 0),
                 "null_reuse": NULL_REUSE, "null_token": NULL_TOKEN}
    ver: dict = {}
    cells: dict = {}
    for n in NS:
        for c in CFGS:
            P = PJ["cells"][str(n)][pk(n, c)]
            Ls = [(r, runs.get(tag(n, c, r))) for r in reps]
            Ls = [(r, L) for r, L in Ls if ok(L)]
            if not Ls:
                continue
            hits = sum(L["m"]["reuse"][0] for _, L in Ls)
            tot = sum(L["m"]["reuse"][1] for _, L in Ls)
            ht = sum(L["m"]["hit_tokens"] for _, L in Ls)
            rt = sum(L["m"]["reusable_tokens"] for _, L in Ls)
            h = {}
            for _, L in Ls:
                for k, v in (L["h"] or {}).items():
                    h[int(k)] = h.get(int(k), 0) + v
            cell = {"replicates": [r for r, _ in Ls], "reuse": [hits, tot], "reuse_rate": hits / tot,
                    "token_reuse_ratio": ht / rt, "hit_tokens": ht, "reusable_tokens": rt,
                    "per_rep_reuse": [L["m"]["reuse_rate"] for _, L in Ls],
                    "per_rep_token": [L["m"]["hit_tokens"] / L["m"]["reusable_tokens"] for _, L in Ls],
                    "calls": sum(L["calls"] for _, L in Ls), "h": norm(h),
                    "queue_mean": statistics.fmean(L["queue"] for _, L in Ls if L["queue"] is not None),
                    "truncated": sum(L["truncated"] for _, L in Ls), "pred": {}}
            cell["regime_obs"] = "queue" if cell["queue_mean"] >= Q_THRESH else "no_queue"
            for b in BOUNDS:
                p = P[b][c]
                cell["pred"][b] = {"reuse_rate": p["reuse_rate"], "token_reuse_ratio": p["token_reuse_ratio"],
                                   "err_req": p["reuse_rate"] - cell["reuse_rate"],
                                   "err_tok": p["token_reuse_ratio"] - cell["token_reuse_ratio"],
                                   "tvd_h": tvd(p["h_decode"], cell["h"]) if cell["h"] else None,
                                   "regime_pred": p["regime"], "queue_pred": p["queue_mean"]}
            cells[f"{n}/{c}"] = cell
    out["cells"] = cells
    complete = len(cells) == 2 * len(CFGS)
    ver["cells_with_data"] = len(cells)
    # ---- reuse (request, token) — GPU prereg rev 1 §5.1 / §7.2
    for metric, key, null in (("reuse_req", "err_req", NULL_REUSE), ("reuse_tok", "err_tok", NULL_TOKEN)):
        obs_key = "reuse_rate" if metric == "reuse_req" else "token_reuse_ratio"
        mae0 = statistics.fmean(abs(null - v[obs_key]) for v in cells.values()) if cells else None
        for b in BOUNDS:
            es = [v["pred"][b][key] for v in cells.values()]
            if not es:
                ver[f"{metric}_{b}"] = "NA"
                continue
            a_ok = all(abs(e) <= TOL_CELL for e in es)
            b_ok = abs(statistics.fmean(es)) <= TOL_MEAN
            mae = statistics.fmean(abs(e) for e in es)
            skill = "NOT_INFORMATIVE" if mae0 < 0.05 else ("PASS" if mae <= 0.5 * mae0 else "FAIL")
            ver[f"{metric}_{b}"] = {"a_cells_within_0.10": f"{sum(abs(e) <= TOL_CELL for e in es)}/{len(es)}",
                                    "mean_err": statistics.fmean(es), "mae": mae, "max_abs": max(abs(e) for e in es),
                                    "null": null, "mae_null": mae0, "skill": skill,
                                    "final": final_label(a_ok and b_ok and complete, skill)
                                    + ("" if complete else " (INCOMPLETE)")}
    # ---- cost ratios to BASE (rev 1 §5.2 / §7.3), DIRECT reference with RECON fallback
    cost = {}
    for n in NS:
        for c in CFGS[1:]:
            P = PJ["cells"][str(n)][pk(n, c)]
            rows = []
            for r in reps:
                kb, kk = runs.get(tag(n, "BASE", r)), runs.get(tag(n, c, r))
                if not (ok(kb) and ok(kk)):
                    continue
                row = {"rep": r}
                for b in BOUNDS:
                    row[f"R_RECON_{b}"] = kk["x"]["recon_per_turn_s"][b] / kb["x"]["recon_per_turn_s"][b]
                    row[f"R_PRED_{b}"] = P[b][c]["R_PRED_per_rep"][r]
                if kb["direct_ok"] and kk["direct_ok"]:
                    row["R_DIRECT"] = kk["x"]["direct_per_turn_s"] / kb["x"]["direct_per_turn_s"]
                if kb["direct_ok_g10"] and kk["direct_ok_g10"]:
                    row["R_DIRECT_g10rule"] = kk["x"]["direct_per_turn_s"] / kb["x"]["direct_per_turn_s"]
                row["calls_ratio"] = kk["calls"] / kb["calls"]
                rows.append(row)
            if not rows:
                continue
            nd = sum(1 for x in rows if "R_DIRECT" in x)
            ref = "DIRECT" if nd >= MIN_DIRECT else "RECON (공통 비용 모형 아래)"
            ent = {"rows": rows, "direct_valid_pairs": nd, "ref": ref}
            for b in BOUNDS:
                refk = "R_DIRECT" if ref == "DIRECT" else f"R_RECON_{b}"
                jr = [x for x in rows if refk in x]
                if not jr:
                    continue
                m = statistics.median(x[refk] for x in jr)
                ci = list(G.boot_ci([x[refk] for x in jr], BOOT_SEED))
                pred = statistics.median(x[f"R_PRED_{b}"] for x in jr)
                if ci[0] <= 1 <= ci[1]:
                    basic = abs(pred - 1) <= TOL_COST
                else:
                    basic = abs(pred - m) <= TOL_COST and (1 - pred) * (1 - m) > 0
                ent[b] = {"pred": pred, "obs_median": m, "ci95": ci, "diff": pred - m, "basic": basic,
                          "strong": ci[0] - TOL_STRONG <= pred <= ci[1] + TOL_STRONG,
                          "per_rep_range": [min(x[refk] for x in jr), max(x[refk] for x in jr)],
                          "recon_median": statistics.median(x[f"R_RECON_{b}"] for x in rows),
                          "direct_g10rule_median": (statistics.median(x["R_DIRECT_g10rule"] for x in rows
                                                                      if "R_DIRECT_g10rule" in x)
                                                    if any("R_DIRECT_g10rule" in x for x in rows) else None)}
            cost[f"{n}/{c}"] = ent
    out["cost"] = cost
    for b in BOUNDS:
        es = [v[b] for v in cost.values() if b in v]
        if not es:
            ver[f"cost_{b}"] = "NA"
            continue
        nb, ns_ = sum(e["basic"] for e in es), sum(e["strong"] for e in es)
        e1, e0 = sum(abs(e["diff"]) for e in es), sum(abs(1 - e["obs_median"]) for e in es)
        skill = "NOT_INFORMATIVE" if e0 / len(es) < 0.01 else ("PASS" if e1 <= 0.5 * e0 else "FAIL")
        base_pass = nb == len(es) and ns_ >= len(es) - 1 and len(es) == 6
        ver[f"cost_{b}"] = {"basic": f"{nb}/{len(es)}", "strong": f"{ns_}/{len(es)}", "err_sum": e1, "null_err_sum": e0,
                            "skill": skill, "old_rule_not_informative": all(e["ci95"][0] <= 1 <= e["ci95"][1] for e in es),
                            "refs": {k: v["ref"] for k, v in cost.items()},
                            "final": final_label(base_pass, skill) + ("" if len(es) == 6 else " (INCOMPLETE)")}
    # ---- per-config observed cost per call (normalised to BASE, paired), rows per N
    def obs_rows(n):
        rr = []
        for r in reps:
            Ls = {c: runs.get(tag(n, c, r)) for c in CS[n]}
            if not all(ok(L) for L in Ls.values()):
                continue
            row = {"rep": r}
            dok = all(L["direct_ok"] for L in Ls.values())
            for c, L in Ls.items():
                row[f"recon_lo_{c}"] = L["x"]["recon_per_turn_s"]["lo"]
                row[f"recon_hi_{c}"] = L["x"]["recon_per_turn_s"]["hi"]
                row[f"direct_{c}"] = L["x"]["direct_per_turn_s"] if dok else None
            rr.append(row)
        return rr

    def ratio_med(rows, num, den, chan):
        xs = [x[f"{chan}_{num}"] / x[f"{chan}_{den}"] for x in rows
              if x.get(f"{chan}_{num}") is not None and x.get(f"{chan}_{den}") is not None]
        return statistics.median(xs) if xs else None

    sel, gain, rank = {}, {}, {}
    for n in NS:
        rows = obs_rows(n)
        nd = sum(1 for x in rows if x["direct_BASE"] is not None)
        chans = ["direct"] if nd >= MIN_DIRECT else []
        chans += ["recon_lo", "recon_hi"]
        primary = chans[0]
        rec = SJ[str(n)]["full"]["recommended"]
        rec_fix = SJ[str(n)]["fix_ref"]["recommended"]
        ent = {"recommended_full": rec, "recommended_fix_ref": rec_fix, "argmin_pred": SJ[str(n)]["full"]["argmin"],
               "rows_used": len(rows), "direct_rows": nd, "primary_channel": primary}
        for ch in chans:
            dr = [x for x in rows if x.get(f"{ch}_BASE") is not None]
            if not dr:
                continue
            cs = CS[n]
            ratios = {c: ratio_med(dr, c, "BASE", ch) for c in cs}
            best = min(cs, key=lambda c: (ratios[c], CFGS.index(c)))

            def gap_of(s, rc=rec, bc=best, ch=ch):
                rcm = statistics.median(x[f"{ch}_{rc}"] / x[f"{ch}_BASE"] for x in s)
                bcm = statistics.median(x[f"{ch}_{bc}"] / x[f"{ch}_BASE"] for x in s)
                return rcm / bcm - 1
            g = ratios[rec] / ratios[best] - 1
            nb = [ratios[c] for c in cs if c != "BASE"]
            e = {"ratios_to_base": ratios, "observed_best": best, "gap": g, "gap_ci95": boot_joint(dr, gap_of, BOOT_SEED),
                 "pass": g <= TOL_SEL, "low_discrimination": max(nb) / min(nb) - 1 <= TOL_SEL,
                 "gap_fix_ref_rec": ratios[rec_fix] / ratios[best] - 1 if rec_fix in ratios else None,
                 "candidates": list(cs)}
            ent[ch] = e
            gs = {}
            for num in sorted(({rec, "POOL+GRID", "POOL2"} - {"POOL"}) & set(cs)):
                xs = [x[f"{ch}_{num}"] / x[f"{ch}_POOL"] for x in dr]
                med = statistics.median(xs)
                ci = list(G.boot_ci(xs, BOOT_SEED))
                lab = "이점 확인" if ci[1] < 1 else ("손해" if ci[0] > 1 else "동률 또는 INCONCLUSIVE")
                pr = {}
                for b in BOUNDS:
                    Pn = PJ["cells"][str(n)][pk(n, num)][b]
                    pr[b] = Pn[num]["R_PRED_median"] / Pn["POOL"]["R_PRED_median"]
                pm = (pr["lo"] + pr["hi"]) / 2
                gs[f"{num}/POOL"] = {"median": med, "ci95": ci, "per_rep_range": [min(xs), max(xs)], "label": lab,
                                     "pred": pr, "pred_in_ci": ci[0] <= pm <= ci[1], "is_recommended": num == rec}
            gain.setdefault(str(n), {})[ch] = gs
            # ranking (rev 1 §5.3), pairs where the lo and hi predictions agree in direction
            Pn = PJ["cells"][str(n)]["r0-4" if a.bundle == "required" else "r0-9"]
            pairs = []
            for i, c1 in enumerate(cs):
                for c2 in cs[i + 1:]:
                    xs = [x[f"{ch}_{c2}"] / x[f"{ch}_{c1}"] for x in dr]
                    ci = list(G.boot_ci(xs, BOOT_SEED))
                    dl = Pn["lo"][c2]["price_per_turn_s"] - Pn["lo"][c1]["price_per_turn_s"]
                    dh = Pn["hi"][c2]["price_per_turn_s"] - Pn["hi"][c1]["price_per_turn_s"]
                    consistent = dl * dh > 0
                    resolved = not (ci[0] <= 1 <= ci[1])
                    agree = (dl < 0) == (statistics.median(xs) < 1) if (consistent and resolved) else None
                    pairs.append({"pair": f"{c2}/{c1}", "median": statistics.median(xs), "ci95": ci,
                                  "pred_direction_consistent": consistent, "resolved": resolved, "agree": agree})
            judged = [p for p in pairs if p["agree"] is not None]
            rank.setdefault(str(n), {})[ch] = {"pairs": pairs, "judged": len(judged),
                                               "verdict": "UNRESOLVED" if not judged else
                                               ("PASS" if all(p["agree"] for p in judged) else "FAIL")}
        sel[str(n)] = ent
    out["selection"], out["gain"], out["rank"] = sel, gain, rank
    ver["selection_gap"] = {n: {"primary": e["primary_channel"], "gap": e.get(e["primary_channel"], {}).get("gap"),
                                "verdict": ("PASS" if e.get(e["primary_channel"], {}).get("pass") else "FAIL")
                                if e["primary_channel"] in e else "NA",
                                "low_discrimination": e.get(e["primary_channel"], {}).get("low_discrimination")}
                            for n, e in sel.items()}
    ver["rank"] = {n: {ch: v["verdict"] for ch, v in r.items()} for n, r in rank.items()}
    # ---- h (rev 1 §5.6 / §7.4)
    uni = {k: 1 / 8 for k in range(1, 9)}
    for b in BOUNDS:
        tv = [v["pred"][b]["tvd_h"] for v in cells.values() if v["pred"][b]["tvd_h"] is not None]
        tu = [tvd(uni, v["h"]) for v in cells.values() if v["h"]]
        if not tv:
            ver[f"h_{b}"] = "NA"
            continue
        base_pass = statistics.median(tv) <= 0.10 and max(tv) <= 0.20
        skill = "PASS" if statistics.median(tv) <= 0.5 * statistics.median(tu) else "FAIL"
        ver[f"h_{b}"] = {"tvd_median": statistics.median(tv), "tvd_max": max(tv), "uniform_tvd_median": statistics.median(tu),
                         "skill": skill, "final": final_label(base_pass, skill)}
    # ---- regime (report)
    ver["regime_agree"] = {b: f"{sum(v['pred'][b]['regime_pred'] == v['regime_obs'] for v in cells.values())}/{len(cells)}"
                           for b in BOUNDS}
    # ---- work C: full vs fix_ref, non-BASE cells
    wc = {"cells": {}}
    sa = {"full": 0.0, "fix_ref": 0.0}
    sb = {"full": 0.0, "fix_ref": 0.0}
    obs_calls = []
    for n in NS:
        for c in CFGS[1:]:
            P = PJ["cells"][str(n)][pk(n, c)]
            k = f"{n}/{c}"
            if k not in cells or f"{n}/BASE" not in cells:
                continue
            oc = cells[k]["calls"] / cells[f"{n}/BASE"]["calls"]
            obs_calls.append(oc)
            e = {"obs_calls_ratio": oc, "obs_reuse": cells[k]["reuse_rate"]}
            for mdl in ("full", "fix_ref"):
                pc = statistics.fmean(P[b][c][f"unified_{mdl}"]["calls_ratio"] for b in BOUNDS)
                pr = statistics.fmean(P[b][c][f"unified_{mdl}"]["reuse_rate"] for b in BOUNDS)
                e[mdl] = {"calls_ratio": pc, "reuse_rate": pr, "err_calls": pc - oc, "err_reuse": pr - cells[k]["reuse_rate"]}
                sa[mdl] += abs(pc - oc)
                sb[mdl] += abs(pr - cells[k]["reuse_rate"])
            wc["cells"][k] = e
    a_inf = not all(0.97 <= x <= 1.03 for x in obs_calls) if obs_calls else False
    a_win = sa["full"] <= 0.5 * sa["fix_ref"] if a_inf else None
    b_win = sb["full"] <= 0.5 * sb["fix_ref"]
    if not obs_calls:
        wv = "NA"
    elif a_win is None:
        wv = "완료 기반 계산 필요" if b_win else "구별되지 않음"
    else:
        wv = ("완료 기반 계산 필요" if (a_win and b_win) else "부분" if (a_win or b_win) else "구별되지 않음")
    wc.update({"sum_abs_calls": sa, "sum_abs_reuse": sb, "calls_informative": a_inf,
               "a": "NOT_INFORMATIVE" if not a_inf else a_win, "b": b_win, "verdict": wv,
               "recommendation_differs": {str(n): SJ[str(n)]["full"]["recommended"] != SJ[str(n)]["fix_ref"]["recommended"]
                                          for n in NS}})
    out["work_c"] = wc
    ver["work_c"] = wv
    out["verdict"] = ver
    a.out.write_text(json.dumps(out, indent=1, default=str) + "\n")
    print(json.dumps(ver, indent=1, default=str, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
