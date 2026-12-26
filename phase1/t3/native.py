"""Minimal typed binding to bridge.c. No language-model generation."""
import ctypes as ct
import os
import time

import numpy as np

from .corpus import DIM, EMBED, RANK, PREFIX, SUFFIX, pair
from .fetch import verify


def batches(rows, slots, tokens):
    buf, size = [], 0
    for row in rows:
        if not 0 < len(row) <= tokens:
            raise ValueError("invalid per-sequence token count")
        if len(buf) == slots or size + len(row) > tokens:
            yield buf
            buf, size = [], 0
        buf.append(row)
        size += len(row)
    if buf:
        yield buf


def shared_length(rows):
    # The first and last lexicographically sorted token sequences delimit the common prefix.
    left, right = min(rows), max(rows)
    for i, (a, b) in enumerate(zip(left, right)):
        if a != b:
            return i
    return len(left) - 1


class Engine:
    def __init__(self, root, *, rank, threads, limit, slots, flash):
        self.rank = rank
        self.limit = limit
        self.slots = slots
        self.width = 2 if rank else DIM
        lib = root.resolve() / "lib"
        model = verify(root.resolve() / (RANK if rank else EMBED))
        self._dll_dir = os.add_dll_directory(str(lib))
        dll = self.dll = ct.CDLL(str(lib / "ail_t3.dll"))
        p, c, i = ct.c_void_p, ct.c_char_p, ct.c_int
        ints = np.ctypeslib.ndpointer(np.int32, 1, flags="C_CONTIGUOUS")
        floats = np.ctypeslib.ndpointer(np.float32, 2, flags="C_CONTIGUOUS")
        dll.ail_open.argtypes, dll.ail_open.restype = [c, c, i, i, i, i, i], p
        dll.ail_close.argtypes, dll.ail_close.restype = [p], None
        dll.ail_label.argtypes, dll.ail_label.restype = [p, i], c
        dll.ail_tokens.argtypes, dll.ail_tokens.restype = [p, c, i, ints, i], i
        dll.ail_eval.argtypes, dll.ail_eval.restype = [p, i, i, ints, ints, floats], i
        self.handle = dll.ail_open(str(lib).encode(), str(model).encode(), rank,
                                   threads, limit, slots, flash)
        if not self.handle:
            raise RuntimeError("failed to open pinned CPU model")
        if rank:
            self.labels = [dll.ail_label(self.handle, j).decode() for j in range(2)]
            if set(self.labels) != {"yes", "no"}:
                raise ValueError("incorrect classifier labels")
            self.yes = self.labels.index("yes")
            self.prefix, self.suffix = self.tokens(PREFIX), self.tokens(SUFFIX)
            if self.prefix[0] != 151644 or self.suffix[0] != 151645:
                raise ValueError("special tokens")
        elif self.tokens("<|endoftext|>") != [151643]:
            raise ValueError("embedding EOS")

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.dll.ail_close(self.handle)
        self.handle = None
        self._dll_dir.close()

    def tokens(self, text):
        raw = text.encode("utf-8")
        ids = np.empty(len(raw) + 1, dtype=np.int32)
        n = self.dll.ail_tokens(self.handle, raw, len(raw), ids, len(ids))
        if n < 0:
            raise ValueError("tokenization failed")
        return ids[:n].tolist()

    def embed_tokens(self, text):
        ids = self.tokens(text)
        return ids[:self.limit - 1] + [151643], max(0, len(ids) + 1 - self.limit)

    def rank_tokens(self, query, document):
        body = self.tokens(pair(query, document))
        cap = self.limit - len(self.prefix) - len(self.suffix)
        if cap <= 0:
            raise ValueError("no body budget")
        return self.prefix + body[:cap] + self.suffix, max(0, len(body) - cap)

    def evaluate(self, rows, base=0):
        if not self.handle:
            raise RuntimeError("model closed")
        ids = np.fromiter((i for row in rows for i in row), dtype=np.int32)
        lengths = np.array(list(map(len, rows)), dtype=np.int32)
        out = np.empty((len(rows), self.width), dtype=np.float32)
        code = self.dll.ail_eval(self.handle, base, len(rows), lengths, ids, out)
        if code:
            raise RuntimeError(f"llama evaluation error {code}")
        if not np.isfinite(out).all():
            raise ValueError("non-finite model output")
        if self.rank:
            if np.min(out) < 0 or np.max(out) > 1 or not np.allclose(out.sum(1), 1, atol=2e-6):
                raise ValueError("invalid two-way probability")
            return out[:, self.yes]
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        if not np.isfinite(norms).all() or np.min(norms) == 0:
            raise ValueError("invalid embedding norm")
        return out / norms

    def rerank(self, query, documents, reuse=True):
        t = time.perf_counter()
        rows, cuts = zip(*(self.rank_tokens(query, doc) for doc in documents))
        token_s = time.perf_counter() - t
        start = shared_length(rows) if reuse else 0
        if start:
            self.evaluate([rows[0][:start]])
        parts = [row[start:] for row in rows]
        groups = list(batches(parts, self.slots, self.limit - start))
        scores = np.concatenate([self.evaluate(group, start) for group in groups])
        return scores, dict(lengths=list(map(len, rows)), cuts=cuts, prefix=start,
                            calls=len(groups) + int(start > 0), token_s=round(token_s, 6),
                            elapsed_s=round(time.perf_counter() - t, 6))
