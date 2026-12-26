"""Rescore without any models or index. Keep the original lexical archive untouched."""
import argparse
from collections import defaultdict
import contextlib
import gzip
import io
import json
from pathlib import Path
import shutil
import tempfile

import numpy as np

from .archive import validate_trace
from .corpus import BASE, HERE, records, save, sha
from .prepare import frozen_ok, key, plan_data, prop_ids, rows_and_masks
from .plot import draw
from retrieval_baseline import MODES, pm, sm
from score import QR_LITERAL_NAMES, bare_qr_name, evaluate, save_csv

RESULTS = HERE / "results"
LEXICAL = BASE / "results/ranks.jsonl"


def checked_rank(item, question, method):
    if key(item) != key(question) or item["method"] != method:
        raise ValueError("wrong method, order or query")
    result = item["retrieved"]
    if (type(result) is not list or len(result) > 100 or
            any(type(s) is not str or not s or s.strip() != s
                or ("::" in s and (question["task"] != "QR" or not bare_qr_name(s))) for s in result)
            or len(result) != len(set(result)) or question["exclude"] in result):
        raise ValueError("bad names or self-match")
    return result


def decode(path, questions, methods):
    cache = {method: {} for method in methods}
    open_file = gzip.open if path.suffix == ".gz" else open
    with open_file(path, "rb") as f:
        for q in questions:
            for method in methods:
                line = f.readline()
                if not line or key(q) in cache[method]:
                    raise ValueError("missing record or duplicate query")
                cache[method][key(q)] = checked_rank(json.loads(line), q, method)
        if f.read():
            raise ValueError("unexpected extra record")
    return cache


def check_mapping(pool, reranked, ids, probabilities, by_id, by_name):
    if len(pool) != len(ids):
        raise ValueError("incomplete successful retrieval")
    for i, name in zip(ids, pool):
        if by_id.setdefault(int(i), name) != name or by_name.setdefault(name, int(i)) != i:
            raise ValueError("inconsistent document identity")
    order = np.argsort(-probabilities, kind="stable")
    expected = [pool[i] for i in order] + pool[len(order):]
    if expected != reranked:
        raise ValueError("reranked a different set or used a different ordering")


def load_evidence(dest, full_corpus=False):
    plan = plan_data()
    rows, masks = rows_and_masks(plan)
    frozen_ok(rows, plan)
    info = json.loads((dest / "run.json").read_bytes())
    if (sha(LEXICAL) != plan["lexical_sha256"]
            or sha(HERE / "plan.json") != info["input_check"]["plan_sha256"]):
        raise ValueError("plan or lexical baseline changed")
    for name in ["ranks.jsonl.gz", "masked.jsonl.gz", "trace.npz"]:
        if sha(dest / name) != info["files_sha256"][name]:
            raise ValueError("file digest mismatch: " + name)
    cache = decode(LEXICAL, rows, MODES)
    cache.update(decode(dest / "ranks.jsonl.gz", rows, plan["methods"]))
    masked = decode(dest / "masked.jsonl.gz", masks, plan["methods"])
    with np.load(dest / "trace.npz", allow_pickle=False) as f:
        z = {a: f[a] for a in f.files}
    validate_trace(z, len(rows) + len(masks), plan)
    for mode, column, removed in (("embedding", "q_tokens", "q_cut"),
                                  ("rank", "r_lengths", "r_cuts")):
        check = info.get("token_checks", {}).get(mode)
        if check is not None and (check["mismatches"] or check["n"] != z[column].size
                                  or check["max_length"] != z[column].max()
                                  or check["truncated"] != np.count_nonzero(z[removed])):
            raise ValueError("inconsistent reference tokenization: " + mode)
    check = info.get("token_checks", {}).get("rank")
    if check is not None:
        totals = resource_summary(z, len(rows))
        for recorded, computed in (("processed_tokens", "rank_processed_tokens"),
                                   ("total_tokens", "pair_tokens")):
            if check[recorded] != sum(s[computed] for s in totals.values()):
                raise ValueError("reference token count: " + recorded)
    if info["pool_check"]["scores"] != z["cosine"].size:
        raise ValueError("unverified candidate scores")
    dense, rr = plan["methods"]
    by_id, by_name = {}, {}
    for i, q in enumerate(rows + masks):
        source = cache if i < len(rows) else masked
        check_mapping(source[dense][key(q)], source[rr][key(q)], z["row"][i], z["r_yes"][i],
                      by_id, by_name)
    if len(by_id) != info["rerank_run"]["unique_documents"]:
        raise ValueError("distinct candidate count")
    if full_corpus:
        names = [".".join(r["name"]) for r in records()]
        if {i: n for i, n in enumerate(names) if "::" in n} != QR_LITERAL_NAMES:
            raise ValueError("QR literal name table drift")
        if len(names) != plan["documents"] or any(names[i] != name for i, name in by_id.items()):
            raise ValueError("corpus mismatch")
    return plan, rows, masks, cache, masked, z


