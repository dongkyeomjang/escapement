#!/usr/bin/env python3
"""G-11 A synthetic fixtures for exec_check (run: python test_exec_check.py).

Each fixture builds [GEXEC] lines the way the patch prints them: the true
device times are float64, every reported value is rounded to float32 (as
cudaEventElapsedTime returns it) and then printed with %.4f.
"""

from __future__ import annotations

from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import exec_check as E  # noqa: E402


def f32(x: float) -> float:
    return float(np.float32(x))


def make(steps, start_s, seed=0, gap_after=None, bad=None):
    """steps: list of (prep, run) true ms. Contiguous on the stream unless
    gap_after = {i: delta} moves step i+1's start by -delta (true overlap)."""
    rng = np.random.default_rng(seed)
    s, lines, keys = start_s, [], []
    for i, (p, r) in enumerate(steps):
        t = f"{1000.0 + i * 0.02:.6f}"
        keys.append(t)
        sp, pp, rr = f32(s), f32(p), f32(r)
        lines.append(f"[GEXEC] seq={i} t={t} s={sp:.4f} prep={pp:.4f} run={rr:.4f}")
        s = s + p + r + float(rng.uniform(0, 0.002))       # 0-2 us host gap
        if gap_after and i in gap_after:
            s -= gap_after[i]
    if bad:
        lines = bad(lines)
    return lines, keys


def run(lines, keys):
    recs, err = E.parse_gexec(lines)
    return E.check_steps(keys, recs, err)


def main() -> int:
    rng = np.random.default_rng(1)
    decode = [(f32(rng.uniform(0.015, 0.03)), f32(rng.uniform(13, 20))) for _ in range(4000)]
    cases = []

    # 1. below 2^17 ms: quantisation small, no violation under any rule
    r = run(*make(decode, 50_000.0))
    cases.append(("pre_2^17", r["overlaps"]["tau"] == 0 and r["direct_valid"]))
    # 2. crossing 2^17 ms (4,000 steps of ~16 ms from 100 s to ~165 s)
    r = run(*make(decode, 100_000.0))
    cases.append(("cross_2^17_tau_ok", r["overlaps"]["tau"] == 0 and r["direct_valid"]))
    cases.append(("cross_2^17_strict_flags", r["overlaps"]["strict_0p01"] > 0))
    # 3. 2^18 region (spacing 0.03125 ms): old post-hoc rule may flag, tau must not
    r3 = run(*make(decode, 270_000.0))
    cases.append(("2^18_tau_ok", r3["overlaps"]["tau"] == 0 and r3["direct_valid"]))
    # 4. very short prep/run (sub-us) in the 2^17 region
    tiny = [(f32(0.0004), f32(0.0009))] * 50 + decode[:200]
    r = run(*make(tiny, 140_000.0))
    cases.append(("tiny_durations_ok", r["overlaps"]["tau"] == 0 and r["errors"]["nonpositive"] == 0))
    # 5. rounding boundary: start exactly at 131,072 ms
    r = run(*make(decode[:500], 131_072.0 - 2_000.0))
    cases.append(("boundary_131072_ok", r["overlaps"]["tau"] == 0))
    # 6. a true overlap of 0.08 ms (> tau ~0.026 at 2^17) is detected
    r = run(*make(decode[:500], 130_000.0, gap_after={300: 0.08}))
    cases.append(("true_overlap_detected", r["overlaps"]["tau"] == 1 and not r["direct_valid"]))
    # 7. true overlap 0.08 ms at 50 s also detected
    r = run(*make(decode[:500], 50_000.0, gap_after={100: 0.08}))
    cases.append(("true_overlap_low_s", r["overlaps"]["tau"] == 1))
    # 8. duplicate t (second line overwrites in a dict parser) -> ambiguous + dup_t
    def dup_t(lines):
        x = lines[10].replace("seq=10", "seq=9999")
        return lines[:11] + [x] + lines[11:]
    r = run(*make(decode[:100], 140_000.0, bad=dup_t))
    cases.append(("dup_t_flagged", r["errors"]["dup_t"] == 1 and r["errors"]["ambiguous"] == 1 and not r["join_ok"]))
    # 9. duplicate seq
    def dup_seq(lines):
        return lines[:20] + [lines[20].replace("seq=20", "seq=19")] + lines[21:]
    r = run(*make(decode[:100], 140_000.0, bad=dup_seq))
    cases.append(("dup_seq_flagged", r["errors"]["dup_seq"] == 1 and not r["join_ok"]))
    # 10. missing record
    def drop(lines):
        return lines[:30] + lines[31:]
    r = run(*make(decode[:100], 140_000.0, bad=drop))
    cases.append(("missing_flagged", r["errors"]["missing"] == 1 and not r["join_ok"]))
    # 11. reversed order (two lines swapped)
    def swap(lines):
        l = list(lines)
        l[40], l[41] = l[41], l[40]
        return l
    r = run(*make(decode[:100], 140_000.0, bad=swap))
    cases.append(("reversed_flagged", r["errors"]["seq_reversed"] >= 1 and not r["join_ok"]))
    # 12. non-positive run and NaN rejected
    def nonpos(lines):
        l = list(lines)
        l[50] = l[50].split(" run=")[0] + " run=0.0000"
        l[60] = l[60].split(" run=")[0] + " run=nan"
        return l
    r = run(*make(decode[:100], 140_000.0, bad=nonpos))
    cases.append(("nonpositive_nan_flagged", r["errors"]["nonpositive"] == 1 and r["errors"]["nonfinite"] == 1
                  and not r["direct_valid"]))
    # 13. range check: inflated durations (sum > range by 5 ms) detected
    def inflate(lines):
        l = list(lines)
        p = l[70].split(" run=")
        l[70] = p[0] + f" run={float(p[1]) + 5.0:.4f}"
        return l
    r = run(*make(decode[:500], 140_000.0, bad=inflate))
    cases.append(("range_inflation_detected", r["range_ok"] is False or r["overlaps"]["tau"] >= 1))

    ok = True
    for name, passed in cases:
        print(f"{'PASS' if passed else 'FAIL'} {name}")
        ok &= passed
    print("ALL PASS" if ok else "SOME FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
