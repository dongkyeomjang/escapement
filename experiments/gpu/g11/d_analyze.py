#!/usr/bin/env python3
"""G-11 D analysis (prereg docs/research/gpu/G11_D_PREREG.md). Runs once over
the three D lifecycles.

Step attribution per probe: the [GSTEP] lines whose wall time lies in the
probe's [send, receive] interval and whose max query length is > 1. Exactly
one is expected (a max_tokens = 1 probe has one prefill step). Its reqs /
toks give the observed decode count d_obs = reqs - 1 and scheduled prefill
tokens p_obs = toks - d_obs; pure prefill iff d_obs = 0. DIRECT = prep + run
of the joined [GEXEC] (G-11 checks over every step of the lifecycle).

Decode-only control: steps of the same cell (between decode_ready and
probes_end) with max query 1 and reqs = d, compared with the GTASK25 F1 law
t = a(n) + c * sum L (c_long, a(n) from ctx_long_result) at the sum of
decode contexts estimated from the client token counts.

Cell reached: >= 20 measured probes with one attributed step, server LOOKUP
hit = L ([GPFX], matched by the response id prefix), client cached_tokens = L
(or absent when L = 0: vLLM omits the field, it is not read as 0), p_obs = q,
d_obs = d (target mode). Otherwise NOT_REACHED (kept, listed).

Hypothesis H_L (support rule fixed before data): for each (q, d) group with
all four L cells reached in all three lifecycles, the OLS slope of the
lifecycle's cell medians on L is > 0 in all three lifecycles; H_L is
supported if this holds in >= 8 of 9 groups and the pooled median
DIRECT(L=5632) - DIRECT(L=0) > 1 ms in those groups.

Exploratory fit (lifecycles 0, 1; holdout lifecycle 2, never refit):
  M0  DIRECT = mu_qd                       (no L)
  M1  DIRECT = mu_qd + gamma * q * L       (one shared gamma)
  M2  DIRECT = mu_qd + beta_qd * L         (slope per group)
  M1d gamma fitted separately for d = 0, 4, 7 (mu_qd shared form)
Holdout: residuals of lifecycle 2 cell medians under each model.
Single additive term adoptable for C only if: H_L supported, every d = 4, 7
cell reached, max/min of gamma_d over d <= 1.5, and M1 holdout max |relative
residual| <= 0.10 on the d = 4, 7 cells.

usage: d_analyze.py --run-dir <abs> --out <abs json>
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import statistics
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import exec_check as E  # noqa: E402

CTX = json.loads((HERE.parent / "g10" / "ctx_long_result" / "summary.json").read_text())
C_LONG = CTX["F1"]["c_ms_per_token"]
A_N = {int(k): v for k, v in CTX["F1"]["a_ms"].items()}
LIVES = (0, 1, 2)
FIT, HOLD = (0, 1), 2


def life_steps(run: Path):
    ev = [e for e in E.parse(run / "server.log") if e["kind"] == "STEP"]
    recs, err0 = E.parse_gexec((run / "server.log").read_text(errors="replace").splitlines())
    allt = [E.X._tkey(e["t"]) for e in ev]
    have = {r["t"] for r in recs}
    trailing = 0
    for t in reversed(allt):
        if t in have:
            break
        trailing += 1
    chk = E.check_steps(allt[:len(allt) - trailing], recs, err0, len(allt) - len(set(allt)))
    by_t = {}
    for r in recs:
        by_t.setdefault(r["t"], []).append(r)
    steps = []
    for e in ev:
        x = by_t.get(E.X._tkey(e["t"]))
        steps.append({"wall": e["wall"], "reqs": e["reqs"], "toks": e["toks"], "maxq": e["maxq"],
                      "mode": e.get("mode"), "padded": e.get("padded"),
                      "direct": (x[0]["prep"] + x[0]["run"]) if x and len(x) == 1 else None})
    return steps, chk, trailing


def analyse_life(run: Path) -> dict:
    cells = json.loads((run / "cells.json").read_text())
    summ = json.loads((run / "summary.json").read_text())
    steps, chk, trailing = life_steps(run)
    log = (run / "server.log").read_text(errors="replace")
    resets_ok = log.count("Successfully reset prefix cache")
    resets_fail = log.count("Failed to reset prefix cache")
    walls = np.array([s["wall"] for s in steps])
    lookup = {e["req"]: e["hit"] for e in E.parse(run / "server.log") if e["kind"] == "LOOKUP"}

    def server_hit(cid):
        if not cid:
            return None
        hits = [h for sid, h in lookup.items() if sid.startswith(cid + "-")]
        return hits[0] if len(hits) == 1 else None
    out = {}
    for c in cells:
        L, q, d = c["L"], c["q"], c["d"]
        pr = []
        for p in c["probes"]:
            i0, i1 = np.searchsorted(walls, p["send_wall"]), np.searchsorted(walls, p["recv_wall"])
            cand = [steps[i] for i in range(i0, i1) if steps[i]["maxq"] > 1]
            hit = server_hit(p.get("id"))
            row = {"k": p["k"], "warm": p["warm"], "cached": p["cached_tokens"], "lookup_hit": hit,
                   "n_cand": len(cand),
                   "sum_ctx_decode": p["sum_ctx_decode_at_send"]}
            if len(cand) == 1:
                s = cand[0]
                row.update({"d_obs": s["reqs"] - 1, "p_obs": s["toks"] - (s["reqs"] - 1), "mode": s["mode"],
                            "direct": s["direct"], "maxq": s["maxq"]})
            client_ok = p["cached_tokens"] == L or (p["cached_tokens"] is None and L == 0)
            row["ok"] = (len(cand) == 1 and row.get("direct") is not None and hit == L and client_ok
                         and row.get("p_obs") == q and row.get("d_obs") == d)
            pr.append(row)
        meas = [r for r in pr if not r["warm"]]
        good = [r for r in meas if r["ok"]]
        t0, t1 = c["events"]["decode_ready_wall"], c["events"]["probes_end_wall"]
        ctrl = []
        if d > 0:
            sends = [(p["send_wall"], p["sum_ctx_decode_at_send"]) for p in c["probes"]]
            for s in steps:
                if t0 <= s["wall"] <= t1 and s["maxq"] == 1 and s["reqs"] == d and s["direct"] is not None:
                    sl = min(sends, key=lambda x: abs(x[0] - s["wall"]))[1]
                    ctrl.append({"direct": s["direct"], "sum_ctx": sl, "mode": s["mode"],
                                 "model_F1": A_N[d if d in A_N else min(A_N, key=lambda n: abs(n - d))] + C_LONG * sl})
        modes = sorted({r.get("mode") for r in good})
        out[c["cell"]] = {
            "L": L, "q": q, "d": d, "pos": c["pos"],
            "requested": {"L": L, "q": q, "d": d, "target_mode": "pure_prefill" if d == 0 else "mixed"},
            "observed": {"cached": sorted({r["cached"] for r in meas}, key=str),
                         "lookup_hit": sorted({r["lookup_hit"] for r in meas}, key=str), "d_obs": sorted({r.get("d_obs") for r in meas}),
                         "p_obs": sorted({r.get("p_obs") for r in meas}), "modes": modes,
                         "sum_ctx_decode_median": statistics.median(r["sum_ctx_decode"] for r in meas) if d else 0},
            "measured": len(meas), "ok": len(good), "reached": len(good) >= 20,
            "direct_median_ms": statistics.median(r["direct"] for r in good) if good else None,
            "direct_iqr_ms": (list(np.percentile([r["direct"] for r in good], [25, 75])) if good else None),
            "direct_values_ms": [r["direct"] for r in good],
            "decode_ctrl": {"n": len(ctrl),
                            "direct_median_ms": statistics.median(x["direct"] for x in ctrl) if ctrl else None,
                            "model_F1_median_ms": statistics.median(x["model_F1"] for x in ctrl) if ctrl else None,
                            "sum_ctx_median": statistics.median(x["sum_ctx"] for x in ctrl) if ctrl else None,
                            "modes": sorted({x["mode"] for x in ctrl})},
            "probe_rows": pr,
            "decoders": c.get("decoders"), "idle_before": c.get("idle_before"), "idle_after": c.get("idle_after"),
        }
    return {"summary": summ, "exec_check": {k: chk[k] for k in ("errors", "overlaps", "max_gap_over_tau",
                                                                 "range_ok", "join_ok", "direct_valid", "max_s_ms")},
            "trailing_undrained": trailing, "resets_ok": resets_ok, "resets_fail": resets_fail,
            "cells_run": len(cells), "cells": out}


def ols_slope(xs, ys):
    xs, ys = np.asarray(xs, float), np.asarray(ys, float)
    return float(np.polyfit(xs, ys, 1)[0])


def fit_models(med: dict) -> dict:
    """med[(life, L, q, d)] = cell median (ms). Least squares on FIT lives."""
    groups = sorted({(q, d) for (_, _, q, d) in med})
    keys_fit = [k for k in med if k[0] in FIT]
    gidx = {g: i for i, g in enumerate(groups)}

    def design(keys, kind, dsel=None):
        X = []
        for (lf, L, q, d) in keys:
            row = [0.0] * len(groups)
            row[gidx[(q, d)]] = 1.0
            if kind == "M1":
                row.append(q * L)
            elif kind == "M2":
                ex = [0.0] * len(groups)
                ex[gidx[(q, d)]] = L
                row += ex
            elif kind == "M1d":
                ex = [0.0, 0.0, 0.0]
                ex[(0, 4, 7).index(d)] = q * L
                row += ex
            X.append(row)
        return np.asarray(X)

    res = {}
    keys_hold = [k for k in med if k[0] == HOLD]
    for kind in ("M0", "M1", "M2", "M1d"):
        X = design(keys_fit, kind)
        y = np.asarray([med[k] for k in keys_fit])
        beta, *_ = np.linalg.lstsq(X, y, rcond=None)
        Xh = design(keys_hold, kind)
        yh = np.asarray([med[k] for k in keys_hold])
        ph = Xh @ beta
        r = yh - ph
        rel = r / yh
        mixed = [i for i, k in enumerate(keys_hold) if k[3] > 0]
        fit_r = y - X @ beta
        res[kind] = {"params": beta.tolist(),
                     "fit_rmse_ms": float(np.sqrt(np.mean(fit_r ** 2))),
                     "holdout_mae_ms": float(np.mean(np.abs(r))), "holdout_max_abs_ms": float(np.max(np.abs(r))),
                     "holdout_max_rel": float(np.max(np.abs(rel))),
                     "holdout_max_rel_mixed": float(np.max(np.abs(rel[mixed]))) if mixed else None,
                     "holdout_residuals": {f"L{k[1]}q{k[2]}d{k[3]}": float(r[i]) for i, k in enumerate(keys_hold)}}
        if kind == "M1":
            res[kind]["gamma_ms_per_token2"] = float(beta[-1])
        if kind == "M1d":
            res[kind]["gamma_d"] = {d: float(beta[len(groups) + i]) for i, d in enumerate((0, 4, 7))}
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args()
    lives = {k: analyse_life(a.run_dir / f"life{k}") for k in LIVES if (a.run_dir / f"life{k}" / "cells.json").exists()}
    out = {"inputs": {"c_long": C_LONG, "a_n": A_N}, "lives": lives}
    med = {}
    for k, lv in lives.items():
        for name, c in lv["cells"].items():
            if c["reached"]:
                med[(k, c["L"], c["q"], c["d"])] = c["direct_median_ms"]
    # table: per cell, medians per life
    table = {}
    for k, lv in lives.items():
        for name, c in lv["cells"].items():
            t = table.setdefault(name, {"L": c["L"], "q": c["q"], "d": c["d"], "by_life": {}})
            t["by_life"][k] = {"median": c["direct_median_ms"], "reached": c["reached"], "ok": c["ok"],
                               "modes": c["observed"]["modes"], "sum_ctx": c["observed"]["sum_ctx_decode_median"],
                               "ctrl": c["decode_ctrl"]["direct_median_ms"], "ctrl_F1": c["decode_ctrl"]["model_F1_median_ms"]}
    out["table"] = table
    out["not_reached"] = sorted(f"life{k}:{n}" for k, lv in lives.items() for n, c in lv["cells"].items()
                                if not c["reached"])
    # H_L
    hl = {}
    for q in (128, 512, 1024):
        for d in (0, 4, 7):
            slopes, deltas = [], []
            complete = all((k, L, q, d) in med for k in LIVES for L in (0, 1536, 3584, 5632))
            if complete:
                for k in LIVES:
                    slopes.append(ols_slope((0, 1536, 3584, 5632), [med[(k, L, q, d)] for L in (0, 1536, 3584, 5632)]))
                    deltas.append(med[(k, 5632, q, d)] - med[(k, 0, q, d)])
            hl[f"q{q}d{d}"] = {"complete": complete, "slopes_ms_per_token": slopes,
                               "all_positive": complete and all(s > 0 for s in slopes),
                               "delta_5632_0_ms": deltas,
                               "delta_median_ms": statistics.median(deltas) if deltas else None}
    npos = sum(1 for v in hl.values() if v["all_positive"] and v["delta_median_ms"] > 1.0)
    out["H_L"] = {"groups": hl, "groups_supporting": npos,
                  "verdict": "SUPPORTED" if npos >= 8 else "NOT_SUPPORTED"}
    # decode term check
    ctrl = [(c["decode_ctrl"]["direct_median_ms"], c["decode_ctrl"]["model_F1_median_ms"])
            for lv in lives.values() for c in lv["cells"].values() if c["decode_ctrl"]["n"] > 0]
    out["decode_ctrl"] = {"cells": len(ctrl),
                          "median_rel_err": statistics.median((x - y) / x for x, y in ctrl) if ctrl else None,
                          "max_abs_rel_err": max(abs(x - y) / x for x, y in ctrl) if ctrl else None}
    # fits
    if all(k in lives for k in LIVES):
        fits = fit_models(med)
        out["fits"] = fits
        g = fits["M1d"]["gamma_d"]
        pos = [v for v in g.values() if v > 0]
        ratio = (max(pos) / min(pos)) if len(pos) == 3 else None
        mixed_reached = all(c["reached"] for lv in lives.values() for c in lv["cells"].values() if c["d"] > 0)
        cond = {"H_L_supported": out["H_L"]["verdict"] == "SUPPORTED",
                "mixed_cells_all_reached": mixed_reached,
                "gamma_d_ratio_le_1.5": ratio is not None and ratio <= 1.5,
                "M1_holdout_max_rel_mixed_le_0.10": fits["M1"]["holdout_max_rel_mixed"] is not None
                and fits["M1"]["holdout_max_rel_mixed"] <= 0.10}
        out["C_gate"] = {"conditions": cond, "gamma_d_ratio": ratio, "adoptable": all(cond.values())}
    a.out.write_text(json.dumps(out, indent=1, default=str) + "\n")
    print(json.dumps({"not_reached": out["not_reached"], "H_L": out["H_L"]["verdict"],
                      "groups_supporting": npos, "decode_ctrl": out["decode_ctrl"],
                      "C_gate": out.get("C_gate")}, indent=1, default=str))
    for name in sorted(table, key=lambda n: (table[n]["q"], table[n]["d"], table[n]["L"])):
        t = table[name]
        print(name, [None if t["by_life"].get(k, {}).get("median") is None else round(t["by_life"][k]["median"], 2)
                     for k in LIVES])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