def official(dest, out):
    # Feed the untouched scoring code lexical and neural rows in a single file.
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "all.jsonl"
        with path.open("wb") as f, LEXICAL.open("rb") as lex, gzip.open(dest / "ranks.jsonl.gz") as nn:
            shutil.copyfileobj(lex, f)
            shutil.copyfileobj(nn, f)
        with contextlib.redirect_stdout(io.StringIO()):
            evaluate(path, out)


def metrics(q, names):
    if q["task"] == "QR":
        return {"nDCG@10": sm.ndcg_at_k(names, q["gold"], 10),
                "Recall@10": sm.recall_at_k(names, q["gold"], 10),
                "pool": sm.recall_at_k(names, q["gold"], 100)}
    m = pm.score_one(names, q["gold"], ks=[50, 100])
    return {"Covered@50": m["covered"][50], "Recall_group@50": m["recall_group"][50],
            "pool": m["covered"][100]}


def paired(values, clusters, seed, draws):
    """Intervals for columns of paired deltas, retaining all aliases in each draw."""
    ids = {}
    group = [ids.setdefault(c, len(ids)) for c in clusters]
    counts = np.bincount(group)
    sums = np.zeros((len(ids), values.shape[1]), dtype=np.float64)
    np.add.at(sums, group, values)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(ids), size=(draws, len(ids)))
    size = counts[idx].sum(1)
    bounds = [np.quantile(sums[idx, j].sum(1) / size, [.025, .975])
              for j in range(values.shape[1])]
    return len(ids), np.array(bounds)


def subsets(rows, prop):
    qr = [q for q in rows if q["task"] == "QR"]
    yield "QR_shared", [q for q in qr if q["shared"]]
    yield "QR_full", qr
    for style in ("joint", "natural"):
        full = [q for q in rows if q["style"] == style]
        yield "MPR_" + style, full
        yield "Prop_" + style, [q for q in full if q["id"] in prop]


def transitions(left, right):
    return dict(better=int((left > right).sum()), worse=int((left < right).sum()),
                same=int((left == right).sum()))


def summaries(plan, rows, cache, prop):
    summary, contrasts, pools = [], [], []
    pairs = [s.split(" - ") for s in plan["evaluation"]["contrasts"]]
    dense, rr = plan["methods"]
    for label, subset in subsets(rows, prop):
        result = {m: [metrics(q, run[key(q)]) for q in subset] for m, run in cache.items()}
        members = [q["id"] for q in subset]
        metric, other, _ = result[dense][0]
        hit = other if label.startswith("QR") else metric
        for m, scores in result.items():
            summary.append(dict(slice=label, method=m, n=len(scores), clusters=len(set(members)),
                                primary=metric, mean=sum(v[metric] for v in scores) / len(scores),
                                secondary=other, secondary_mean=sum(v[other] for v in scores) / len(scores),
                                binary_metric=hit, successes=int(sum(v[hit] for v in scores))))
        for field in (metric, other):
            a = {m: np.array([v[field] for v in values]) for m, values in result.items()}
            diffs = np.stack([a[x] - a[y] for x, y in pairs], axis=1)
            cfg = plan["evaluation"]
            groups, intervals = paired(diffs, members, cfg["seed"], cfg["paired_bootstraps"])
            for j, (x, y) in enumerate(pairs):
                contrasts.append(dict(slice=label, metric=field, contrast=x + " - " + y,
                                      n=len(subset), clusters=groups, delta=float(diffs[:, j].mean()),
                                      lo=float(intervals[j, 0]), hi=float(intervals[j, 1]),
                                      **transitions(a[x], a[y])))
        counts = defaultdict(int)
        for before, after in zip(result[dense], result[rr], strict=True):
            if before["pool"] != after["pool"]:
                raise ValueError("changed candidate pool")
            if not before["pool"]:
                counts["absent"] += 1
            elif before[hit] and after[hit]:
                counts["both"] += 1
            elif before[hit]:
                counts["lost"] += 1
            elif after[hit]:
                counts["gained"] += 1
            else:
                counts["below"] += 1
        pools.append(dict(slice=label, metric=hit, n=len(subset),
                          **{k: counts[k] for k in ("absent", "below", "both", "gained", "lost")}))
    return summary, contrasts, pools


