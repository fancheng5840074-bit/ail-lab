"""T3 inference. Only scratch/inputs.json (list[str]) and the fixed documents feed the models."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import sys
import time

import numpy as np
import psutil

from .corpus import DIM, HERE, EMBED, RANK, prompt, records, represent, save, sha
from .dense import run_search
from .native import Engine


def utc():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def inputs(root):
    plan = json.loads((HERE / "plan.json").read_bytes())
    info = json.loads((root / "input_check.json").read_bytes())
    if (sha(HERE / "plan.json") != info["plan_sha256"] or
            sha(HERE / "assets.json") != plan["assets_sha256"] or
            (plan["encoder"]["asset"], plan["reranker"]["asset"]) != (EMBED, RANK) or
            sha(root / "inputs.json") != info["inputs_sha256"]):
        raise ValueError("changed configuration or inputs")
    strings = json.loads((root / "inputs.json").read_bytes())
    if (type(strings) is not list or len(strings) != plan["queries"] + len(plan["masks"])
            or any(type(s) is not str or not s.strip() for s in strings)):
        raise ValueError("expected a list of strings")
    return plan, strings


def check_time(end, reserve=60):
    if time.time() + reserve >= end:
        raise TimeoutError("CPU wall budget reached, preserving checkpoint")


def append(log, item):
    print(json.dumps(item, allow_nan=False, separators=(",", ":")), file=log, flush=True)


def resume(path, identity):
    if not path.exists():
        return 0
    with path.open("rb") as f:
        count = 0
        for i, line in enumerate(f):
            row = json.loads(line)
            if row["i"] != i or row["run"] != identity:
                raise ValueError("invalid or incompatible checkpoint")
            count += 1
    return count


def encode(root, plan, strings, end, identity):
    dev = json.loads((root / "embedding_check.json").read_bytes())
    if min(dev["cosine"]) < 0.90 or dev["sample"] != dev["aligned"]:
        raise ValueError("embedding preflight failed")
    path = root / "embeddings.jsonl"
    start = resume(path, identity)
    mode = "r+" if start else "w+"
    vectors = np.lib.format.open_memmap(root / "queries.npy", mode, np.float32, (len(strings), DIM))
    if vectors.shape != (len(strings), DIM) or vectors.dtype != np.float32:
        raise ValueError("incompatible embedding buffer")
    t0 = time.perf_counter()
    with Engine(root, rank=False, **plan["runtime"]) as model, path.open("a") as log:
        print("embedding start", start, "model load + hash", time.perf_counter() - t0, flush=True)
        for i in range(start, len(strings)):
            check_time(end, 90)
            tick = time.perf_counter()
            row, dropped = model.embed_tokens(prompt(strings[i]))
            vec = model.evaluate([row])[0]
            elapsed = time.perf_counter() - tick
            vectors[i] = vec
            vectors.flush()
            append(log, dict(run=identity, i=i, tokens=len(row), cut=dropped,
                             elapsed_s=round(elapsed, 6)))
            if i % 25 == 0 or i == len(strings) - 1:
                print(utc(), "embedded", i + 1, "of", len(strings), "elapsed",
                      round(time.perf_counter() - t0, 1), flush=True)
    return {"queries_sha256": sha(root / "queries.npy")}


def pool_docs(root, n, plan):
    with np.load(root / "pool.npz", allow_pickle=False) as z:
        indices, sims = z["order"], z["scores"]
    k = plan["search"]["k"]
    if (indices.shape != (n, k) or sims.shape != indices.shape or
            indices.dtype != np.int32 or indices.min() < 0 or indices.max() >= plan["documents"]
            or not np.isfinite(sims).all() or (np.diff(sims, axis=1) > 0).any()
            or (np.diff(np.sort(indices, axis=1), axis=1) == 0).any()):
        raise ValueError("invalid retrieved pool")
    selected = set(indices.ravel().tolist())
    docs = {i: represent(row) for i, row in enumerate(records()) if i in selected}
    if set(docs) != selected:
        raise ValueError("missing documents")
    return indices, docs


def rerank(root, plan, strings, end, identity):
    dev = json.loads((root / "rank_check.json").read_bytes())
    if dev["top1"] != "AEMeasurable" or dev["candidates"] != 100:
        raise ValueError("rank preflight failed")
    pool_hash = sha(root / "pool.npz")
    if json.loads((root / "search_run.json").read_bytes())["pool_sha256"] != pool_hash:
        raise ValueError("changed pool")
    path = root / "pairs.jsonl"
    identity += "-" + pool_hash[:16]
    start = resume(path, identity)
    stamp = time.perf_counter()
    ids, docs = pool_docs(root, len(strings), plan)
    print("distinct documents", len(docs), flush=True)
    depth = plan["reranker"]["depth"]
    if not 1 <= depth <= ids.shape[1]:
        raise ValueError("invalid reranking depth")
    with Engine(root, rank=True, **plan["runtime"]) as model, path.open("a") as log:
        print("reranking start", start, "setup", round(time.perf_counter() - stamp, 3), flush=True)
        for i in range(start, len(strings)):
            check_time(end, 900)
            pool = [docs[k] for k in ids[i, :depth]]
            y, info = model.rerank(strings[i], pool)
            append(log, dict(run=identity, i=i, yes=y.tolist(), **info))
            if (i - start) % 10 == 0 or i == len(strings) - 1:
                elapsed = time.perf_counter() - stamp
                remaining = elapsed / (i - start + 1) * (len(strings) - i - 1)
                print(utc(), "reranked", i + 1, "of", len(strings), "elapsed s", round(elapsed),
                      "estimated remaining h", round(remaining / 3600, 2), flush=True)
    return {"pairs_sha256": sha(path), "unique_documents": len(docs)}


def run(root, stage, cores, until):
    plan, strings = inputs(root)
    proc = psutil.Process()
    if cores:
        proc.cpu_affinity(cores)
    deadline = root / "deadline.txt"
    if not deadline.exists():
        deadline.write_text(str(time.time() + plan["budget"]["cpu_machine_wall_seconds"]), encoding="ascii")
    end = float(deadline.read_text(encoding="ascii"))
    if until:
        when = datetime.fromisoformat(until)
        if not when.tzinfo:
            raise ValueError("include UTC timezone")
        end = min(end, when.timestamp())
        deadline.write_text(str(end), encoding="ascii")
    check_time(end, 900)
    identity = sha(HERE / "plan.json")[:16] + "-" + sha(root / "inputs.json")[:16]
    log = root / "attempts.jsonl"
    start = time.perf_counter()
    run_info = dict(stage=stage, run=identity, started_utc=utc(), python=sys.version.split()[0],
                    numpy=np.__version__, psutil=psutil.__version__, platform=platform.platform(),
                    affinity=proc.cpu_affinity(), blas_threads=os.environ.get("OPENBLAS_NUM_THREADS"),
                    code_sha256={p: sha(HERE / p) for p in (
                        "run.py", "corpus.py", "native.py", "bridge.c", "dense.py", "fetch.py")})
    try:
        if stage == "search":
            record = json.loads((root / "encode_run.json").read_bytes())
            if record["run"] != identity or record["queries_sha256"] != sha(root / "queries.npy"):
                raise ValueError("changed queries")
            run_search(root, plan)
            extra = {"pool_sha256": sha(root / "pool.npz")}
        else:
            func = encode if stage == "encode" else rerank
            extra = func(root, plan, strings, end, identity)
        run_info.update(extra, status="ok")
    except BaseException as exc:
        run_info.update(status=type(exc).__name__)
        raise
    finally:
        run_info.update(finished_utc=utc(), wall_s=round(time.perf_counter() - start, 3),
                        process_cpu_s=round(time.process_time(), 3),
                        peak_working_set_bytes=proc.memory_info().peak_wset)
        with log.open("a") as handle:
            append(handle, run_info)
    save(root / f"{stage}_run.json", run_info)
    print(stage, "ok", run_info["wall_s"], "s", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("stage", choices=["encode", "search", "rerank"])
    parser.add_argument("--cores", nargs="+", type=int)
    parser.add_argument("--until", help="optional earlier absolute ISO-8601 timestamp")
    args = parser.parse_args()
    run(args.root, args.stage, args.cores, args.until)
