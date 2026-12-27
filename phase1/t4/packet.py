"""Build proof-input packets and replayable logs. Only a proof prompt enters generation."""
from __future__ import annotations

import gzip
import json

from .. import freeze, validator as t2
from . import contexts as cx, inventory as iv
from .proofs import automatic


def read(path):
    with (gzip.open if path.suffix == ".gz" else open)(path, "rb") as stream:
        return [json.loads(line) for line in stream]


def save(path, items):
    raw = freeze.lines(items)
    path.write_bytes(gzip.compress(raw, mtime=0) if path.suffix == ".gz" else raw)


def index(rows, keys=("id", "method")):
    result = {}
    for r in rows:
        key = tuple(r[k] for k in keys)
        if key in result:
            raise ValueError("duplicate " + str(key))
        result[key] = r
    return result


def primary(catalog, masks, tasks, config):
    cap, k = config["cap"], config["max_items"]
    pool = cx.ranks()
    for key in tasks:
        yield from catalog.main(key, masks[key], pool, cap, k)
    yield from catalog.masked("mathlibmpr_027", masks["mathlibmpr_027"], pool, cap, k)


def oracle(catalog, masks, tasks, config):
    # Isolated P6 adapter. No other context depends on group labels.
    from .diagnostics import diagnostic, groups
    labels = groups()
    for key in tasks:
        yield diagnostic(catalog, key, masks[key], labels[key], config["cap"], config["max_items"])


def candidates_to_remove(ctx, checks, *, fallback=False):
    """Prefer a direct theorem dependency, then a proof-only transitive hit.

    A diagnostic fallback in the absence of a verified proof is explicitly
    distinguished from dependency-based attribution.
    """
    for mode in ("direct", "transitive"):
        hits = set()
        for check in checks:
            if check["status"] != "verified":
                continue
            trace = check["trace"]
            if mode == "direct":
                hits.update(set(check["direct_dependencies"])-set(trace["type_direct"]))
            else:
                hits.update(set(trace["proof_closure_hits"])-set(trace["type_closure_hits"]))
        for name in ctx["theorem_args"]:
            if name in hits:
                return [name], mode
    if fallback and ctx["theorem_args"]:
        return ctx["theorem_args"][:1], "first_theorem"
    return [], "none"


def ablate(catalog, mask, ctx, removed, reason, cap):
    task = ctx["id"]
    method = ctx["method"] + "_drop"
    original = ctx["shown"]
    names = catalog.replacements(task, method, mask, original, removed, cap)
    result = catalog.packet(task, method, mask, names, pool=names, reasons=["ok"]*len(names), cap=cap)
    result.update(removed=removed, reason=reason, parent=ctx["method"])
    return result


def snapshot(catalog, packets):
    keys = sorted({n for ctx in packets for n in ctx["shown"]})
    return [dict(name=n, **catalog.doc[n]) for n in keys]


def prepare(catalog, config, folder, *, mode, audit=None, previous=None):
    folder.mkdir(exist_ok=True, parents=True)
    audit = audit or (iv.HERE / "results/audit")
    meta = json.loads((audit/"inventory.json").read_bytes())
    if catalog.names_hash != meta["corpus_names_sha256"]:
        raise ValueError("inventory name order mismatch")
    masks = iv.read_inventory(audit)
    tasks = {r["id"]: r for r in iv.problems()}
    if mode == "core":
        packets = list(primary(catalog, masks, tasks, config))
    elif mode == "diagnostic":
        packets = list(oracle(catalog, masks, tasks, config))
    elif mode == "drop":
        packets = []
        originals = index(read(previous / "contexts.jsonl.gz"))
        checks = read(previous / "checks.jsonl")
        for key in tasks:
            base = originals[key, "P3"]
            judged = [r for r in checks if r["id"] == key and r["method"] == "P3"]
            if not judged:
                raise ValueError("missing P3 attempts")
            remove, why = candidates_to_remove(base, judged, fallback=key in config["drop_probes"])
            if remove:
                packets.append(ablate(catalog, masks[key], base, remove, why, config["cap"]))
    else:
        raise ValueError("unknown packet mode")
    index(packets)
    save(folder / "contexts.jsonl.gz", packets)
    save(folder / "signatures.jsonl.gz", snapshot(catalog, packets))
    return packets


def make_job(ctx, attempt, proof, reason=None):
    if not proof and not reason:
        raise ValueError("missing proof or failure code")
    return dict(id=ctx["id"], method=ctx["method"], attempt=attempt,
                proof=proof, proof_sha256=t2.digest(proof.encode()) if proof is not None else None,
                pool=ctx["pool"], reason=reason)


def tactic_jobs(packets):
    return [make_job(ctx, 1, automatic(ctx["theorem_args"])) for ctx in packets]


def save_ledger(folder, rows, engine, seed, run_id, costs=None):
    """Separately record submitted proofs, including all failed candidates."""
    steps = []
    proofs = []
    for r in rows:
        entry = {k: r[k] for k in ("id", "method", "attempt", "proof_sha256", "reason")}
        entry.update(engine=engine, seed=seed, run_id=run_id)
        if costs is not None:
            meta = costs[r["id"], r["method"]]
            if set(meta) & entry.keys():
                raise ValueError("cost metadata shadows a primary field")
            entry.update(meta)
        steps.append(entry)
        proofs.append(dict(id=r["id"], method=r["method"], attempt=r["attempt"], proof=r["proof"]))
    save(folder / "attempts.jsonl", steps)
    save(folder / "proofs.jsonl.gz", proofs)