def more_tables(plan, rows, masks, cache, masked, prop, out):
    summary, contrasts, pools = summaries(plan, rows, cache, prop)
    save_csv(out / "summary.csv", summary)
    save_csv(out / "contrasts.csv", contrasts)
    save_csv(out / "pools.csv", pools)
    detail, sensitivity = [], []
    for q in rows:
        if q["task"] == "MPR":
            item = dict(id=q["id"], style=q["style"], prop=q["id"] in prop,
                        groups=len(q["gold"]))
            for m, run in cache.items():
                scores = metrics(q, run[key(q)])
                item[m] = scores["Covered@50"]
                item[m + "_recall"] = scores["Recall_group@50"]
                if m == plan["methods"][0]:
                    item["dense_pool100"] = scores["pool"]
            detail.append(item)
    for q in masks:
        for m in plan["methods"]:
            for version, source in [("original", cache), ("masked", masked)]:
                names = source[m][key(q)]
                old = cache[m][key(q)]
                sensitivity.append(dict(id=q["id"], method=m, input=version,
                                        overlap50=len(set(names[:50]) & set(old[:50])), **metrics(q, names)))
    save_csv(out / "mpr_detail.csv", detail)
    save_csv(out / "sensitivity.csv", sensitivity)
    return summary


def resource_summary(z, count):
    def latency(seconds):
        return dict(total_s=float(seconds.sum()), mean_s=float(seconds.mean()),
                    p50_s=float(np.median(seconds)), p95_s=float(np.quantile(seconds, .95)))
    def scope(s):
        prefix = z["r_prefix"][s].astype(np.int64)
        lengths = z["r_lengths"][s]
        cuts = z["r_cuts"][s]
        return dict(queries=len(prefix), query_tokens=int(z["q_tokens"][s].sum()),
                    truncated_queries=int(np.count_nonzero(z["q_cut"][s])),
                    pairs=int(lengths.size), truncated_pairs=int(np.count_nonzero(cuts)),
                    queries_with_truncated_pairs=int(np.any(cuts > 0, axis=1).sum()),
                    removed_tokens=int(cuts.sum()), pair_tokens=int(lengths.sum()),
                    rank_processed_tokens=int(lengths.sum(dtype=np.int64) - prefix.sum() * (lengths.shape[1] - 1)),
                    rank_model_calls=int(z["r_calls"][s].sum()),
                    encode=latency(z["q_elapsed_s"][s]), rerank=latency(z["r_elapsed_s"][s]))
    return dict(main=scope(slice(0, count)), masked=scope(slice(count, None)))


def rescore(dest, out, full_corpus=False):
    plan, rows, masks, cache, masked, z = load_evidence(dest, full_corpus)
    official(dest, out)
    summary = more_tables(plan, rows, masks, cache, masked, set(prop_ids()), out)
    save(out / "resources.json", resource_summary(z, len(rows)))
    draw(out)
    return summary


def check(dest, full_corpus=False):
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        summary = rescore(dest, out, full_corpus)
        for path in out.iterdir():
            if path.read_bytes() != (dest / path.name).read_bytes():
                raise ValueError("score replay mismatch: " + path.name)
        print("replayed", len(list(out.iterdir())), "files. All match.")
        return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=RESULTS)
    parser.add_argument("--out", type=Path, help="write recomputed metrics here instead of comparing")
    parser.add_argument("--corpus", action="store_true", help="also check against the full JSONL")
    args = parser.parse_args()
    if args.out:
        summary = rescore(args.dir, args.out, args.corpus)
    else:
        summary = check(args.dir, args.corpus)
    for r in summary:
        if r["slice"] in ("QR_shared", "MPR_joint", "Prop_joint"):
            print(r["slice"], r["method"], round(r["mean"], 5), r["successes"], "/", r["n"])
