#!/usr/bin/env python3
"""G-11(12/05) CTXGROW report tables (post_hoc table assembly, no judgement change).

Reads the committed verdicts (``result/verdict_{required,extra}.json``), the frozen
predictions (``plans/PREDICTIONS_CTXGROW.json``) and the lifecycle logs named by each
verdict's ``used`` map. It does not re-judge: every PASS/FAIL label in the output is
copied from the verdict JSON. New quantities computed here (report only):

* per-turn observed request reuse / token ratio / mean prompt (``b/reagg_b.observe``,
  the same definition as task B and ``GPU_REUSE_SUPPLEMENT.md`` 1.1), pooled over the
  cell's used lifecycles, next to the frozen per-turn predictions (``per_turn``);
* per-cell eval-window call counts (observed vs ``full`` / ``fix_ref`` lo/hi);
* a replicate-matched recomputation of task C for the extra bundle (the committed
  extra-bundle task-C value pairs POOL+GRID r0-4 call counts with BASE r0-9 call
  counts; see GTASK30 for the defect note). Labelled ``post_hoc``.

usage: report_cg.py --run-dir <abs> --out-json <abs> --csv-dir <abs>
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "b"))
import reagg_b as RB  # noqa: E402

CFGS = ("BASE", "POOL", "POOL+GRID", "POOL2")
RUNNER = {"BASE": "CG_BASE", "POOL": "CG_POOL", "POOL+GRID": "CG_POOL+GRID", "POOL2": "CG_POOL2"}
NS = (24, 30)


def rate(a, b):
    return a / b if b else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True, type=Path)
    ap.add_argument("--out-json", required=True, type=Path)
    ap.add_argument("--csv-dir", required=True, type=Path)
    a = ap.parse_args()
    V = {b: json.loads((HERE / f"result/verdict_{b}.json").read_text()) for b in ("required", "extra")}
    P = json.loads((HERE / "plans/PREDICTIONS_CTXGROW.json").read_text())

    # observed per lifecycle (extra 'used' is a superset of required 'used')
    used = V["extra"]["used"]
    for k, d in V["required"]["used"].items():
        assert used.get(k) == d, k
    obs = {}
    for tag, d in sorted(used.items()):
        x = RB.observe(a.run_dir / d)
        obs[tag] = x

    def pooled(n, c, reps):
        L = [obs[f"n{n}.{RUNNER[c]}.r{r}"] for r in reps if f"n{n}.{RUNNER[c]}.r{r}" in obs]
        L = [x for x in L if x["valid"]]
        turns = RB.pool_turns(L)
        return L, turns

    cell_rows, turn_rows, rep_rows = [], [], []
    for n in NS:
        for c in CFGS:
            for bundle, reps, pkey in (("required", range(5), "r0-4"), ("extra", range(10), "r0-9")):
                if bundle == "extra" and c == "POOL+GRID":
                    continue
                L, turns = pooled(n, c, reps)
                vc = V[bundle]["cells"][f"{n}/{c}"]
                hits, tot = sum(x["reuse"][0] for x in L), sum(x["reuse"][1] for x in L)
                ct, cu = sum(x["hit_tokens"] for x in L), sum(x["reusable_tokens"] for x in L)
                calls = sum(x["eval_requests"] for x in L)
                # cross-check with the committed verdict
                assert [hits, tot] == vc["reuse"], (n, c, bundle)
                assert calls == vc["calls"], (n, c, bundle, calls, vc["calls"])
                row = {"bundle": bundle, "N": n, "config": c, "replicates": len(L),
                       "obs_reuse": rate(hits, tot), "obs_token": rate(ct, cu), "obs_calls": calls,
                       "obs_reuse_rep_min": min(vc["per_rep_reuse"]), "obs_reuse_rep_max": max(vc["per_rep_reuse"]),
                       "obs_token_rep_min": min(vc["per_rep_token"]), "obs_token_rep_max": max(vc["per_rep_token"]),
                       "obs_queue_mean": vc["queue_mean"], "regime_obs": vc["regime_obs"]}
                for b in ("lo", "hi"):
                    pc = P["cells"][str(n)][pkey][b][c]
                    row[f"pred_reuse_{b}"] = pc["reuse_rate"]
                    row[f"pred_token_{b}"] = pc["token_reuse_ratio"]
                    row[f"err_reuse_{b}"] = pc["reuse_rate"] - row["obs_reuse"]
                    row[f"err_token_{b}"] = pc["token_reuse_ratio"] - row["obs_token"]
                    row[f"full_calls_{b}"] = pc["unified_full"]["requests_in_window"]
                    row[f"fixref_calls_{b}"] = pc["unified_fix_ref"]["requests_in_window"]
                    row[f"R_PRED_median_{b}"] = pc["R_PRED_median"]
                if c != "BASE":
                    k = V[bundle]["cost"][f"{n}/{c}"]
                    row["cost_ref"] = k["ref"]
                    row["direct_valid_pairs"] = k["direct_valid_pairs"]
                    row["obs_cost_median"] = k["lo"]["obs_median"]
                    row["obs_cost_ci_lo"], row["obs_cost_ci_hi"] = k["lo"]["ci95"]
                    row["obs_cost_rep_min"], row["obs_cost_rep_max"] = k["lo"]["per_rep_range"]
                    for b in ("lo", "hi"):
                        row[f"recon_median_{b}"] = k[b]["recon_median"]
                        row[f"R_PRED_judged_{b}"] = k[b]["pred"]
                        row[f"cost_basic_{b}"] = k[b]["basic"]
                        row[f"cost_strong_{b}"] = k[b]["strong"]
                cell_rows.append(row)
                if bundle == "required":
                    for t in range(1, 8):
                        o = turns.get(t, {})
                        tr = {"N": n, "config": c, "turn": t, "obs_n": o.get("n", 0),
                              "obs_reuse": rate(o.get("hit", 0), o.get("n", 0)),
                              "obs_token": rate(o.get("cached", 0), o.get("reusable", 0)),
                              "obs_mean_prompt": rate(o.get("prompt", 0), o.get("n", 0))}
                        for b in ("lo", "hi"):
                            pt = P["cells"][str(n)]["r0-4"][b][c]["per_turn"].get(str(t))
                            tr[f"pred_n_{b}"] = pt["n"] if pt else 0
                            tr[f"pred_reuse_{b}"] = pt["reuse_rate"] if pt else None
                            tr[f"pred_token_{b}"] = pt["token_ratio"] if pt else None
                            tr[f"pred_mean_prompt_{b}"] = pt["mean_prompt"] if pt else None
                            tr[f"err_reuse_{b}"] = RB.sub(tr[f"pred_reuse_{b}"], tr["obs_reuse"])
                            tr[f"err_token_{b}"] = RB.sub(tr[f"pred_token_{b}"], tr["obs_token"])
                        turn_rows.append(tr)
            # per replicate calls (r0-9 where present)
            for r in range(10):
                tag = f"n{n}.{RUNNER[c]}.r{r}"
                if tag in obs:
                    x = obs[tag]
                    rep_rows.append({"N": n, "config": c, "rep": r, "lifecycle": x["run"], "valid": x["valid"],
                                     "preemptions": x["preemptions"], "eval_requests": x["eval_requests"],
                                     "reuse_hits": x["reuse"][0], "reuse_n": x["reuse"][1],
                                     "hit_tokens": x["hit_tokens"], "reusable_tokens": x["reusable_tokens"]})

    # task C, extra bundle, replicate-matched (post_hoc)
    def calls_sum(n, c, reps):
        return sum(obs[f"n{n}.{RUNNER[c]}.r{r}"]["eval_requests"] for r in reps)

    wc = {"rule": "replicate-matched: config rows and BASE rows over the same replicate set "
                  "(POOL+GRID r0-4 vs BASE r0-4; POOL, POOL2 r0-9 vs BASE r0-9)", "cells": {}}
    sa = {"full": 0.0, "fix_ref": 0.0}
    sb = {"full": 0.0, "fix_ref": 0.0}
    for n in NS:
        for c in ("POOL", "POOL+GRID", "POOL2"):
            reps, pkey = (range(5), "r0-4") if c == "POOL+GRID" else (range(10), "r0-9")
            oc = calls_sum(n, c, reps) / calls_sum(n, "BASE", reps)
            orr = V["extra"]["work_c"]["cells"][f"{n}/{c}"]["obs_reuse"]
            e = {"obs_calls_ratio": oc, "obs_reuse": orr}
            for m, key in (("full", "unified_full"), ("fix_ref", "unified_fix_ref")):
                pcr = sum(P["cells"][str(n)][pkey][b][c][key]["calls_ratio"] for b in ("lo", "hi")) / 2
                prr = sum(P["cells"][str(n)][pkey][b][c][key]["reuse_rate"] for b in ("lo", "hi")) / 2
                e[m] = {"calls_ratio": pcr, "reuse_rate": prr, "err_calls": pcr - oc, "err_reuse": prr - orr}
                sa[m] += abs(pcr - oc)
                sb[m] += abs(prr - orr)
            wc["cells"][f"{n}/{c}"] = e
    allc = [e["obs_calls_ratio"] for e in wc["cells"].values()]
    informative = not all(0.97 <= x <= 1.03 for x in allc)
    ca = informative and sa["full"] <= 0.5 * sa["fix_ref"]
    cb = sb["full"] <= 0.5 * sb["fix_ref"]
    wc.update({"sum_abs_calls": sa, "sum_abs_reuse": sb, "calls_informative": informative, "a": ca, "b": cb,
               "verdict_post_hoc": ("완료 기반 계산 필요" if ca and cb else "부분" if (ca or cb) else "구별되지 않음")})
    # sanity: the committed required-bundle task C is reproduced by the same code path
    wr = V["required"]["work_c"]
    for k, e in wr["cells"].items():
        n, c = k.split("/")
        oc = calls_sum(int(n), c, range(5)) / calls_sum(int(n), "BASE", range(5))
        assert abs(oc - e["obs_calls_ratio"]) < 1e-12, k

    out = {"run_dir": str(a.run_dir), "cells": cell_rows, "turns": turn_rows, "replicates": rep_rows,
           "work_c_extra_matched": wc}
    a.out_json.write_text(json.dumps(out, indent=1, ensure_ascii=False))
    for name, rows in (("CELLS", cell_rows), ("TURNS", turn_rows), ("REPLICATES", rep_rows)):
        keys = []
        for r_ in rows:
            keys += [k for k in r_ if k not in keys]
        with open(a.csv_dir / f"G11R_CTXGROW_{name}.csv", "w", newline="") as f:
            w = csv.DictWriter(f, keys, lineterminator="\n")
            w.writeheader()
            for r_ in rows:
                w.writerow({k: (f"{v:.6f}" if isinstance(v, float) else v) for k, v in r_.items()})
    print(json.dumps(wc, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
