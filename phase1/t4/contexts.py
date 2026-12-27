"""Construct proof contexts using only frozen prompts, rankings and Mathlib.

P6 is built by a separate diagnostic adapter. No proof terms, labels, scores
or other groups' model outputs enter this module.
"""
from __future__ import annotations

from collections import defaultdict
import gzip
import hashlib
import json
import random

from .inventory import HERE, problems, sha
from .proofs import IDENT, FORBIDDEN
from ..t3.corpus import records

ROOT = HERE.parents[1]
RANKINGS = {
    "baselines/results/ranks.jsonl": "81a756996da314c4388f56d06973125914f0140dcec0914e64c430123b47edeb",
    "phase1/t3/results/ranks.jsonl.gz": "328fd638fc9b5f4aa7940d608cfc21dc6b07ffe8a81dadcc9e1cb5a9d43cfae6",
    "phase1/t3/results/masked.jsonl.gz": "6ed96c686aba5d640cefc0c3a6c908d5e1c6fa17d6cf882a36236faf5a8ed87c",
}
FROM_T3 = {"P2_formal": "formal", "P2_informal": "informal", "P2_rrf60": "rrf60",
           "P3": "qwen8_dense", "P3_rerank": "qwen8_rerank06"}
METHODS = ("P0", "P1", *FROM_T3, "P6")
SEED = 20261219


def ranks():
    ids = {x["id"] for x in problems()}
    pool = {}
    for rel, pin in RANKINGS.items():
        path = ROOT / rel
        if sha(path) != pin:
            raise ValueError("changed ranking: " + rel)
        with (gzip.open if rel.endswith(".gz") else open)(path, "rb") as stream:
            for r in map(json.loads, stream):
                if r["task"] != "MPR" or r["style"] != "joint" or r["id"] not in ids:
                    continue
                masked = path.name == "masked.jsonl.gz"
                if masked and r["id"] != "mathlibmpr_027":
                    continue
                key = (r["id"], r["method"], masked)
                names = r["retrieved"]
                if len(names) != 100 or len(set(names)) != 100 or key in pool:
                    raise ValueError("missing or duplicate candidate")
                pool[key] = names
    expected = {(i, m, False) for i in ids for m in FROM_T3.values()}
    expected.update(("mathlibmpr_027", FROM_T3[m], True) for m in ("P3", "P3_rerank"))
    if set(pool) != expected:
        raise ValueError("unexpected T3 keys")
    return pool


def line(rec):
    name = ".".join(rec["name"])
    typ = " ".join(rec["type"].split())
    return f"-- {name} : {typ}\n"


def seed_for(task, method):
    return int(hashlib.sha256(f"{SEED}/{task}/{method}".encode()).hexdigest(), 16)


class Catalog:
    """Lengths are computed once. Each row has a complete signature, never a proof."""
    def __init__(self, measure, source=records, *, names_only=False):
        self.doc, self.bins = {}, defaultdict(lambda: defaultdict(list))
        digest = hashlib.sha256()
        for i, r in enumerate(source()):
            name = ".".join(r["name"])
            digest.update((name + "\n").encode())
            if name in self.doc:
                raise ValueError("duplicate name")
            text = name if names_only else line(r)
            ordinary = (bool(IDENT.fullmatch(name)) and "<|" not in text and "/-" not in text
                        and (not names_only or (r["kind"] == "theorem" and not FORBIDDEN.search(name))))
            cost = measure(text) if ordinary else None
            self.doc[name] = dict(index=i, kind=r["kind"], cost=cost, text=text)
            if cost is not None:
                self.bins[r["kind"]][cost].append(name)
        self.names_hash = digest.hexdigest()
        self.names_only = names_only

    def cost(self, name):
        return self.doc[name]["cost"]

    def kind(self, name):
        return self.doc[name]["kind"]

    def eligible(self, mask, name):
        d = self.doc.get(name)
        if d is None:
            return "absent"
        if self.names_only and d["kind"] != "theorem":
            return "not_theorem"
        if d["cost"] is None:
            return "syntax"
        val = mask[d["index"]]
        if not val:
            return "not_imported"
        # Prop-valued instances may be thmInfo in Lean while the upstream
        # corpus classifies them as instances. Preserve their corpus category.
        if val != 2 and d["kind"] == "theorem":
            return "different_kind"
        return "ok"

    def select(self, mask, ranked, cap, k):
        """Greedy packing in rank order, skipping non-fitting whole rows."""
        shown, reasons = [], []
        left = cap
        for name in ranked:
            why = self.eligible(mask, name)
            if why == "ok":
                if len(shown) >= k:
                    why = "count"
                elif self.cost(name) > left:
                    why = "length"
                else:
                    left -= self.cost(name)
                    shown.append(name)
            reasons.append(why)
        return shown, reasons

    def replacements(self, task, method, mask, shown, removed, cap):
        """Conditional uniform draws in the nearest eligible length bin.

        Keep slot order, kind and count fixed. Exclude the entire displayed set
        from the replacement pool. Prefer the shorter bin in equal-distance ties.
        """
        blocked = set(shown)
        if not set(removed) <= blocked or len(blocked) != len(shown):
            raise ValueError("invalid removal")
        rng = random.Random(seed_for(task, method))
        replacement = []
        left = cap - sum(self.cost(n) for n in shown)
        for item in shown:
            if item not in removed:
                replacement.append(item)
                continue
            target = self.cost(item)
            bins = self.bins[self.kind(item)]
            for size in sorted(bins, key=lambda n: (abs(n-target), n)):
                if size > target + left:
                    continue
                valid = [n for n in bins[size] if n not in blocked and self.eligible(mask, n) == "ok"]
                if valid:
                    choice = rng.choice(valid)
                    replacement.append(choice)
                    blocked.add(choice)
                    left += target-size
                    break
            else:
                raise ValueError(f"no suitable control for {task}/{item}")
        return replacement

    def packet(self, task, method, mask, shown, *, pool, reasons, cap):
        if (len(set(shown)) != len(shown) or sum(map(self.cost, shown)) > cap
                or any(self.eligible(mask, n) != "ok" for n in shown)):
            raise ValueError("invalid context")
        return dict(id=task, method=method, pool=pool, reasons=reasons, shown=shown,
                    theorem_args=[n for n in shown if self.kind(n) == "theorem"],
                    slot_costs=[self.cost(n) for n in shown], kinds=[self.kind(n) for n in shown])

    def main(self, task, mask, pool, cap, k):
        group = {"P0": self.packet(task, "P0", mask, [], pool=[], reasons=[], cap=cap)}
        for method, name in FROM_T3.items():
            raw = pool[task, name, False][:50]
            chosen, why = self.select(mask, raw, cap, k)
            group[method] = self.packet(task, method, mask, chosen, pool=raw, reasons=why, cap=cap)
        dense = group["P3"]["shown"]
        control = self.replacements(task, "P1", mask, dense, dense, cap)
        group["P1"] = self.packet(task, "P1", mask, control, pool=control,
                                  reasons=["ok"] * len(control), cap=cap)
        return [group[m] for m in METHODS if m != "P6"]

    def masked(self, task, mask, pool, cap, k):
        if task != "mathlibmpr_027":
            raise ValueError("no masked retrieval for this task")
        for m in ("P3", "P3_rerank"):
            raw = pool[task, FROM_T3[m], True][:50]
            shown, reasons = self.select(mask, raw, cap, k)
            yield self.packet(task, m+"_mask", mask, shown, pool=raw, reasons=reasons, cap=cap)
