#!/usr/bin/env python3
"""G-11 D: long-prefix prefill / mixed step cost, controlled grid (one lifecycle).

Prereg: docs/research/gpu/G11_D_PREREG.md. One server lifecycle runs every cell
of the grid once, in the order given by d_order.json for this lifecycle.

Per cell (L, q, d):
  1. POST /reset_prefix_cache (VLLM_SERVER_DEV_MODE=1, no request running);
     the server log line "Successfully reset prefix cache" is checked later.
  2. prime: one request = prefix(L) tokens, max_tokens 1 (skipped for L = 0).
  3. start d streaming decode requests (unique prompt P_D tokens, ignore_eos,
     max_tokens D_MAX) and wait until each has received its first token.
  4. probes k = 0..WARM+MEAS-1, sequential: prompt = prefix(L) + unique q
     tokens, max_tokens 1, non-streaming; client records send / receive wall,
     cached_tokens, and the decode tokens received so far (for sum L_decode).
  5. stop the decodes (close their streams -> server abort), wait until the
     server reports 0 running and 0 waiting requests.
Requested values are written with the observed ones; the step-level join
([GSTEP] / [GEXEC]) and every check are done by d_analyze.py.

usage: d_run.py --life K --out-dir <abs>
"""

from __future__ import annotations

import argparse
import http.client
import json
from pathlib import Path
import re
import sys
import threading
import time
import urllib.request

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "launch"))
from client import cached_tokens, completion, post, rand_ids, scrape  # noqa: E402
from lifecycle import Lifecycle, base_args, kv_events_args, patch_state  # noqa: E402

CARD_UUID = "GPU-4485e769-430a-430d-3383-b9c4ce92a175"
NUM_GPU_BLOCKS, MAX_NUM_SEQS, BUDGET, GRID = 4400, 8, 2048, [1, 2, 4, 8, 16]
P_D = 2880          # decode prompt tokens (context about 3,000 during the probes)
D_MAX = 1024        # decode max_tokens (stopped by the client before this)
WARM, MEAS = 3, 20
ORDER = HERE / "d_order.json"
PORT = 8100


def gauge(base: str) -> dict:
    with urllib.request.urlopen(base + "/metrics", timeout=60) as r:
        text = r.read().decode()
    out = {}
    for line in text.splitlines():
        m = re.match(r"^(vllm:num_requests_(?:running|waiting))(\{[^}]*\})?\s+(\S+)$", line)
        if m:
            out[m.group(1)] = out.get(m.group(1), 0.0) + float(m.group(3))
    return out


class Decoder(threading.Thread):
    """One streaming decode request; counts received token ids; stops on request."""

    def __init__(self, prompt: list[int]):
        super().__init__(daemon=True)
        self.prompt = prompt
        self.n = 0
        self.first = threading.Event()
        self.stop = threading.Event()
        self.err = None
        self.finished = False

    def run(self):
        body = {"model": "Qwen/Qwen3-4B", "prompt": self.prompt, "max_tokens": D_MAX,
                "temperature": 0.0, "top_p": 1.0, "seed": 20260929, "ignore_eos": True,
                "return_token_ids": True, "stream": True}
        conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=600)
        try:
            conn.request("POST", "/v1/completions", json.dumps(body), {"Content-Type": "application/json"})
            r = conn.getresponse()
            for raw in r:
                if self.stop.is_set():
                    break
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    self.finished = True
                    break
                obj = json.loads(data)
                for ch in obj.get("choices") or []:
                    self.n += len(ch.get("token_ids") or [])
                if self.n:
                    self.first.set()
        except Exception as ex:  # noqa: BLE001
            self.err = repr(ex)
        finally:
            self.first.set()
            try:
                conn.sock and conn.sock.close()
            except Exception:  # noqa: BLE001
                pass
            conn.close()


def probe(base: str, prompt: list[int]) -> dict:
    body = {"model": "Qwen/Qwen3-4B", "prompt": prompt, "max_tokens": 1,
            "temperature": 0.0, "top_p": 1.0, "seed": 20260929, "ignore_eos": True,
            "return_token_ids": True}
    resp, dt, w0 = post(base, "/v1/completions", body)
    return {"id": resp.get("id"), "send_wall": w0, "recv_wall": w0 + dt,
            "prompt_tokens": resp["usage"]["prompt_tokens"],
            "completion_tokens": resp["usage"]["completion_tokens"], "cached_tokens": cached_tokens(resp)}


