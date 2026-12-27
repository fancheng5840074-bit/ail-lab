"""Held on the evaluation side. P6 receives names and ordinary signatures only."""
from __future__ import annotations

from collections import Counter
from math import comb
import random

from .. import validator as t2
from .contexts import ROOT, SEED
from .inventory import sha
from baselines.upstream.premise_metrics import score_one


def groups():
    path = ROOT / "phase1/frozen/evaluation/labels.jsonl"
    if sha(path) != "2c9a7bfab2427a8934bc943a94cb7d23339701c40777b810d4de978e75758065":
        raise ValueError("changed labels")
    return {r["id"]: r["premise_group"] for r in t2.read_rows(path)}


def reference(group):
    """Round-robin with stable deduplication, never a reference proof."""
    docs = [g["docs"] for g in group]
    return list(dict.fromkeys(d[i] for i in range(max(map(len, docs))) for d in docs if i < len(d)))


def diagnostic(catalog, task, mask, group, cap, k):
    raw = reference(group)
    chosen, why = catalog.select(mask, raw, cap, k)
    return catalog.packet(task, "P6", mask, chosen, pool=raw, reasons=why, cap=cap)


def rating(names, group):
    value = score_one(names, group, ks=[50])
    return value["recall_group"][50], value["covered"][50]


def paired(a, b, draws=5000, seed=SEED):
    """Intervention minus comparator, one row per distinct problem.

    Conditional on the observed rows, not a model of new tasks. The exact sign
    test is two-sided. Zero discordance makes the empirical bootstrap degenerate.
    """
    if not a or set(a) != set(b) or not all(v in (0, 1) for v in [*a.values(), *b.values()]):
        raise ValueError("expect matching nonempty binary outcome vectors")
    counts = Counter((int(a[i]), int(b[i])) for i in a)
    both, gain, loss, neither = [counts[k] for k in [(1, 1), (1, 0), (0, 1), (0, 0)]]
    n = len(a)
    d = gain + loss
    p = min(1.0, 2*sum(comb(d, k) for k in range(min(gain, loss)+1)) / 2**d)
    rng = random.Random(seed)
    diffs = [int(a[i])-int(b[i]) for i in a]
    boot = sorted(sum(rng.choices(diffs, k=n)) for _ in range(draws))
    def pct(q):
        x = q*(draws-1)
        i = int(x)
        val = boot[i]+(x-i)*(boot[min(i+1, draws-1)]-boot[i])
        return round(100*val/n, 6)
    return dict(n=n, both=both, gained=gain, lost=loss, neither=neither,
                net_pp=round(100*(gain-loss)/n, 6), lo_pp=pct(.025), hi_pp=pct(.975),
                degenerate=int(len(set(diffs)) == 1), exact_p=round(p, 8),
                discordance_upper95_pp=round(100*(1-.05**(1/n)), 6) if d == 0 else None)


def classify(check):
    status = check["status"]
    if status != "proof_compile_error":
        return status
    text = check.get("detail", "").lower()
    for category, fragments in [
        ("budget", ("heartbeats", "timeout", "maximum recursion depth", "stack overflow")),
        ("parse", ("unexpected token", "unexpected identifier", "unknown tactic", "expected token",
                   "unexpected end of input", "invalid field notation, type")),
        ("name", ("unknown identifier", "unknown constant", "unknown namespace", "invalid field")),
        ("premises", ("failed to synthesize", "typeclass instance problem", "synthesiz")),
        ("type", ("mismatch", "function expected", "failed to unify", "failed to elaborate")),
        ("open_goals", ("unsolved goals", "tactic", "failed", "no goals to be solved")),
    ]:
        if any(x in text for x in fragments):
            return category
    return "other_compile_error"
