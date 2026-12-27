"""A deliberately constructed, non-MPR integration control using T3's QR O5.

The query and its hit were inspected before the development proof was written.
The input ranking is the archived natural-language QR ranking. No claim of
generalization to new statements and no additional retrieval run.
"""
import argparse
import gzip
import json
import os
from pathlib import Path
import time

from .. import validator as t2, freeze
from . import contexts, inventory, judge, packet


def example():
    text = ("import Mathlib\n\nnamespace T4Dev\n\n"
            "theorem grid (w : Fin 3 → Fin 4 → Set ℕ) :\n"
            "    (⨆ i, ⨅ j, w i j) ≤ ⨅ j, ⨆ i, w i j := sorry\n\n"
            "end T4Dev\n")
    return (dict(id="grid", formal_statement=text),
            dict(id="grid", formal_sha256=t2.digest(text.encode()), **freeze.locate_target(text)))


def inputs():
    archive = "phase1/t3/results/ranks.jsonl.gz"
    path = contexts.ROOT / archive
    if inventory.sha(path) != contexts.RANKINGS[archive]:
        raise ValueError("unexpected T3 archive")
    with gzip.open(path) as stream:
        rank = {r["method"]: r["retrieved"] for r in map(json.loads, stream)
                if (r["task"], r["id"], r["style"]) == ("QR", "O5", "q1c_natural")}
    dense, cross = rank["qwen8_dense"], rank["qwen8_rerank06"]
    pool = list(dict.fromkeys(dense + cross))
    dropped = dense[1]
    match = next(n for n in dense[3:] if len(n) == len(dropped))
    replace = [dense[0], match, dense[2]]
    return [dict(id="grid", method=m, pool=pool, theorem_args=shown)
            for m, shown in (("empty", []), ("dense_top3", dense[:3]),
                             ("rerank_top3", cross[:3]), ("replace_rank2", replace))]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--scratch", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    rt = judge.runtime(a.scratch.resolve())
    ctx = inputs()
    jobs = packet.tactic_jobs(ctx)
    results = judge.run(rt, jobs, {"grid": example()}, a.out, parallel=1, cap=600,
                        until=time.time()+2400, manifest="qr-O5-development")
    packet.save(a.out/"contexts.jsonl.gz", ctx)
    packet.save(a.out/"proofs.jsonl.gz", [{k:v for k,v in r.items() if k != "pool"} for r in jobs])
    for r in results.values():
        print(r["method"], r["status"], sorted(set(r.get("direct_dependencies", [])) & set(ctx[0]["pool"])))


if __name__ == "__main__":
    main()