def reset_cache(base: str) -> int:
    """POST /reset_prefix_cache (empty 200 body); success is checked in the server log."""
    req = urllib.request.Request(base + "/reset_prefix_cache", data=b"", method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        r.read()
        return r.status


def wait_idle(base: str, timeout: float = 120.0) -> dict:
    t0 = time.time()
    g = {}
    while time.time() - t0 < timeout:
        g = gauge(base)
        if g.get("vllm:num_requests_running", 1) == 0 and g.get("vllm:num_requests_waiting", 1) == 0:
            return {"idle": True, "after_s": time.time() - t0}
        time.sleep(0.1)
    return {"idle": False, "gauge": g}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--life", type=int, required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--cells", default=None, help="development only: comma-separated cell ids")
    a = ap.parse_args()
    out = Path(a.out_dir)
    if not out.is_absolute():
        raise SystemExit("out-dir must be absolute (KNOWN_PITFALLS 1)")
    out.mkdir(parents=True, exist_ok=True)
    ps = patch_state()
    if "state: patched" not in ps or "exec_layer: present" not in ps:
        raise SystemExit("observation patch + exec layer required")
    order = json.loads(ORDER.read_text())
    seed0 = order["seed_base"] + 100000 * a.life
    cells = {c["cell"]: c for c in order["cells"]}
    if a.cells:              # development test: life index outside 0..2 gives separate prompt seeds
        if str(a.life) in order["lifecycles"]:
            raise SystemExit("development subset must use a life index outside the preregistered ones")
        names = [n for n in a.cells.split(",")]
    else:
        names = order["lifecycles"][str(a.life)]
    args = base_args(num_gpu_blocks=NUM_GPU_BLOCKS, max_num_seqs=MAX_NUM_SEQS,
                     max_num_batched_tokens=BUDGET, capture_sizes=GRID, port=PORT, extra=kv_events_args())
    recs, bad = [], []
    with Lifecycle(out, args, obs=True, kv_events=True,
                   extra_env={"ESCAPEMENT_EXEC": "1", "VLLM_SERVER_DEV_MODE": "1"}) as lc:
        if lc.meta.get("gpu0_uuid") != CARD_UUID:
            bad.append(f"card {lc.meta.get('gpu0_uuid')} != {CARD_UUID}")
        base = lc.base
        m0 = scrape(base)
        for ci, name in enumerate(names):
            c = cells[name]
            L, q, d = c["L"], c["q"], c["d"]
            cs = seed0 + 1000 * ci
            rec = {"cell": name, "L": L, "q": q, "d": d, "pos": ci, "probes": [], "events": {}}
            w = wait_idle(base)
            rec["idle_before"] = w
            rec["events"]["reset_wall"] = time.time()
            rec["events"]["reset_status"] = reset_cache(base)
            prefix = rand_ids(cs, L) if L else []
            if L:
                p = completion(base, prefix, 1)
                rec["prime"] = {k: p[k] for k in ("prompt_tokens", "cached_tokens", "completion_tokens")}
            decs = [Decoder(rand_ids(cs + 100 + j, P_D)) for j in range(d)]
            rec["events"]["decode_start_wall"] = time.time()
            for t in decs:
                t.start()
            for t in decs:
                t.first.wait(120)
            rec["events"]["decode_ready_wall"] = time.time()
            for k in range(WARM + MEAS):
                pr = prefix + rand_ids(cs + 500 + k, q)
                dec_n = [t.n for t in decs]
                x = probe(base, pr)
                x.update({"k": k, "warm": k < WARM, "decode_received_at_send": dec_n,
                          "decode_received_at_recv": [t.n for t in decs],
                          "sum_ctx_decode_at_send": sum(P_D + n for n in dec_n)})
                rec["probes"].append(x)
            rec["events"]["probes_end_wall"] = time.time()
            for t in decs:
                t.stop.set()
            for t in decs:
                t.join(30)
            rec["decoders"] = [{"n": t.n, "finished": t.finished, "err": t.err, "alive": t.is_alive()} for t in decs]
            rec["idle_after"] = wait_idle(base)
            rec["events"]["cell_end_wall"] = time.time()
            if not rec["idle_after"]["idle"]:
                bad.append(f"{name}: server not idle after cell")
            recs.append(rec)
            print(name, "probes", len(rec["probes"]), "cached", sorted({p["cached_tokens"] for p in rec["probes"]}),
                  "dec", [x["n"] for x in rec["decoders"]], flush=True)
        m1 = scrape(base)
        ok, why = lc.valid()
    delta = {k: m1.get(k, 0) - m0.get(k, 0) for k in m1}
    if delta.get("vllm:num_preemptions_total", 0):
        bad.append("preemption")
    summary = {"life": a.life, "valid": ok and not bad, "invalid_reasons": why + bad,
               "metric_delta": delta, "num_gpu_blocks": NUM_GPU_BLOCKS, "P_D": P_D, "D_MAX": D_MAX,
               "WARM": WARM, "MEAS": MEAS, "cells_run": names, "development_subset": bool(a.cells)}
    (out / "cells.json").write_text(json.dumps(recs, indent=1))
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
