"""Optional, independent offline reference for all model input IDs (tokenizers 0.21.4)."""
import argparse
import hashlib
import itertools
from pathlib import Path

import numpy as np

from .corpus import PREFIX, SUFFIX, pair, prompt, records, represent, save, sha
from .dev import QUESTION
from .native import Engine, shared_length

EXPECTED = {
    # Qwen/Qwen3-Embedding-8B@1d8ad4ca9b3dd8059ad90a75d4983776a23d44af
    "embedding": "83cdf8c3a34f68862319cb1810ee7b1e2c0a44e0864ae930194ddb76bb7feb8d",
    # Qwen/Qwen3-Reranker-0.6B@e61197ed45024b0ed8a2d74b80b4d909f1255473
    "rank": "aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4",
}


def reference_query(full, cap):
    # The official post-processor has already appended one EOS.
    if full[-1] != 151643:
        raise ValueError("missing reference EOS")
    return full if len(full) <= cap else full[:cap - 1] + full[-1:]


def compare(root, mode):
    import tokenizers
    from .run import inputs, pool_docs
    plan, strings = inputs(root)
    rank = mode != "embedding"
    model = "rank" if rank else mode
    ref_file = root / f"{model}-tokenizer.json"
    if sha(ref_file) != EXPECTED[model]:
        raise ValueError("wrong reference")
    ref = tokenizers.Tokenizer.from_file(str(ref_file))
    cap = plan["runtime"]["limit"]
    if rank:
        prefix = ref.encode(PREFIX, add_special_tokens=False).ids
        suffix = ref.encode(SUFFIX, add_special_tokens=False).ids
        cap -= len(prefix) + len(suffix)
    digest = hashlib.sha256()
    count, mismatches, dropped, max_tokens = 0, [], 0, 0
    processed, total, group = 0, 0, []
    if mode == "dev":
        docs = [represent(r) for r in itertools.islice(records(), 100)] + [" sample" * 3000]
        samples = ((QUESTION, d) for d in docs)
    elif rank:
        ids, docs = pool_docs(root, len(strings), plan)
        samples = ((q, docs[j]) for i, q in enumerate(strings)
                   for j in ids[i, :plan["reranker"]["depth"]])
    else:
        samples = ((q, "") for q in strings)
    with Engine(root, rank=rank, **plan["runtime"]) as engine:
        for q, doc in samples:
            if rank:
                body = ref.encode(pair(q, doc), add_special_tokens=False).ids
                expected = prefix + body[:cap] + suffix
                removed = max(0, len(body) - cap)
                actual, cut = engine.rank_tokens(q, doc)
            else:
                full = ref.encode(prompt(q), add_special_tokens=True).ids
                expected = reference_query(full, cap)
                removed = max(0, len(full) - cap)
                actual, cut = engine.embed_tokens(prompt(q))
            if actual != expected or cut != removed:
                mismatches.append(count)
            digest.update(np.asarray(actual + [-1], dtype="<i4").tobytes())
            count += 1
            max_tokens = max(max_tokens, len(actual))
            dropped += int(cut > 0)
            if mode == "rank":
                group.append(expected)
                total += len(expected)
                if len(group) == plan["reranker"]["depth"]:
                    processed += sum(map(len, group)) - (len(group) - 1) * shared_length(group)
                    group.clear()
                    if count % 10000 == 0:
                        print(count, "pairs checked", len(mismatches), "differences", flush=True)
    result = dict(reference=EXPECTED[model], version=tokenizers.__version__, mode=mode, n=count,
                  mismatches=len(mismatches), examples=mismatches[:10], truncated=dropped,
                  max_length=max_tokens, ids_sha256=digest.hexdigest())
    if mode == "rank":
        if group:
            raise ValueError("incomplete candidate group")
        result.update(processed_tokens=processed, total_tokens=total)
    print(result)
    save(root / f"tokens_{mode}.json", result)
    if mismatches:
        raise ValueError("input IDs differ from the reference")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("mode", choices=["dev", "embedding", "rank"])
    args = parser.parse_args()
    compare(args.root, args.mode)
