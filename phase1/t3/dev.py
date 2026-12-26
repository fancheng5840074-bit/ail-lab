"""Preflight without test queries. The first 100 rows have no benchmark targets or gold premises."""
import argparse
import itertools
from pathlib import Path
import time

import numpy as np

from .corpus import records, represent, save, prompt
from .native import Engine

QUESTION = "Definition of a function almost everywhere measurable with respect to a given measure."
SETTINGS = dict(threads=8, slots=1, limit=2048, flash=1)


def rank_check(root):
    examples = [represent(row) for row in itertools.islice(records(), 100)]
    t0 = time.perf_counter()
    with Engine(root, rank=True, **SETTINGS) as engine:
        if engine.tokens("yes") != [9693] or engine.tokens("no") != [2152]:
            raise ValueError("unexpected Qwen3 vocabulary")
        long, cut = engine.rank_tokens(QUESTION, " sample" * 3000)
        if len(long) != engine.limit or not cut or long[-len(engine.suffix):] != engine.suffix:
            raise ValueError("failed truncation test")
        y, log = engine.rerank(QUESTION, examples)
        print("100 candidate pilot", int(y.argmax()), log["elapsed_s"], flush=True)
        direct, _ = engine.rerank(QUESTION, examples[:9], reuse=False)
        if y.argmax() != 0 or direct.argmax() != 0:
            raise ValueError("unexpected relevant class or misaligned text")
        result = dict(candidates=len(y), yes_no_token_ids=[9693, 2152], labels=engine.labels,
                      top1="AEMeasurable", probability=float(y[0]), prefix=log["prefix"],
                      truncated=sum(bool(c) for c in log["cuts"]), long_truncation=cut,
                      fresh_vs_cached_n=9, max_abs_p_difference=float(abs(direct - y[:9]).max()),
                      elapsed_s=log["elapsed_s"], processed_tokens=sum(log["lengths"]) - 99 * log["prefix"],
                      full_pilot_s=round(time.perf_counter() - t0, 4))
    save(root / "rank_check.json", result)
    print(result)


def embedding_check(root):
    from .dense import matrix
    t0 = time.perf_counter()
    rows = list(itertools.islice(records(), 100))
    sample = [0, 1, 8, 27, 53, 70, 82, 99]
    # Read just the dev slice into RAM. Never map the entire index while encoding.
    dev = matrix(root)[:100].copy()
    with Engine(root, rank=False, **SETTINGS) as engine:
        long, cut = engine.embed_tokens(" sample" * 3000)
        if len(long) != engine.limit or not cut or long[-1] != 151643:
            raise ValueError("failed EOS/truncation test")
        x = []
        for i in sample:
            tokens, cut = engine.embed_tokens(represent(rows[i]))
            if cut or tokens[-2:] == [151643] * 2:
                raise ValueError("invalid dev tokenization")
            x.append(engine.evaluate([tokens])[0])
            print("alignment", i, float(x[-1] @ dev[i]), flush=True)
        sims = np.array(x) @ dev.T
        same = sims[np.arange(len(sample)), sample]
        query = engine.evaluate([engine.embed_tokens(prompt(QUESTION))[0]])[0]
        best = int(np.argmax(dev @ query))
        if (not np.allclose(np.linalg.norm(x, axis=1), 1, atol=2e-6)
                or not np.array_equal(sims.argmax(1), sample) or min(same) < 0.90 or best != 0):
            raise ValueError("query encoder incompatible with published vectors")
        result = dict(sample=sample, aligned=sims.argmax(1).tolist(), cosine=same.tolist(),
                      dev_query_top1=".".join(rows[best]["name"]), eos=151643,
                      full_pilot_s=round(time.perf_counter() - t0, 4))
    save(root / "embedding_check.json", result)
    print(result)


if __name__ == "__main__":
    import psutil
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("mode", choices=["rank", "embedding"])
    parser.add_argument("--cores", type=int, nargs="+")
    args = parser.parse_args()
    if args.cores:
        psutil.Process().cpu_affinity(args.cores)
    (rank_check if args.mode == "rank" else embedding_check)(args.root)
