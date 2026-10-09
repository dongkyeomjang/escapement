"""G-11 A: quantisation-aware validity checks for the [GEXEC] exec-timing channel.

The instrumentation (escapement_exec.patch, GTASK23) is unchanged. Only the
checks are corrected. Each [GEXEC] value is a float32 returned by
``cudaEventElapsedTime`` and then printed with ``%.4f``:

  s    = elapsed(ref, e0)  -- ref = first event of the process (grows without bound)
  prep = elapsed(e0, e1)
  run  = elapsed(e1, e2)

DIRECT_EXEC(step) = prep + run, as in G-10 (the duration is never rebuilt from
``s``: a float32 value converted to float64 does not get its precision back).

Overlap check for adjacent window steps (prev, cur):
  end_prev = s_prev + prep_prev + run_prev
  gap      = end_prev - s_cur              (> 0 means the printed intervals overlap)
  tau      = 0.01 + 0.5*(ulp32(s_prev) + ulp32(s_cur) + ulp32(prep_prev) + ulp32(run_prev))
  violation  <=>  gap > tau
0.01 ms is the G-10 allowance for the event timer (about 0.5 us per elapsed
value) and the 4-decimal print; the half-ulps bound the float32 rounding of the
two start times and the two durations of the previous step.

Range check: sum(DIRECT) over the window steps <= device range of those steps
  range = (s_last + prep_last + run_last) - s_first
  slack = 0.01 + 0.5*(ulp32(s_first) + ulp32(s_last) + ulp32(prep_last) + ulp32(run_last))
          + sum_steps [0.5*(ulp32(prep) + ulp32(run)) + PER_STEP]
  PER_STEP = 2 * 0.0005 (timer, two elapsed values) + 2 * 0.00005 (print)
  violation <=> sum - range > slack

Join checks ([GSTEP] t <-> [GEXEC] t, one to one): duplicate GEXEC t or seq,
duplicate GSTEP t, a window step with no GEXEC (missing), seq not increasing
with log order (reversed), non-finite values (rejected before any tolerance),
prep < 0 or run <= 0 (nonpositive). Each is counted separately. Missing
records are never filled from the price function.
"""

from __future__ import annotations

import math
from pathlib import Path
import re
import sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "g10"))
sys.path.insert(0, str(HERE.parent / "obs"))

import exec_measure as X  # noqa: E402  (window_steps, unchanged G-10 step selection)
from parse_obs import parse  # noqa: E402

_EX = re.compile(r"\[GEXEC\] seq=(\S+) t=(\S+) s=(\S+) prep=(\S+) run=(\S+)")
TAU0 = 0.01
PER_STEP = 2 * 0.0005 + 2 * 0.00005


def ulp32(x: float) -> float:
    return float(np.spacing(np.float32(abs(x))))


def tau(prev: dict, cur: dict) -> float:
    return TAU0 + 0.5 * (ulp32(prev["s"]) + ulp32(cur["s"]) + ulp32(prev["prep"]) + ulp32(prev["run"]))


def parse_gexec(lines) -> tuple[list[dict], dict]:
    """All [GEXEC] records in log order, plus parse-level errors. Never overwrites."""
    recs, err = [], {"nonfinite": 0, "dup_t": 0, "dup_seq": 0, "seq_reversed": 0, "unparsed": 0}
    seen_t, seen_seq, last_seq = set(), set(), None
    for raw in lines:
        if "[GEXEC]" not in raw:
            continue
        m = _EX.search(raw)
        if not m:
            err["unparsed"] += 1
            continue
        seq_s, t, s, prep, run = m.groups()
        try:
            seq = int(seq_s)
            vals = [float(s), float(prep), float(run)]
        except ValueError:
            err["unparsed"] += 1
            continue
        if not all(math.isfinite(v) for v in vals):
            err["nonfinite"] += 1
            continue
        tk = X._tkey(t)
        if tk in seen_t:
            err["dup_t"] += 1
        if seq in seen_seq:
            err["dup_seq"] += 1
        if last_seq is not None and seq <= last_seq:
            err["seq_reversed"] += 1
        seen_t.add(tk)
        seen_seq.add(seq)
        last_seq = seq
        recs.append({"seq": seq, "t": tk, "s": vals[0], "prep": vals[1], "run": vals[2]})
    return recs, err


