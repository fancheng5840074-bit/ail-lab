"""Produce the compact, rescorable evidence package from completed T3 checkpoints."""
import argparse
from collections import Counter
import gzip
import json
from pathlib import Path
import platform

import numpy as np

from .corpus import HERE, records, save, sha
from .fetch import ASSETS
from .prepare import frozen_ok, key, plan_data, rows_and_masks


def jsonl(path):
    with path.open("rb") as f:
        return [json.loads(line) for line in f]


def transfers(root):
    counts = Counter()
    upper = peak = 0
    for line in jsonl(root / "transfer.jsonl"):
        counts[line["name"]] += line["reserved"]
        peak = max(peak, line["cache_bound"])
        upper = max(upper, sum(counts.values()) + line["cache_bound"])
    return dict(payload_bytes=sum(a["size"] for a in ASSETS.values()),
                reserved_bytes=sum(counts.values()), reserved_by_file=dict(counts),
                download_stage_cache_bound=peak, download_stage_combined_bound=upper)


def packed(rows, column, dtype):
    raw = np.asarray([r[column] for r in rows])
    cast = raw.astype(dtype)
    if not np.array_equal(cast, raw) or not np.isfinite(cast).all():
        raise ValueError("lossy trace encoding: " + column)
    return cast


def trace(root, plan, n, inputs):
    dense = jsonl(root / "embeddings.jsonl")
    pairs = jsonl(root / "pairs.jsonl")
    identity = inputs["plan_sha256"][:16] + "-" + inputs["inputs_sha256"][:16]
    pool_sha = sha(root / "pool.npz")
    for log, run in [(dense, identity), (pairs, identity + "-" + pool_sha[:16])]:
        if len(log) != n or any(r["i"] != i or r["run"] != run for i, r in enumerate(log)):
            raise ValueError("missing, reordered or mixed run")
    with np.load(root / "pool.npz", allow_pickle=False) as pool:
        result = dict(row=pool["order"], cosine=pool["scores"])
    for prefix, log, fields in (
        ("q_", dense, {"tokens": "u2", "cut": "u4", "elapsed_s": "f8"}),
        ("r_", pairs, {"yes": "f4", "lengths": "u2", "cuts": "u4", "prefix": "u2",
                       "calls": "u2", "elapsed_s": "f8", "token_s": "f8"}),
    ):
        for field, dtype in fields.items():
            result[prefix + field] = packed(log, field, dtype)
    validate_trace(result, n, plan)
    return result


def validate_trace(z, n, plan):
    depth = plan["reranker"]["depth"]
    k = plan["search"]["k"]
    shape = {"row": (n, k), "cosine": (n, k), "r_yes": (n, depth),
             "r_lengths": (n, depth), "r_cuts": (n, depth)}
    for name in ["q_tokens", "q_cut", "q_elapsed_s", "r_prefix", "r_calls", "r_elapsed_s", "r_token_s"]:
        shape[name] = (n,)
    if set(z) != set(shape):
        raise ValueError("wrong trace fields")
    for name, size in shape.items():
        if z[name].shape != size or not np.isfinite(z[name]).all():
            raise ValueError("bad trace: " + name)
    ix, score, prob = z["row"], z["cosine"], z["r_yes"]
    if (ix.dtype != np.int32 or ix.min() < 0 or ix.max() >= plan["documents"]
            or (np.diff(np.sort(ix, axis=1), axis=1) == 0).any()):
        raise ValueError("bad candidate indices")
    delta = np.diff(score, axis=1)
    if (np.abs(score).max() > 1.00001 or (delta > 0).any()
            or ((delta == 0) & (np.diff(ix, axis=1) <= 0)).any()):
        raise ValueError("bad dense order")
    if prob.min() < 0 or prob.max() > 1:
        raise ValueError("bad rerank probability")
    limit = plan["runtime"]["limit"]
    for length, drop in [("q_tokens", "q_cut"), ("r_lengths", "r_cuts")]:
        if (np.min(z[length]) <= 0 or np.max(z[length]) > limit or np.min(z[drop]) < 0
                or ((z[drop] != 0) & (z[length] != limit)).any()):
            raise ValueError("inconsistent lengths or truncation")
    if ((z["r_prefix"] >= z["r_lengths"].min(axis=1)).any()
            or np.min(z["q_elapsed_s"]) <= 0 or (z["r_elapsed_s"] < z["r_token_s"]).any()
            or (z["r_calls"] != depth + (z["r_prefix"] > 0)).any()):
        raise ValueError("unexpected timing/prefix evaluation count")


