#!/usr/bin/env python3
"""Markdown tables for G11R_B_REAGG.md from reagg_b.py's JSON (post_hoc).

usage: tables_b.py <reagg_b.json>
"""

from __future__ import annotations

import json
import sys


def f(x, d=3, sign=False):
    if x is None:
        return "—"
    return f"{x:+.{d}f}" if sign else f"{x:.{d}f}"


def cname(r):
    return f"{r['set']} N{r['N']}" + ("" if r["tool"] == "-" else f" {r['tool'].split('_')[0]}") + f" {r['config']}"


def main() -> int:
    J = json.loads(open(sys.argv[1]).read())
    print("### T1 cell별 요청·token 단위 (관측 대 주 예측기, 오차 = 예측 − 관측, lo / hi)\n")
    print("| cell | 주 예측기 | 요청 관측 | 요청 예측 lo / hi | 요청 오차 lo / hi | token 관측 | token 예측 lo / hi | token 오차 lo / hi |")
    print("|---|---|---|---|---|---|---|---|")
    for r in J["cells"]:
        print(f"| {cname(r)} | {r['primary']} | {f(r['obs_reuse_rate'])} ({r['obs_hits']:,}/{r['obs_n']:,}) | "
              f"{f(r['pred_reuse_lo'])} / {f(r['pred_reuse_hi'])} | {f(r['err_reuse_lo'],3,1)} / {f(r['err_reuse_hi'],3,1)} | "
              f"{f(r['obs_token_ratio'])} | {f(r['pred_token_lo'])} / {f(r['pred_token_hi'])} | "
              f"{f(r['err_token_lo'],3,1)} / {f(r['err_token_hi'],3,1)} |")
    print("\n### T1b GTASK11 보조: sim LRU (오차 lo / hi)\n")
    print("| cell | 요청 예측 lo / hi | 요청 오차 lo / hi | token 예측 lo / hi | token 오차 lo / hi |")
    print("|---|---|---|---|---|")
    for r in J["cells"]:
        if r["set"] != "GTASK11":
            continue
        print(f"| {cname(r)} | {f(r['sim_lru_reuse_lo'])} / {f(r['sim_lru_reuse_hi'])} | "
              f"{f(r['sim_lru_err_reuse_lo'],3,1)} / {f(r['sim_lru_err_reuse_hi'],3,1)} | "
              f"{f(r['sim_lru_token_lo'])} / {f(r['sim_lru_token_hi'])} | "
              f"{f(r['sim_lru_err_token_lo'],3,1)} / {f(r['sim_lru_err_token_hi'],3,1)} |")
    print("\n### T3 요청 단위 오차 대 token 단위 오차 (lo·hi 평균, 주 예측기)\n")
    print("| cell | 요청 오차 | token 오차 | token − 요청 | \\|token\\| > \\|요청\\| |")
    print("|---|---|---|---|---|")
    for r in J["cells"]:
        er = (r["err_reuse_lo"] + r["err_reuse_hi"]) / 2
        et = (r["err_token_lo"] + r["err_token_hi"]) / 2
        print(f"| {cname(r)} | {f(er,3,1)} | {f(et,3,1)} | {f(et-er,3,1)} | {'예' if abs(et) > abs(er) else '아니오'} |")

    print("\n### T2 turn 번호별 (주 예측기, lo / hi 평균 예측; 관측·예측 모두 cell 내 replicate 합산)\n")
    sets = []
    for r in J["turns"]:
        if r["predictor_role"] != "primary":
            continue
        k = (r["set"], r["N"], r["tool"], r["config"])
        if k not in sets:
            sets.append(k)
    print("| cell | turn | 관측 n | 관측 평균 문맥 | 예측 평균 문맥 | 요청 관측 | 요청 예측 | 요청 오차 | token 관측 | token 예측 | token 오차 |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for k in sets:
        for r in J["turns"]:
            if (r["set"], r["N"], r["tool"], r["config"]) != k or r["predictor_role"] != "primary":
                continue
            m = lambda a, b: None if a is None or b is None else (a + b) / 2  # noqa: E731
            pr = m(r["pred_reuse_lo"], r["pred_reuse_hi"])
            pt = m(r["pred_token_lo"], r["pred_token_hi"])
            pc = m(r["pred_mean_prompt_lo"], r["pred_mean_prompt_hi"])
            print(f"| {cname(r)} | {r['turn']} | {r['obs_n']} | {f(r['obs_mean_prompt'],0)} | {f(pc,0)} | "
                  f"{f(r['obs_reuse_rate'])} | {f(pr)} | {f(m(r['err_reuse_lo'], r['err_reuse_hi']),3,1)} | "
                  f"{f(r['obs_token_ratio'])} | {f(pt)} | {f(m(r['err_token_lo'], r['err_token_hi']),3,1)} |")
    print("\n### T2s turn별 오차의 요약 (주 예측기, lo·hi 평균 예측; r = turn 1–7의 관측 평균 문맥과 오차의 Pearson 상관, 7점)\n")
    print("| cell | 평균 문맥 turn 1 → 7 | 요청 오차 turn 1–3 / 5–7 평균 | 요청 r | 요청 기울기 (/1k token) | token 오차 turn 1–3 / 5–7 평균 | token r | token 기울기 (/1k token) | turn별 요청 관측의 이항 SE 범위 |")
    print("|---|---|---|---|---|---|---|---|---|")
    for k in sets:
        rows = [r for r in J["turns"] if (r["set"], r["N"], r["tool"], r["config"]) == k
                and r["predictor_role"] == "primary" and 1 <= r["turn"] <= 7]
        x = [r["obs_mean_prompt"] for r in rows]
        er = [(r["err_reuse_lo"] + r["err_reuse_hi"]) / 2 for r in rows]
        et = [(r["err_token_lo"] + r["err_token_hi"]) / 2 for r in rows]
        se = [(r["obs_reuse_rate"] * (1 - r["obs_reuse_rate"]) / r["obs_n"]) ** 0.5 for r in rows]

        def pear(a, b):
            ma, mb = sum(a) / len(a), sum(b) / len(b)
            sab = sum((u - ma) * (v - mb) for u, v in zip(a, b))
            saa = sum((u - ma) ** 2 for u in a)
            sbb = sum((v - mb) ** 2 for v in b)
            return sab / (saa * sbb) ** 0.5 if saa and sbb else None

        def slope(a, b):
            ma, mb = sum(a) / len(a), sum(b) / len(b)
            return 1000 * sum((u - ma) * (v - mb) for u, v in zip(a, b)) / sum((u - ma) ** 2 for u in a)
        lo3 = lambda e: sum(e[:3]) / 3  # noqa: E731
        hi3 = lambda e: sum(e[-3:]) / 3  # noqa: E731
        print(f"| {cname(rows[0])} | {f(x[0],0)} → {f(x[-1],0)} | {f(lo3(er),3,1)} / {f(hi3(er),3,1)} | {f(pear(x, er),2,1)} | "
              f"{f(slope(x, er),4,1)} | {f(lo3(et),3,1)} / {f(hi3(et),3,1)} | {f(pear(x, et),2,1)} | {f(slope(x, et),4,1)} | "
              f"{f(min(se),3)}–{f(max(se),3)} |")
    print("\n### T4 GTASK25 SHORT 대 LONG, turn별 (lo / hi 평균 예측의 오차)\n")
    print("| 구성 | turn | 평균 문맥 SHORT / LONG | 요청 관측 S / L | 요청 오차 S / L | token 관측 S / L | token 오차 S / L |")
    print("|---|---|---|---|---|---|---|")
    T = [r for r in J["turns"] if r["set"] == "GTASK25"]
    for c in ("GPU_LONG_BASE", "GPU_LONG_KV"):
        for t in range(1, 8):
            s = next((r for r in T if r["config"] == c and r["turn"] == t and r["tool"] == "SHORT_TOOL"), None)
            l_ = next((r for r in T if r["config"] == c and r["turn"] == t and r["tool"] == "LONG_TOOL"), None)
            if s is None and l_ is None:
                continue
            m = lambda r, a: None if r is None or r[a + "_lo"] is None else (r[a + "_lo"] + r[a + "_hi"]) / 2  # noqa: E731
            g = lambda r, a: None if r is None else r[a]  # noqa: E731
            print(f"| {c} | {t} | {f(g(s,'obs_mean_prompt'),0)} / {f(g(l_,'obs_mean_prompt'),0)} | "
                  f"{f(g(s,'obs_reuse_rate'))} / {f(g(l_,'obs_reuse_rate'))} | "
                  f"{f(m(s,'err_reuse'),3,1)} / {f(m(l_,'err_reuse'),3,1)} | "
                  f"{f(g(s,'obs_token_ratio'))} / {f(g(l_,'obs_token_ratio'))} | "
                  f"{f(m(s,'err_token'),3,1)} / {f(m(l_,'err_token'),3,1)} |")
    print("\n### T5 평가 구간 호출 수 (turn 0 포함, 관측 대 주 예측기)\n")
    print("| 묶음 | 조건 | rep | 관측 BASE 합 (범위) | 관측 KV 합 (범위) | 관측 비 KV/BASE 합산 | 관측 비 중앙 (범위) | 예측 BASE 합 lo / hi | 예측 KV 합 lo / hi | 예측 비 합산 lo / hi | 비 오차 lo / hi |")
    print("|---|---|---|---|---|---|---|---|---|---|---|")
    for d in J["call_summary"]:
        cond = f"N{d['N']}" + ("" if d["tool"] == "-" else f" {d['tool']}")
        print(f"| {d['set']} | {cond} | {d['replicates']} | {d['obs_base_sum']:,} ({d['obs_base_min']}–{d['obs_base_max']}) | "
              f"{d['obs_kv_sum']:,} ({d['obs_kv_min']}–{d['obs_kv_max']}) | {f(d['obs_ratio_pooled'],4)} | "
              f"{f(d['obs_ratio_median'],4)} ({f(d['obs_ratio_min'],3)}–{f(d['obs_ratio_max'],3)}) | "
              f"{d['pred_base_sum_lo']:,} / {d['pred_base_sum_hi']:,} | {d['pred_kv_sum_lo']:,} / {d['pred_kv_sum_hi']:,} | "
              f"{f(d['pred_ratio_pooled_lo'],4)} / {f(d['pred_ratio_pooled_hi'],4)} | "
              f"{f(d['err_ratio_pooled_lo'],4,1)} / {f(d['err_ratio_pooled_hi'],4,1)} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