def check_steps(step_ts: list[str], recs: list[dict], err0: dict, gstep_dup_t: int = 0) -> dict:
    """Checks over an ordered list of window-step join keys."""
    by_t: dict[str, list[dict]] = {}
    for r in recs:
        by_t.setdefault(r["t"], []).append(r)
    err = dict(err0)
    err.update({"gstep_dup_t": gstep_dup_t, "missing": 0, "ambiguous": 0, "nonpositive": 0,
                "window_seq_reversed": 0})
    over = {"strict_0p01": 0, "posthoc_f32": 0, "tau": 0}
    max_gap, max_gap_over_tau = -math.inf, -math.inf
    direct = prep_sum = run_sum = 0.0
    slack = 0.0
    used, prev, first, last = [], None, None, None
    for tk in step_ts:
        c = by_t.get(tk)
        if not c:
            err["missing"] += 1
            prev = None
            continue
        if len(c) > 1:
            err["ambiguous"] += 1      # duplicate t: do not pick one silently
            prev = None
            continue
        x = c[0]
        if x["prep"] < 0 or x["run"] <= 0:
            err["nonpositive"] += 1
        if prev is not None:
            if x["seq"] <= prev["seq"]:
                err["window_seq_reversed"] += 1
            gap = prev["s"] + prev["prep"] + prev["run"] - x["s"]
            t_ = tau(prev, x)
            if x["s"] < prev["s"] + prev["prep"] + prev["run"] - TAU0:   # G-10 comparison
                over["strict_0p01"] += 1
            if gap > TAU0 + ulp32(x["s"]):                                 # G-10 post-hoc rule
                over["posthoc_f32"] += 1
            if gap > t_:
                over["tau"] += 1
            max_gap = max(max_gap, gap)
            max_gap_over_tau = max(max_gap_over_tau, gap / t_)
        direct += x["prep"] + x["run"]
        prep_sum += x["prep"]
        run_sum += x["run"]
        slack += 0.5 * (ulp32(x["prep"]) + ulp32(x["run"])) + PER_STEP
        first = first or x
        last = x
        prev = x
        used.append(x)
    rng = None
    range_ok = None
    if first is not None:
        rng = last["s"] + last["prep"] + last["run"] - first["s"]
        slack += TAU0 + 0.5 * (ulp32(first["s"]) + ulp32(last["s"]) + ulp32(last["prep"]) + ulp32(last["run"]))
        range_ok = (direct - rng) <= slack
    join_ok = all(err[k] == 0 for k in ("nonfinite", "dup_t", "dup_seq", "seq_reversed", "unparsed",
                                         "gstep_dup_t", "missing", "ambiguous", "window_seq_reversed"))
    valid = join_ok and err["nonpositive"] == 0 and over["tau"] == 0 and bool(range_ok)
    return {"steps": len(step_ts), "joined": len(used), "errors": err, "overlaps": over,
            "max_gap_ms": None if max_gap == -math.inf else max_gap,
            "max_gap_over_tau": None if max_gap_over_tau == -math.inf else max_gap_over_tau,
            "direct_sum_ms": direct, "prep_sum_ms": prep_sum, "run_sum_ms": run_sum,
            "device_range_ms": rng, "range_slack_ms": slack, "range_ok": range_ok,
            "join_ok": join_ok, "direct_valid": valid,
            "max_s_ms": max((x["s"] for x in used), default=None)}


def check_run(run: Path) -> dict:
    """G-11 checks over one multi-turn lifecycle's window steps (G-10 selection)."""
    steps, n, _ = X.window_steps(run)
    lines = (run / "server.log").read_text(errors="replace").splitlines()
    recs, err0 = parse_gexec(lines)
    gs = [X._tkey(e["t"]) for e in parse(run / "server.log") if e["kind"] == "STEP"]
    dup = len(gs) - len(set(gs))
    out = check_steps([X._tkey(e["t"]) for e, _, _ in steps], recs, err0, dup)
    out["eval_requests"] = n
    return out
