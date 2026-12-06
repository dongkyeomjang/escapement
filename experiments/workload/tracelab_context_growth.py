#!/usr/bin/env python3
"""Per-turn context growth against tool wait in the public TraceLab release.

The steady-state workload of this repository draws the tool wait from TraceLab
but appends a fixed 8-token segment per turn (TASK75 decision D1: the summary
used then carried latencies only, so any segment law would have been made up).
The released trace itself records, for every LLM invocation ("round"), the full
prompt size and, for every tool call the round emitted, its wall latency and
result size. This script reads that release directly and reports how much the
prompt grows between two consecutive rounds of one session and how that growth
relates to the tool wait in between.

Unit of analysis -- a *tool re-arrival*: a pair of consecutive rounds
``(k, k+1)`` of one session where round ``k`` emitted at least one tool call,
none of them a human-in-the-loop tool (``continuum.workload.tools``), and round
``k+1`` opens with a tool result. For each pair:

* ``W``  tool wait [s]   = max(result_at) - min(emitted_at) over round k's tools
* ``G``  growth [token]  = input_tokens_total(k+1) - input_tokens_total(k)
* ``O``  output [token]  = output_tokens(k)
* ``S``  segment [token] = G - O   (what the tool results and anything else the
  client appended add; the manuscript workload fixes this at 8)
* ``L``  context [token] = input_tokens_total(k+1)

Pairs with ``G < 0`` (the client compacted or reset the context) are counted
and left out. Nothing is fitted. Standard library only; the trace file is read
as data and never executed.

    python3 -I experiments/workload/tracelab_context_growth.py \
        --trace tracelab/syfi_coding_trace.jsonl.gz \
        --json docs/research/tracelab/context_growth.json \
        --md docs/research/tracelab/CONTEXT_GROWTH.md \
        --segment-table docs/research/tracelab/segment_by_wait_band.json
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime
import gzip
import hashlib
import json
import math
from pathlib import Path
import statistics

# Kept in step with continuum.workload.tools.HUMAN_IN_THE_LOOP; copied so that
# this script runs isolated (-I) next to an untrusted download.
HUMAN_IN_THE_LOOP = frozenset({
    "AskUserQuestion", "ExitPlanMode", "request_user_input", "TaskOutput",
})

QS = (0.10, 0.25, 0.50, 0.75, 0.90, 0.95, 0.99)
WAIT_BANDS = ((0.0, 0.1), (0.1, 1.0), (1.0, 5.0), (5.0, 60.0), (60.0, math.inf))
TURN_BANDS = ((1, 5), (6, 20), (21, 50), (51, 200), (201, 10**9))
SEGMENT_CAPS = (64, 128, 256, 512, 1024, 2048)


def ts(s: str) -> float:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def quantile(sorted_xs: list[float], q: float) -> float:
    """Linear-interpolated quantile of an already sorted list."""
    if not sorted_xs:
        return math.nan
    pos = q * (len(sorted_xs) - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(sorted_xs) - 1)
    return sorted_xs[lo] + (sorted_xs[hi] - sorted_xs[lo]) * (pos - lo)


def describe(xs: list[float]) -> dict:
    s = sorted(xs)
    out = {"n": len(s), "mean": statistics.fmean(s) if s else math.nan}
    out.update({f"p{int(q * 100)}": quantile(s, q) for q in QS})
    return out


def ranks(xs: list[float]) -> list[float]:
    """Average ranks (ties share the mean rank)."""
    order = sorted(range(len(xs)), key=xs.__getitem__)
    r = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        mean_rank = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            r[order[k]] = mean_rank
        i = j + 1
    return r


def spearman(xs: list[float], ys: list[float]) -> float:
    if len(xs) < 3:
        return math.nan
    rx, ry = ranks(xs), ranks(ys)
    mx, my = statistics.fmean(rx), statistics.fmean(ry)
    sxy = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    sxx = sum((a - mx) ** 2 for a in rx)
    syy = sum((b - my) ** 2 for b in ry)
    return sxy / math.sqrt(sxx * syy) if sxx > 0 and syy > 0 else math.nan


def load(path: Path):
    sessions = defaultdict(list)
    counts = Counter()
    with gzip.open(path, "rt") as f:
        for line in f:
            r = json.loads(line)
            counts["rows"] += 1
            counts["tool_calls"] += len(r["tools"])
            sessions[r["session_id"]].append(r)
    counts["sessions"] = len(sessions)
    return sessions, counts


def pairs_of(sessions, counts):
    out = []
    for sid, rounds in sessions.items():
        rounds.sort(key=lambda r: r["round_index"])
        for a, b in zip(rounds, rounds[1:]):
            counts["consecutive_pairs"] += 1
            if b["round_index"] != a["round_index"] + 1:
                counts["skip_gap_in_round_index"] += 1
                continue
            if not a["tools"]:
                counts["skip_no_tool_in_round_k"] += 1
                continue
            if b["first_input_event_type"] != "tool_result":
                counts["skip_next_round_not_tool_result"] += 1
                continue
            if any(t["tool_name"] in HUMAN_IN_THE_LOOP for t in a["tools"]):
                counts["skip_human_in_the_loop"] += 1
                continue
            if a["input_tokens_total"] is None or b["input_tokens_total"] is None \
                    or a["output_tokens"] is None:
                counts["skip_missing_tokens"] += 1
                continue
            timed = [t for t in a["tools"] if t["emitted_at"] and t["result_at"]]
            if len(timed) != len(a["tools"]):
                counts["skip_missing_tool_time"] += 1
                continue
            g = b["input_tokens_total"] - a["input_tokens_total"]
            if g < 0:
                counts["skip_context_shrank"] += 1
                continue
            w = max(ts(t["result_at"]) for t in timed) - min(ts(t["emitted_at"]) for t in timed)
            if w < 0:
                counts["skip_negative_wait"] += 1
                continue
            counts["tool_rearrivals"] += 1
            out.append({
                "provider": a["provider"], "user": a["user"], "turn": b["round_index"],
                "W": w, "G": g, "O": a["output_tokens"], "S": g - a["output_tokens"],
                "L": b["input_tokens_total"], "n_tools": len(a["tools"]),
                "tool": a["tools"][0]["tool_name"] if len(a["tools"]) == 1 else None,
                "result_chars": sum(t["result_chars"] or 0 for t in a["tools"]),
            })
    return out


def analyse(pairs, counts, cap_s: float) -> dict:
    res = {"counts": dict(counts)}
    res["marginal"] = {k: describe([p[k] for p in pairs]) for k in ("W", "G", "O", "S", "L")}
    res["segment_negative_share"] = sum(p["S"] < 0 for p in pairs) / len(pairs)
    res["wait_over_cap_share"] = {"cap_s": cap_s,
                                  "share": sum(p["W"] > cap_s for p in pairs) / len(pairs)}

    def rho(sub):
        return {"n": len(sub),
                "W_G": spearman([p["W"] for p in sub], [p["G"] for p in sub]),
                "W_S": spearman([p["W"] for p in sub], [p["S"] for p in sub]),
                "W_O": spearman([p["W"] for p in sub], [p["O"] for p in sub]),
                "chars_S": spearman([p["result_chars"] for p in sub], [p["S"] for p in sub])}

    res["spearman"] = {"all": rho(pairs)}
    for prov in sorted({p["provider"] for p in pairs}):
        res["spearman"][prov] = rho([p for p in pairs if p["provider"] == prov])
    by_user = defaultdict(list)
    for p in pairs:
        by_user[p["user"]].append(p)
    per_user = sorted(spearman([p["W"] for p in v], [p["S"] for p in v])
                      for v in by_user.values() if len(v) >= 200)
    res["spearman_W_S_per_user"] = {
        "users_with_200_pairs": len(per_user),
        "min": per_user[0], "p25": quantile(per_user, 0.25), "median": quantile(per_user, 0.5),
        "p75": quantile(per_user, 0.75), "max": per_user[-1],
        "positive": sum(r > 0 for r in per_user),
    }

    res["by_wait_band"] = []
    for lo, hi in WAIT_BANDS:
        sub = [p for p in pairs if lo <= p["W"] < hi]
        res["by_wait_band"].append({
            "wait_s": [lo, None if math.isinf(hi) else hi], "share": len(sub) / len(pairs),
            "G": describe([p["G"] for p in sub]), "S": describe([p["S"] for p in sub]),
            "O": describe([p["O"] for p in sub])})

    res["by_turn_band"] = []
    for lo, hi in TURN_BANDS:
        sub = [p for p in pairs if lo <= p["turn"] <= hi]
        if sub:
            res["by_turn_band"].append({
                "turn": [lo, None if hi >= 10**9 else hi], "share": len(sub) / len(pairs),
                "G": describe([p["G"] for p in sub]), "L": describe([p["L"] for p in sub]),
                "W": describe([p["W"] for p in sub])})

    single = defaultdict(list)
    for p in pairs:
        if p["tool"]:
            single[p["tool"]].append(p)
    res["by_tool_single_call"] = [
        {"tool": name, "n": len(v), "share": len(v) / len(pairs),
         "W_p50": quantile(sorted(p["W"] for p in v), 0.5),
         "W_p90": quantile(sorted(p["W"] for p in v), 0.9),
         "S_p50": quantile(sorted(p["S"] for p in v), 0.5),
         "S_p90": quantile(sorted(p["S"] for p in v), 0.9)}
        for name, v in sorted(single.items(), key=lambda kv: -len(kv[1]))[:12]]

    seg = [max(p["S"], 0) for p in pairs]
    res["segment_cap"] = [
        {"cap": c, "share_at_or_below": sum(s <= c for s in seg) / len(seg),
         "token_mass_kept": sum(min(s, c) for s in seg) / sum(seg)}
        for c in SEGMENT_CAPS]
    return res


def segment_table(pairs, meta: dict) -> dict:
    """Empirical inverse CDF of ``S`` within each tool-wait band, on a 1 % grid.

    This is what a workload generator needs to draw a per-turn segment given
    the tool wait it has already drawn, without access to the trace itself.
    Values are raw (not clamped); the generator states its own floor and cap.
    """
    grid = [i / 100 for i in range(101)]
    bands = []
    for lo, hi in WAIT_BANDS:
        s = sorted(p["S"] for p in pairs if lo <= p["W"] < hi)
        bands.append({"wait_lo_s": lo, "wait_hi_s": None if math.isinf(hi) else hi, "n": len(s),
                      "segment_tokens_at_percentile": [round(quantile(s, q), 1) for q in grid]})
    s = sorted(p["S"] for p in pairs)
    return {"source": meta, "unit": "token", "percentile_grid": "0..100 step 1",
            "definition": "S = input_tokens_total(k+1) - input_tokens_total(k) - output_tokens(k); "
                          "W = max(result_at) - min(emitted_at) over the tools of round k",
            "bands": bands,
            "all": {"n": len(s), "segment_tokens_at_percentile": [round(quantile(s, q), 1) for q in grid]}}


def fmt(x: float, nd: int = 0) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "—"
    return f"{x:,.{nd}f}"


def to_markdown(res: dict, meta: dict) -> str:
    c = res["counts"]
    m = res["marginal"]
    L = []
    L.append("# TraceLab v0.0.2 — 턴별 문맥 증가량과 도구 대기 시간\n")
    L.append("`experiments/workload/tracelab_context_growth.py`의 출력이다. 손으로 고치지 않는다.\n")
    L.append("## 입력\n")
    L.append("| 항목 | 값 |\n|---|---|")
    L.append(f"| 파일 | `{meta['trace']}` |")
    L.append(f"| SHA256 | `{meta['sha256']}` |")
    L.append(f"| 행(LLM 호출) / 세션 / 도구 호출 | {c['rows']:,} / {c['sessions']:,} / {c['tool_calls']:,} |")
    L.append(f"| 연속 호출 쌍 | {c['consecutive_pairs']:,} |")
    L.append(f"| **분석 대상: 도구 재도착 쌍** | **{c['tool_rearrivals']:,}** |")
    for k in sorted(k for k in c if k.startswith("skip_")):
        L.append(f"| 제외: `{k[5:]}` | {c[k]:,} |")
    L.append("")
    L.append("정의: 한 세션의 연속한 두 호출 `(k, k+1)`에서 `W` = 호출 k가 낸 도구들의 "
             "`max(result_at) − min(emitted_at)` [s], `G` = `input_tokens_total(k+1) − "
             "input_tokens_total(k)` [token], `O` = `output_tokens(k)`, `S = G − O`(도구 결과 등 "
             "client가 덧붙인 양), `L` = `input_tokens_total(k+1)`.\n")
    L.append("## 1. 주변 분포\n")
    L.append("| 양 | 평균 | p10 | p25 | p50 | p75 | p90 | p95 | p99 |\n|---|---|---|---|---|---|---|---|---|")
    for k, name, nd in (("W", "W 도구 대기 [s]", 3), ("G", "G 문맥 증가 [token]", 0),
                        ("O", "O 직전 출력 [token]", 0), ("S", "S 덧붙인 양 [token]", 0),
                        ("L", "L 재도착 문맥 길이 [token]", 0)):
        d = m[k]
        L.append(f"| {name} | {fmt(d['mean'], nd)} | " + " | ".join(
            fmt(d[f'p{int(q * 100)}'], nd) for q in QS) + " |")
    L.append("")
    L.append(f"`S < 0`인 쌍의 비율 {res['segment_negative_share']:.4f}(출력 token 집계와 다음 "
             f"prompt 집계의 차). 도구 대기가 {res['wait_over_cap_share']['cap_s']:.0f} s를 넘는 "
             f"쌍의 비율 {res['wait_over_cap_share']['share']:.4f}.\n")
    L.append("## 2. 도구 대기와 문맥 증가의 관계 (Spearman ρ)\n")
    L.append("| 모집단 | 쌍 수 | ρ(W, G) | ρ(W, S) | ρ(W, O) | ρ(result_chars, S) |\n|---|---|---|---|---|---|")
    for k, v in res["spearman"].items():
        L.append(f"| {k} | {v['n']:,} | {v['W_G']:.3f} | {v['W_S']:.3f} | {v['W_O']:.3f} | {v['chars_S']:.3f} |")
    u = res["spearman_W_S_per_user"]
    L.append("")
    L.append(f"사용자별 ρ(W, S)(쌍 200개 이상인 {u['users_with_200_pairs']}명): 최소 {u['min']:.3f}, "
             f"p25 {u['p25']:.3f}, 중앙 {u['median']:.3f}, p75 {u['p75']:.3f}, 최대 {u['max']:.3f}; "
             f"양수 {u['positive']}명.\n")
    L.append("## 3. 도구 대기 구간별 문맥 증가\n")
    L.append("| W 구간 [s] | 비율 | S p25 | S p50 | S p75 | S p90 | G p50 | G p90 | O p50 |\n|---|---|---|---|---|---|---|---|---|")
    for b in res["by_wait_band"]:
        lo, hi = b["wait_s"]
        name = f"{lo:g}–{hi:g}" if hi is not None else f"≥ {lo:g}"
        L.append(f"| {name} | {b['share']:.3f} | {fmt(b['S']['p25'])} | {fmt(b['S']['p50'])} | "
                 f"{fmt(b['S']['p75'])} | {fmt(b['S']['p90'])} | {fmt(b['G']['p50'])} | "
                 f"{fmt(b['G']['p90'])} | {fmt(b['O']['p50'])} |")
    L.append("")
    L.append("## 4. 세션 내 위치별\n")
    L.append("| 호출 번호 | 비율 | G p50 | G p90 | L p50 | L p90 | W p50 |\n|---|---|---|---|---|---|---|")
    for b in res["by_turn_band"]:
        lo, hi = b["turn"]
        name = f"{lo}–{hi}" if hi is not None else f"≥ {lo}"
        L.append(f"| {name} | {b['share']:.3f} | {fmt(b['G']['p50'])} | {fmt(b['G']['p90'])} | "
                 f"{fmt(b['L']['p50'])} | {fmt(b['L']['p90'])} | {fmt(b['W']['p50'], 3)} |")
    L.append("")
    L.append("## 5. 도구별 (도구 호출이 하나인 쌍)\n")
    L.append("| 도구 | 쌍 수 | 비율 | W p50 [s] | W p90 [s] | S p50 | S p90 |\n|---|---|---|---|---|---|---|")
    for t in res["by_tool_single_call"]:
        L.append(f"| `{t['tool']}` | {t['n']:,} | {t['share']:.3f} | {t['W_p50']:.3f} | "
                 f"{t['W_p90']:.3f} | {fmt(t['S_p50'])} | {fmt(t['S_p90'])} |")
    L.append("")
    L.append("## 6. 덧붙인 양에 상한을 둘 때\n")
    L.append("| 상한 [token] | 상한 이하인 쌍의 비율 | 보존되는 token 질량 |\n|---|---|---|")
    for s in res["segment_cap"]:
        L.append(f"| {s['cap']:,} | {s['share_at_or_below']:.3f} | {s['token_mass_kept']:.3f} |")
    L.append("")
    return "\n".join(L)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--trace", type=Path, required=True)
    ap.add_argument("--json", type=Path, required=True)
    ap.add_argument("--md", type=Path, required=True)
    ap.add_argument("--segment-table", type=Path,
                    help="write the per-wait-band inverse CDF of S here")
    ap.add_argument("--wait-cap-s", type=float, default=60.0,
                    help="cap used by the steady-state workload, reported as a share only")
    args = ap.parse_args()

    h = hashlib.sha256()
    with open(args.trace, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    sessions, counts = load(args.trace)
    pairs = pairs_of(sessions, counts)
    res = analyse(pairs, counts, args.wait_cap_s)
    meta = {"trace": str(args.trace), "sha256": h.hexdigest()}
    res["meta"] = meta
    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(res, indent=1, sort_keys=True) + "\n")
    args.md.write_text(to_markdown(res, meta))
    if args.segment_table:
        args.segment_table.write_text(json.dumps(segment_table(pairs, meta), indent=1) + "\n")
    print(json.dumps({"tool_rearrivals": counts["tool_rearrivals"],
                      "S_p50": res["marginal"]["S"]["p50"],
                      "rho_W_S": res["spearman"]["all"]["W_S"]}))


if __name__ == "__main__":
    main()
