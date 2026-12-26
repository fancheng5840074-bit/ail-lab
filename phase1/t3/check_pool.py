"""Before releasing model data: recompute every returned cosine directly, in dense rank order."""
import json
from pathlib import Path
import sys
import time

import numpy as np

from .corpus import save, sha
from .dense import matrix, validate_vectors


def audit(root):
    t0 = time.perf_counter()
    queries = np.load(root / "queries.npy", mmap_mode="r", allow_pickle=False)
    with np.load(root / "pool.npz", allow_pickle=False) as pool:
        order, values = pool["order"], pool["scores"]
    for stage, name, field in [("encode", "queries.npy", "queries"), ("search", "pool.npz", "pool")]:
        run = json.loads((root / f"{stage}_run.json").read_bytes())
        if sha(root / name) != run[field + "_sha256"]:
            raise ValueError("intermediate data changed")
    docs = matrix(root)
    texts = json.loads((root / "inputs.json").read_bytes())
    if len(queries) != len(texts) or order.shape != values.shape or order.shape != (len(texts), 100):
        raise ValueError("record count")
    differences = []
    seen, repeated = {}, []
    for i, (text, q, indices) in enumerate(zip(texts, queries, order, strict=True)):
        if text in seen:
            j = seen[text]
            if any(not np.array_equal(a[i], a[j]) for a in (queries, order, values)):
                raise ValueError("repeat query differs")
            repeated.append([j, i])
        seen[text] = i
        if len(set(indices)) != len(indices) or indices.min() < 0 or indices.max() >= len(docs):
            raise ValueError("wrong index")
        direct = np.einsum("ij,j->i", docs[indices], q, dtype=np.float64)
        differences.append(float(np.max(np.abs(direct - values[i]))))
    if not np.isfinite(differences).all() or max(differences) > 1e-7:
        raise ValueError("score drift")
    result = dict(scores=order.size, max_absolute_difference=max(differences),
                  identical_repeated_text_rows=repeated, query_norm_error=validate_vectors(queries),
                  elapsed_s=round(time.perf_counter() - t0, 3))
    save(root / "pool_check.json", result)
    print(result)


if __name__ == "__main__":
    audit(Path(sys.argv[1]))
