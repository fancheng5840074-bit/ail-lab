"""Recompute T4 inputs, cross-check actual jobs and reproduce every summary offline."""
from __future__ import annotations

import argparse
import gzip
import json
from pathlib import Path
import tempfile

from .. import freeze, validator as t2
from . import audit, contexts as cx, details, diagnostics as dx, inventory as iv
from . import packet, preflight, report, run, verify
from .verify import check

DECLARED = "299bdbccbe809e3a5f69937d6dc40298708f47bad94a28b719ae48108f31235f"


def confirm_preflight():
    pre = json.loads((iv.HERE / "results/preflight.json").read_bytes())
    groups = iv.group_ids(iv.problems())
    check(pre["source_sha256"] == iv.sha(iv.HERE / "preflight.py")
          and pre["policies_sha256"] == iv.sha(iv.HERE / "proofs.py"), "policy or preflight changed")
    for (mods, keys), record in zip(groups.items(), pre["groups"], strict=True):
        check(record["ids"] == keys and record["passed"]
              and record["sha256"] == t2.digest(preflight.development(mods).encode()), ("preflight", keys))


def contexts_and_controls(ctx, sigs, logs, config, *, corpus=False):
    masks = iv.read_inventory(details.INVENTORY)
    # The inventory groups tasks by imports. The experiment follows upstream task order.
    ids = [r["id"] for r in iv.problems()]
    ranks = cx.ranks()
    labels = dx.groups()
    catalog = None
    if corpus:
        catalog = cx.Catalog(len, names_only=True)
        manifest = json.loads((details.INVENTORY / "inventory.json").read_bytes())
        check(catalog.names_hash == manifest["corpus_names_sha256"], "wrong corpus")
        for part in (packet.primary, packet.oracle):
            for sample in part(catalog, masks, ids, config):
                key = sample["id"], sample["method"]
                check(sample == ctx[key], (key, "could not regenerate context"))
        check(packet.index(packet.snapshot(catalog, ctx.values()), ("name",)) == sigs, "name metadata")
    check(set(sigs) == {(n,) for x in ctx.values() for n in x["shown"]}, "extra or missing name")
    for (i, m), sample in ctx.items():
        raw, shown = sample["pool"], sample["shown"]
        why = sample["reasons"]
        check(len(raw) == len(set(raw)) == len(why) and shown == sample["theorem_args"]
              and shown == [n for n, r in zip(raw, why) if r == "ok"]
              and sample["slot_costs"] == list(map(len, shown))
              and sample["kinds"] == ["theorem"] * len(shown), (i, m, "ordered slots"))
        for name in shown:
            sig = sigs[name,]
            check(sig["name"] == sig["text"] == name and sig["kind"] == "theorem"
                  and 0 <= sig["index"] < len(masks[i]) and masks[i][sig["index"]] == 2,
                  (i, m, "unavailable", name))
        if m == "P6":
            check(raw == dx.reference(labels[i]), (i, "reference order"))
        elif m == "P0":
            check(not raw, (i, "nonempty P0"))
        elif m in ("P1", "P3_drop"):
            check(raw == shown and sample["slot_costs"] == ctx[i, "P3"]["slot_costs"],
                  (i, m, "unmatched slots"))
        else:
            tag = cx.FROM_T3[m.removesuffix("_mask")]
            check(raw == ranks[i, tag, m.endswith("_mask")][:50], (i, m, "wrong ranking"))
    for i in ids:
        base = ctx[i, "P3"]
        judged = [logs[i, "P3", attempt] for attempt in (1, 2)]
        removed, why = packet.candidates_to_remove(base, judged, fallback=i in config["drop_probes"])
        drop = ctx.get((i, "P3_drop"))
        check(bool(drop) == bool(removed), (i, "unexpected or missing removal"))
        if drop:
            check((removed, why) == (drop["removed"], drop["reason"]), (i, "wrong removal"))
            if corpus:
                check(drop == packet.ablate(catalog, masks[i], base, removed, why, config["cap"]),
                      (i, "unexpected replacement"))


def confirm_execution(source, plan, pin, contexts, logs):
    meta = json.loads((source / "validation.json").read_bytes())
    env = json.loads((iv.HERE.parent / "environment.json").read_bytes())
    dependencies = {k: v["commit"] for k, v in env["dependencies"].items()}
    check(meta["plan_sha256"] == pin, "wrong plan")
    check(all(r["validation_s"] > 0 for r in meta["checker_times"])
          and set(r["mode"] for r in meta["checker_times"]) == set(run.PARTS), "timings")
    templates = packet.read(source / "templates.jsonl")
    ordered = []
    for part, packing, config in zip(run.PARTS, meta["packing"], meta["check_environments"], strict=True):
        check(part == config["part"] == packing["mode"], "stage order")
        stage = [r for (_, m), r in contexts.items() if part ==
                 ("diagnostic" if m == "P6" else "drop" if m == "P3_drop" else "core")]
        ids = {r["id"] for r in stage}
        check({r["id"] for r in templates if r["mode"] == part} == ids, (part, "templates"))
        settings = config["runtime"]
        check(settings["dependencies"] == dependencies and settings["mathlib_olean_present"]
              and all(settings[k] == env[k] for k in ("lean_commit", "mathlib_commit", "lake_manifest_sha256"))
              and settings["timeout_s"] == plan["check"]["subprocess_timeout_s"]
              and settings["lean_threads"] == plan["check"]["lean_threads"], (part, "environment"))
        jobs = run.planned_jobs(stage)
        check(config["manifest"] == pin and config["parallel"] == plan["check"]["jobs"]
              and config["cap_s"] == plan["check"]["attempt_seconds"]
              and config["inspector"] == plan["pins"]["../Inspect.lean"]
              and config["validator"] == plan["pins"]["../validator.py"]
              and config["library"] == plan["pins"]["Library.lean"]
              and config["inputs"] == t2.digest(freeze.lines(jobs))
              and packing["packets"] == len(stage), (part, "input digest or budget"))
        ordered.extend(tuple(r[k] for k in report.KEY) for r in jobs)
    check(list(logs) == ordered, "check order")


def compare(source, *, corpus=False):
    plan, pin = run.load_plan()
    check(pin == DECLARED, "configuration differs from the frozen T4 run")
    confirm_preflight()
    stats = verify.verify(source)
    contexts = packet.index(packet.read(source / "contexts.jsonl.gz"))
    sigs = packet.index(packet.read(source / "signatures.jsonl.gz"), ("name",))
    logs = packet.index(packet.read(source / "checks.jsonl"), report.KEY)
    contexts_and_controls(contexts, sigs, logs, plan["context"], corpus=corpus)
    confirm_execution(source, plan, pin, contexts, logs)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        audit.export(details.INVENTORY, folder / "audit", corpus)
        report.report(source, folder, plan)
        details.export(source, folder)
        outputs = sorted(x for x in folder.rglob("*") if x.is_file())
        for x in outputs:
            expected = (details.INVENTORY / x.name if x.parent.name == "audit" else source / x.name)
            decode = gzip.decompress if x.suffix == ".gz" else bytes
            check(decode(x.read_bytes()) == decode(expected.read_bytes()), (x.name, "different output"))
    return dict(**stats, compared_files=len(outputs), regenerated_from_corpus=corpus)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=iv.HERE / "results")
    parser.add_argument("--corpus", action="store_true", help="also reproduce packing from the original JSONL")
    args = parser.parse_args()
    print(json.dumps(compare(args.source, corpus=args.corpus), indent=2))
