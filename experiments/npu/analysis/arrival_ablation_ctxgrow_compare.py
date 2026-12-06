#!/usr/bin/env python3
"""CTXGROW: ``full`` and ``fix_iso`` predictions against the measured cells.

Predictions: ``docs/research/arrival_ablation/ctxgrow/PREDICTIONS_CTXGROW_FIX_ISO.json``
(commit ``3718566``, written before the measured values existed on the remote).
Observations: ``docs/research/gpu/G11R_CTXGROW_CELLS.csv`` (GTASK30, required
bundle = plans r0-r4, the bundle the predictions above were made for).

Comparison fixed in ARRIVAL_ABLATION_PLAN.md section 8: eight cells, request
reuse, token reuse ratio, cost ratio to BASE, evaluation-window call ratio to
BASE; prediction = mean of the lo and hi bounds; sums of absolute errors side
by side. Verdict: ``full`` sum <= 0.5 x ``fix_iso`` sum on request reuse and on
the call ratio -> ``완료 기반 계산 필요``; one of them -> ``부분``; else
``구별되지 않음``.

    python3 experiments/npu/analysis/arrival_ablation_ctxgrow_compare.py \
        --out-dir docs/research/arrival_ablation/ctxgrow
"""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import statistics

REPO = Path(__file__).resolve().parents[3]
PRED = REPO / "docs/research/arrival_ablation/ctxgrow/PREDICTIONS_CTXGROW_FIX_ISO.json"
OBS = REPO / "docs/research/gpu/G11R_CTXGROW_CELLS.csv"
CFG = ("BASE", "POOL", "POOL+GRID", "POOL2")
MODELS = ("full", "fix_iso")
METRICS = (("reuse", "reuse_rate", "요청 단위 재사용률", True),
           ("token", "token_reuse_ratio", "token 단위 재사용 비율", True),
           ("cost", "R_PRED_pooled", "BASE 대비 비용 비", False),
           ("calls", "calls_ratio", "BASE 대비 호출 수 비", False))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out-dir", type=Path, required=True)
    a = ap.parse_args()
    pred = json.loads(PRED.read_text())
    rows = {(int(r["N"]), r["config"]): r for r in csv.DictReader(OBS.open(newline=""))
            if r["bundle"] == "required"}
    ns = sorted({n for n, _ in rows})
    cells = []
    for n in ns:
        base_calls = int(rows[(n, "BASE")]["obs_calls"])
        for cn in CFG:
            r = rows[(n, cn)]
            obs = {"reuse": float(r["obs_reuse"]), "token": float(r["obs_token"]),
                   "cost": float(r["obs_cost_median"]) if cn != "BASE" else None,
                   "calls": int(r["obs_calls"]) / base_calls if cn != "BASE" else None}
            c = {"n": n, "config": cn, "obs": obs, "obs_reuse_rep_range": [float(r["obs_reuse_rep_min"]),
                                                                           float(r["obs_reuse_rep_max"])]}
            for m in MODELS:
                c[m] = {k: statistics.fmean(pred["cells"][str(n)]["r0-4"][b][cn][m][f] for b in ("lo", "hi"))
                        for k, f, _, _ in METRICS}
            # the committed full prediction must be the one the GPU session judged
            for b in ("lo", "hi"):
                got = pred["cells"][str(n)]["r0-4"][b][cn]["full"]["reuse_rate"]
                assert abs(got - float(r[f"pred_reuse_{b}"])) < 5e-7, (n, cn, b, got, r[f"pred_reuse_{b}"])
            cells.append(c)
    sums = {}
    for k, _, _, with_base in METRICS:
        use = [c for c in cells if with_base or c["config"] != "BASE"]
        sums[k] = {"cells": len(use)}
        for m in MODELS:
            errs = [abs(c[m][k] - c["obs"][k]) for c in use]
            sums[k][m] = {"sum_abs": sum(errs), "mean_abs": statistics.fmean(errs), "max_abs": max(errs)}
    ok = [sums[k]["full"]["sum_abs"] <= 0.5 * sums[k]["fix_iso"]["sum_abs"] for k in ("reuse", "calls")]
    verdict = "완료 기반 계산 필요" if all(ok) else "부분" if any(ok) else "구별되지 않음"
    sel = {}
    for n in ns:
        obs_cost = {cn: (1.0 if cn == "BASE" else next(c for c in cells if (c["n"], c["config"]) == (n, cn))["obs"]["cost"])
                    for cn in CFG}
        best = min(obs_cost, key=obs_cost.get)
        rec = pred["selection"][str(n)]["r0-4"]["fix_iso"]["recommended"]
        sel[n] = {"fix_iso_recommended": rec, "observed_lowest": best, "gap": obs_cost[rec] / obs_cost[best] - 1}
    out = {"prediction_file": str(PRED.relative_to(REPO)), "observation_file": str(OBS.relative_to(REPO)),
           "cells": cells, "sums": sums, "criteria": {"reuse": ok[0], "calls": ok[1]}, "verdict": verdict,
           "selection": sel}
    a.out_dir.mkdir(parents=True, exist_ok=True)
    (a.out_dir / "ctxgrow_compare.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")

    def f(x):
        return "—" if x is None else f"{x:.3f}"
    L = ["# CTXGROW — 완료 기반 재도착(`full`) 대 워크로드로 고정한 재도착(`fix_iso`): 관측과의 대조\n",
         "`experiments/npu/analysis/arrival_ablation_ctxgrow_compare.py`의 출력이다. 손으로 고치지 않는다. "
         "예측은 `PREDICTIONS_CTXGROW_FIX_ISO.json`(commit `3718566`, 관측값이 원격에 올라오기 전에 기록), "
         "관측은 `docs/research/gpu/G11R_CTXGROW_CELLS.csv`의 필수 묶음(plan r0–r4, GTASK30). "
         "예측은 prefill 비용 하한·상한 설정의 평균이다. 관측 비용 비는 직접 실행 시간(DIRECT) 쌍 비의 중앙값, "
         "예측 비용 비는 plan을 합산한 호출당 가격의 비다. 호출 수는 평가 구간 안에서 보낸 요청 수(turn 0 포함).\n",
         "## 1. 조건별\n",
         "| N | 구성 | 요청 재사용: 관측 / full / fix_iso | token 비율: 관측 / full / fix_iso | 비용 비: 관측 / full / fix_iso | 호출 수 비: 관측 / full / fix_iso |",
         "|---|---|---|---|---|---|"]
    for c in cells:
        L.append(f"| {c['n']} | {c['config']} | " + " | ".join(
            f"{f(c['obs'][k])} / {f(c['full'][k]) if c['obs'][k] is not None else '—'} / "
            f"{f(c['fix_iso'][k]) if c['obs'][k] is not None else '—'}" for k, _, _, _ in METRICS) + " |")
    L += ["", "## 2. 절대 오차\n", "| 지표 | 조건 수 | full: 합 (평균, 최대) | fix_iso: 합 (평균, 최대) | full 합 ≤ 0.5 × fix_iso 합 |",
          "|---|---|---|---|---|"]
    for k, _, name, _ in METRICS:
        s = sums[k]
        L.append(f"| {name} | {s['cells']} | " + " | ".join(
            f"{s[m]['sum_abs']:.3f} ({s[m]['mean_abs']:.3f}, {s[m]['max_abs']:.3f})" for m in MODELS)
            + f" | {'예' if s['full']['sum_abs'] <= 0.5 * s['fix_iso']['sum_abs'] else '아니오'} |")
    L += ["", f"판정(ARRIVAL_ABLATION_PLAN §8, 요청 재사용과 호출 수 비 기준): **{verdict}**\n",
          "## 3. 구성 선택\n", "| N | fix_iso 추천 | 관측 최저 비용 구성 | 격차 |", "|---|---|---|---|"]
    for n in ns:
        L.append(f"| {n} | {sel[n]['fix_iso_recommended']} | {sel[n]['observed_lowest']} | {sel[n]['gap']:.3f} |")
    L.append("")
    (a.out_dir / "CTXGROW_COMPARE.md").write_text("\n".join(L))
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