def permutation(probability, total):
    # Python's stable sort preserves dense order on ties.
    depth = len(probability)
    return sorted(range(depth), key=lambda i: -float(probability[i])) + list(range(depth, total))


def named(question, method, names):
    if len(names) != len(set(names)) or question["exclude"] in names:
        raise ValueError("duplicate or self-match")
    return dict(zip(("task", "id", "style"), key(question)), method=method, retrieved=names)


def write_rankings(path, questions, begin, names, z, plan):
    dense, rerank = plan["methods"]
    with path.open("wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as out:
        for i, question in enumerate(questions, begin):
            candidates = [names[j] for j in z["row"][i]]
            perm = permutation(z["r_yes"][i], len(candidates))
            for item in (named(question, dense, candidates),
                         named(question, rerank, [candidates[p] for p in perm])):
                line = json.dumps(item, ensure_ascii=False, separators=(",", ":"))
                out.write(line.encode() + b"\n")


def archive(root, dest):
    plan = plan_data()
    rows, masks = rows_and_masks(plan)
    frozen_ok(rows, plan)
    info = {f: json.loads((root / (f + ".json")).read_bytes()) for f in (
        "corpus_check", "input_check", "rank_check", "embedding_check", "search", "pool_check",
        "encode_run", "search_run", "rerank_run")}
    checks = info["input_check"]
    if (checks["plan_sha256"] != sha(HERE / "plan.json")
            or sha(root / "inputs.json") != checks["inputs_sha256"]
            or [q["text"] for q in rows + masks] != json.loads((root / "inputs.json").read_bytes())
            or info["search_run"]["pool_sha256"] != sha(root / "pool.npz")
            or info["rerank_run"]["pairs_sha256"] != sha(root / "pairs.jsonl")):
        raise ValueError("input or checkpoint drift")
    z = trace(root, plan, len(rows) + len(masks), checks)
    names = [".".join(r["name"]) for r in records()]
    if len(names) != plan["documents"] or len(set(names)) != len(names):
        raise ValueError("invalid corpus names")
    dest.mkdir(parents=True, exist_ok=True)
    write_rankings(dest / "ranks.jsonl.gz", rows, 0, names, z, plan)
    write_rankings(dest / "masked.jsonl.gz", masks, len(rows), names, z, plan)
    np.savez_compressed(dest / "trace.npz", **z)
    info["attempts"] = jsonl(root / "attempts.jsonl")
    if (root / "cache_check.json").exists():
        info["cache_check"] = json.loads((root / "cache_check.json").read_bytes())
    if (root / "perf0.jsonl").exists():
        info["development_speed_trials"] = jsonl(root / "perf0.jsonl")
    info["token_checks"] = {}
    for mode in ("dev", "embedding", "rank"):
        path = root / f"tokens_{mode}.json"
        if path.exists():
            info["token_checks"][mode] = json.loads(path.read_bytes())
    info["downloads"] = transfers(root)
    info["cpu"] = platform.processor()
    info["files_sha256"] = {name: sha(dest / name) for name in
                            ("ranks.jsonl.gz", "masked.jsonl.gz", "trace.npz")}
    save(dest / "run.json", info)
    print("archived", len(rows), "queries per method and", len(masks), "sensitivity pairs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    archive(args.root, args.dest)
