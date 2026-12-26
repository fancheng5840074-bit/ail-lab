"""Recompute the five search-audit pools without prefix reuse. No evaluation labels."""
import argparse
import json
from pathlib import Path
import time

import numpy as np
import psutil

from .corpus import records, represent, save, sha
from .native import Engine
from .run import check_time, inputs, utc


def verify_cache(root, cores):
    proc = psutil.Process()
    if cores:
        proc.cpu_affinity(cores)
    plan, strings = inputs(root)
    until = float((root / "deadline.txt").read_text(encoding="ascii"))
    check_time(until, 900)
    t0 = time.perf_counter()
    started = utc()
    source = json.loads((root / "rerank_run.json").read_bytes())
    if (source["status"] != "ok" or sha(root / "pairs.jsonl") != source["pairs_sha256"]
            or sha(root / "pool.npz") != json.loads((root / "search_run.json").read_bytes())["pool_sha256"]):
        raise ValueError("changed checkpoint")
    sample = plan["search"]["check_rows"]
    with np.load(root / "pool.npz", allow_pickle=False) as pool:
        order = pool["order"][sample, :plan["reranker"]["depth"]]
    selected = set(order.ravel().tolist())
    docs = {i: represent(rec) for i, rec in enumerate(records()) if i in selected}
    with (root / "pairs.jsonl").open("rb") as f:
        original = {j: json.loads(line) for j, line in enumerate(f) if j in sample}
    rows = []
    with Engine(root, rank=True, **plan["runtime"]) as model:
        for i, indices in zip(sample, order, strict=True):
            check_time(until, 900)
            y, log = model.rerank(strings[i], [docs[j] for j in indices], reuse=False)
            previous = original[i]
            if (previous["i"] != i or previous["lengths"] != log["lengths"]
                    or previous["cuts"] != list(log["cuts"]) or log["prefix"] != 0):
                raise ValueError("input mismatch")
            x = np.array(previous["yes"], dtype=np.float32)
            a, b = np.argsort(-x, kind="stable"), np.argsort(-y, kind="stable")
            row = dict(row=i, pairs=len(x), exact_scores=int((x == y).sum()),
                       max_abs_p_difference=float(abs(x - y).max()),
                       same_positions=int((a == b).sum()), top10_overlap=len(set(a[:10]) & set(b[:10])),
                       top50_overlap=len(set(a[:50]) & set(b[:50])), elapsed_s=log["elapsed_s"],
                       processed_tokens=sum(log["lengths"]))
            print(row, flush=True)
            rows.append(row)
    save(root / "cache_check.json", dict(started_utc=started, finished_utc=utc(), rows=rows,
                                          wall_s=round(time.perf_counter() - t0, 3),
                                          process_cpu_s=round(time.process_time(), 3)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--cores", type=int, nargs="+")
    args = parser.parse_args()
    verify_cache(args.root, args.cores)
