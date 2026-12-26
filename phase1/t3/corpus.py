"""Pinned LeanSearch v2 corpus, prompts and cross-checks (no benchmark labels).

Text format and prompts adapted from LeanSearch-v2, revision 94f4888c,
src/leansearchv2/{corpus/build_cuvs,pipeline}.py, Apache-2.0.
See ../../baselines/upstream/LICENSE. CPU indexing and verification are local.
"""
import hashlib
import json
import pickle
import time
from pathlib import Path

from .fetch import verify

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1] / "baselines"
CORPUS = BASE / "data/mathlib.jsonl"
N = 310579
DIM = 4096
EMBED = "Qwen3-Embedding-8B-Q8_0.gguf"
RANK = "qwen3-reranker-0.6b-q8_0.gguf"
INSTRUCTION = (
    "Retrieve the informal + formal representation of items in Mathlib4 "
    "that is mathematically relevant to the query. If the query ask for "
    "theorem or lemma, you shall try to find the entry that starts with "
    "theorem. If the query ask for a definition, you shall try to find "
    "the entry that starts with either definition or instance."
)
PREFIX = (
    "<|im_start|>system\n"
    "Judge whether the Document meets the requirements based on the Query and the Instruct provided. "
    'Note that the answer can only be "yes" or "no".<|im_end|>\n'
    "<|im_start|>user\n"
)
SUFFIX = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"


def prompt(query):
    # Keep the original double period.
    return f"Instruction: {INSTRUCTION}. Query: {query}"


def pair(query, doc):
    return f"<Instruct>: {INSTRUCTION}\n<Query>: {query}\n<Document>: {doc}"


def represent(rec):
    kind = rec.get("kind")
    about = rec.get("informal_description") or ""
    if len(about) > 10000:
        about = about[:10000] + "...(truncated)"
    informal = ": ".join(filter(None, (rec.get("informal_name"), about)))
    if kind:
        informal = f"{[kind]}: {informal}"
    formal = " ".join(filter(None, (".".join(rec.get("name") or []), rec.get("type"))))
    if kind in {"definition", "instance"} and rec.get("value"):
        formal += " " + rec["value"]
    else:
        formal += " := by sorry"
    content = {"theorem": "mathematical theorem in lean repository",
               "definition": "mathematical definition in lean repository",
               "instance": "typeclass instance in lean repository"}.get(kind, "lean content")
    return (f"Represent the following {content} for semantic search: \n"
            f" Informal content: \n {informal} \n Formal content: \n {formal}")


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def save(path, obj):
    path.write_bytes((json.dumps(obj, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode())


def records():
    meta = json.loads((BASE / "sources.json").read_bytes())
    if CORPUS.stat().st_size != meta["bytes"] or sha(CORPUS) != meta["sha256"]:
        raise ValueError("wrong Mathlib JSONL")
    with CORPUS.open("rb") as f:
        for line in f:
            yield json.loads(line)


class Plain(pickle.Unpickler):
    """Only used on the two size- and SHA-256-pinned, primitive-only archives."""
    def find_class(self, module, name):
        raise pickle.UnpicklingError("global disabled")

    def persistent_load(self, pid):
        raise pickle.UnpicklingError("external reference disabled")


def check(root):
    t0 = time.perf_counter()
    with verify(root / "metadata.pkl").open("rb") as f:
        meta = Plain(f).load()
    data = meta.pop("data")
    if (len(data), meta["embedding_dim"], meta["num_vectors"]) != (N, DIM, N):
        raise ValueError("metadata shape")
    print("metadata", list(meta), len(data), flush=True)
    names = set()
    for i, (row, published) in enumerate(zip(records(), data, strict=True)):
        if row != published:
            raise ValueError(f"metadata mismatch at {i}")
        name = ".".join(row["name"])
        if not name or name in names or name != name.strip():
            raise ValueError(f"invalid or duplicate name at {i}")
        names.add(name)
    del data
    print("matched", len(names), "records", flush=True)
    with verify(root / "texts.pkl").open("rb") as f:
        texts = Plain(f).load()
    if len(texts) != N:
        raise ValueError("wrong number of documents")
    digest = hashlib.sha256()
    for i, (row, published) in enumerate(zip(records(), texts, strict=True)):
        if published != represent(row):
            raise ValueError(f"representation mismatch at {i}")
        digest.update(published.encode() + b"\0")
    result = dict(matched_records=N, distinct_names=len(names), matched_documents=N,
                  embedding_dim=DIM, nul_terminated_texts_sha256=digest.hexdigest(),
                  corpus_sha256=sha(CORPUS), check_s=round(time.perf_counter() - t0, 3))
    print(result)
    save(root / "corpus_check.json", result)


if __name__ == "__main__":
    import sys
    check(Path(sys.argv[1]))
