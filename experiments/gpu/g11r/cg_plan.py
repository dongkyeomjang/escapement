"""G-11(12/05) CTXGROW plan generator (directive THESIS_REVISION_GPU_DIRECTIVE.md §3.1).

Same law as GTASK09/11/20 (``make_plan.build``: opening U(800, 1600), generation
U(32, 256), 8 turns, 16 sessions per slot, toolmix gap capped at 60 s, the
first session of a slot has 1 + randrange(8) turns) EXCEPT the later-turn
segment: for turn k >= 1 the segment is drawn from the empirical inverse CDF
(``docs/research/tracelab/segment_by_wait_band.json``, 1 % grid, linear
interpolation between percentiles) of the wait band of the tool wait drawn
after turn k-1, rounded to the nearest integer and clipped to [8, 512].
Bands: [0, 0.1), [0.1, 1), [1, 5), [5, 60), >= 60 s (the gap is capped at
60 s, so a capped draw falls in the last band).

Random-number order per session is the same as ``generate_plan`` (segment,
generation, gap per turn), with the later segment's draw being one
``rng.random()`` (the generic generator draws nothing for ``fixed``; so this
plan is NOT a pairwise twin of any earlier plan, by design: new seeds).

``src/continuum`` is not modified; this module builds the same
``MultiTurnPlan`` objects so the runner, simulator and windows are unchanged.
"""

from __future__ import annotations

import bisect
import json
import math
from pathlib import Path
import random
import sys

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "src"))

from continuum.workload.agentic import Distribution, Session, Turn, derive_block_seed  # noqa: E402
from continuum.workload.multiturn import MultiTurnPlan, SlotPlan, max_context_tokens  # noqa: E402
from continuum.workload.tools import load_mix  # noqa: E402

GAP_FILE = "/home/csdc/kyeom/Project/vllm-continuum/results/tracelab/summary.json"
GAP_CAP = 60.0
SEG_TABLE = REPO / "docs/research/tracelab/segment_by_wait_band.json"
SEG_MIN, SEG_MAX = 8, 512
TURNS, SPS, MAX_SEQ_LEN = 8, 16, 8192
FIRST = Distribution("uniform", low=800, high=1600)
GEN = Distribution("uniform", low=32, high=256)


def load_bands(path: Path = SEG_TABLE) -> list[tuple[float, float | None, list[float]]]:
    d = json.loads(path.read_text())
    assert d["percentile_grid"] == "0..100 step 1"
    out = []
    for b in d["bands"]:
        q = b["segment_tokens_at_percentile"]
        assert len(q) == 101
        out.append((b["wait_lo_s"], b["wait_hi_s"], q))
    return out


BANDS = load_bands()
BAND_LOWS = [b[0] for b in BANDS]


def band_of(w: float) -> int:
    i = bisect.bisect_right(BAND_LOWS, w) - 1
    lo, hi, _ = BANDS[i]
    assert lo <= w and (hi is None or w < hi), (w, lo, hi)
    return i


def segment_from(u: float, band: int) -> int:
    """Inverse CDF at u in [0, 1): linear between the 1 % grid points, then clip."""
    q = BANDS[band][2]
    x = u * 100.0
    i = min(int(math.floor(x)), 99)
    f = x - i
    v = q[i] + (q[i + 1] - q[i]) * f
    return min(SEG_MAX, max(SEG_MIN, int(round(v))))


def build(*, n: int, seed: int, plan_id: str, cycle_s: float) -> MultiTurnPlan:
    mix = load_mix(GAP_FILE, cap_s=GAP_CAP)
    spec = {"first_segment": "uniform:800:1600",
            "later_segment": f"ctxgrow:band_inverse_cdf:{SEG_TABLE.name}:clip:{SEG_MIN}:{SEG_MAX}",
            "generation": "uniform:32:256", "gap": f"toolmix:{GAP_FILE}:{GAP_CAP:g}",
            "cycle_s": cycle_s, "turns": TURNS, "sessions_per_slot": SPS, "max_seq_len": MAX_SEQ_LEN}
    slots = []
    for i in range(n):
        sessions = []
        for g in range(SPS):
            sid = f"{plan_id}/slot{i}/g{g}"
            rng = random.Random(derive_block_seed(seed, sid))
            k_turns = (1 + rng.randrange(TURNS)) if g == 0 else TURNS
            ts = []
            prev_gap = None
            for k in range(k_turns):
                seg = FIRST.draw(rng) if k == 0 else segment_from(rng.random(), band_of(prev_gap))
                gen = GEN.draw(rng)
                gap = 0.0 if k == k_turns - 1 else float(mix.draw(rng)[1])
                ts.append(Turn(index=k, new_segment_tokens=seg, generation_tokens=gen, gap_after_s=gap,
                               text_seed=derive_block_seed(seed, f"{sid}/t{k}")))
                prev_gap = gap
            sessions.append(Session(session_id=sid, turns=tuple(ts)))
        slots.append(SlotPlan(slot=i, start_s=i * cycle_s / n, sessions=tuple(sessions)))
    plan = MultiTurnPlan(plan_id=plan_id, base_seed=seed, n_slots=n, turns=TURNS,
                         stagger_s=cycle_s / n, slots=tuple(slots), spec=spec)
    worst = max_context_tokens(plan)
    if worst > MAX_SEQ_LEN:
        raise SystemExit(f"plan {plan_id} reaches {worst} > {MAX_SEQ_LEN}")
    return plan


def write(plan: MultiTurnPlan, path: Path) -> str:
    d = plan.to_json()
    d["_sha256"] = plan.sha256()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(d, sort_keys=True, separators=(",", ":")) + "\n")
    return d["_sha256"]


def plan_stats(plan: MultiTurnPlan) -> dict:
    """Context per turn index (prompt of turn k), later segments, max context."""
    from collections import defaultdict
    import statistics
    per_turn = defaultdict(list)
    segs = []
    for s in plan.slots:
        for x in s.sessions:
            ctx = 0
            for t in x.turns:
                ctx += t.new_segment_tokens
                per_turn[t.index].append(ctx)
                if t.index > 0:
                    segs.append(t.new_segment_tokens)
                ctx += t.generation_tokens
    def q(xs, p):
        xs = sorted(xs)
        return xs[min(len(xs) - 1, int(p * len(xs)))]
    return {"max_context": max_context_tokens(plan),
            "prompt_by_turn": {k: {"mean": statistics.fmean(v), "p50": q(v, .5), "p95": q(v, .95), "max": max(v),
                                   "n": len(v)} for k, v in sorted(per_turn.items())},
            "later_segment": {"mean": statistics.fmean(segs), "p10": q(segs, .1), "p50": q(segs, .5),
                              "p90": q(segs, .9), "at_min": sum(1 for x in segs if x == SEG_MIN) / len(segs),
                              "at_max": sum(1 for x in segs if x == SEG_MAX) / len(segs), "n": len(segs)}}
