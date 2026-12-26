"""Exact blockwise CPU search over the embedded NPY payload of the pinned cuVS file."""
import json
import time

import numpy as np

from .corpus import N, DIM, save
from .fetch import verify


def matrix(root):
    path = verify(root / "cuvs_index.bin")
    # v5 CAGRA, followed by graph, dataset metadata and a terminal NPY array.
    with path.open("rb") as f:
        if f.read(4) != b"<f4\0":
            raise ValueError("wrong cuVS type")
        for expected in (5, N, DIM, 64, 2):
            if int(np.load(f, allow_pickle=False)) != expected:
                raise ValueError("wrong cuVS header")
        check_header(f, (N, 64), "<u4")
        f.seek(N * 64 * 4, 1)
        for expected in (1, 2, 0, N, DIM, DIM):
            if int(np.load(f, allow_pickle=False)) != expected:
                raise ValueError("wrong dataset header")
        check_header(f, (N, DIM), "<f4")
        offset = f.tell()
        if offset != 79509940 or offset + N * DIM * 4 != path.stat().st_size:
            raise ValueError("wrong matrix extent")
    return np.memmap(path, dtype="<f4", mode="r", offset=offset, shape=(N, DIM))


def check_header(f, shape, dtype):
    if np.lib.format.read_magic(f) != (1, 0):
        raise ValueError("unexpected NPY version")
    if np.lib.format.read_array_header_1_0(f) != (shape, False, np.dtype(dtype)):
        raise ValueError("wrong array layout")


def validate_vectors(x):
    if x.ndim != 2 or len(x) == 0 or x.dtype != np.float32:
        raise ValueError("expected nonempty float32 matrix")
    norms = np.sqrt(np.einsum("ij,ij->i", x, x, dtype=np.float64))
    err = float(np.max(np.abs(norms - 1)))
    if not np.isfinite(err) or err > 1e-5:
        raise ValueError("nonunit or non-finite vectors")
    return err


def top(values, indices, k):
    """Do not allow arbitrary partition order to break ties at the cutoff."""
    if len(values) > k:
        threshold = np.partition(values, -k)[-k]
        keep = np.flatnonzero(values >= threshold)
        values, indices = values[keep], indices[keep]
    perm = np.lexsort((indices, -values))[:k]
    return values[perm], indices[perm]


def search(queries, docs, k=100, block=8192):
    if k <= 0 or k > len(docs) or block <= 0:
        raise ValueError("invalid search depth/block")
    query_err = validate_vectors(queries)
    q64 = queries.astype(np.float64)
    doc_err, check_s = 0., 0.
    scores = np.empty((len(queries), k), np.float32)
    order = np.empty((len(queries), k), np.int32)
    for begin in range(0, len(docs), block):
        batch = docs[begin:begin + block]
        tick = time.perf_counter()
        doc_err = max(doc_err, validate_vectors(batch))
        check_s += time.perf_counter() - tick
        # Different SGEMM kernels can split ties between exactly duplicated
        # documents at tile boundaries. Accumulate in FP64, round once for ranking.
        sims = (q64 @ batch.astype(np.float64).T).astype(np.float32)
        ids = np.arange(begin, begin + len(batch), dtype=np.int32)
        n, m = min(k, begin), min(k, begin + len(batch))
        for j, row in enumerate(sims):
            s, i = top(row, ids, k)
            if n:
                s, i = top(np.r_[scores[j, :n], s], np.r_[order[j, :n], i], k)
            scores[j, :m], order[j, :m] = s, i
    return scores, order, dict(max_query_norm_error=query_err, max_document_norm_error=doc_err,
                               doc_check_s=round(check_s, 6))


def reference_check(queries, docs, scores, order, examples):
    """Direct double precision dots + full stable sort, independent of partition."""
    ref = np.empty((len(examples), len(docs)), np.float64)
    q = queries[examples].astype(np.float64)
    for begin in range(0, len(docs), 4096):
        b = docs[begin:begin + 4096].astype(np.float64)
        ref[:, begin:begin + len(b)] = np.einsum("ij,kj->ik", q, b)
    k = order.shape[1]
    report = []
    for ix, row in zip(examples, ref):
        actual = order[ix]
        expected = np.argsort(-row, kind="stable")[:k]
        error = float(np.max(np.abs(row[actual] - scores[ix])))
        gap = float(np.max(np.abs(row[actual] - row[expected])))
        if len(set(actual)) != k or max(error, gap) > 1e-7:
            raise ValueError("inconsistent with independent exhaustive search")
        report.append(dict(row=ix, top_k_overlap=len(set(actual) & set(expected)),
                           matching_positions=int((actual == expected).sum()),
                           max_score_error=error, max_order_gap=gap))
    return report


def run_search(root, plan):
    t0 = time.perf_counter()
    queries = np.load(root / "queries.npy", allow_pickle=False)
    if queries.shape != (plan["queries"] + len(plan["masks"]), DIM):
        raise ValueError("query shape")
    data = matrix(root)
    t1 = time.perf_counter()
    settings = plan["search"]
    scores, order, stats = search(queries, data, k=settings["k"], block=settings["block"])
    t2 = time.perf_counter()
    stats.update(load_and_hash_s=round(t1 - t0, 6), search_with_norm_check_s=round(t2 - t1, 6))
    stats["reference"] = reference_check(queries, data, scores, order, settings["check_rows"])
    stats["reference_s"] = round(time.perf_counter() - t2, 6)
    np.savez(root / "pool.npz", scores=scores, order=order)
    save(root / "search.json", stats)
    print(json.dumps(stats, indent=2), flush=True)
