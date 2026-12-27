"""Prepare, run and archive the fixed local Lean proof search. No downloads."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import random
import time

from .. import freeze, validator as t2
from . import contexts as cx, inventory as iv, judge, packet, proofs, report

PARTS = ("core", "diagnostic", "drop")


def load_plan():
    path = iv.HERE / "plan.json"
    plan = json.loads(path.read_bytes())
    if (plan["seed"] != cx.SEED or plan["n"] != 50 or plan["engines"] != list(proofs.POLICIES)
            or plan["primary"] != ["P3", "P0"]
            or not 1 <= plan["context"]["max_items"] <= 50
            or not 1 <= plan["check"]["jobs"] <= 4
            or plan["budget"]["machine_seconds"] != 21600
            or plan["check"]["subprocess_timeout_s"] != t2.TIMEOUT):
        raise ValueError("unexpected protocol")
    for name, digest in plan["pins"].items():
        if iv.sha(iv.HERE/name) != digest:
            raise ValueError("code or data changed: " + name)
    return plan, iv.sha(path)


def prepare(root, part, plan):
    folder = root / part
    start = time.monotonic()
    catalog = cx.Catalog(len, names_only=True)
    prep_s = time.monotonic()-start
    packets = packet.prepare(catalog, plan["context"], folder, mode=part, previous=root/"core")
    elapsed = time.monotonic()-start
    print(part, "packets", len(packets), "seconds", round(elapsed, 2), flush=True)
    t2.write_json(folder/"packing.json", dict(mode=part, packets=len(packets),
                  elapsed_s=round(elapsed, 4), catalog_s=round(prep_s, 4),
                  contexts_sha256=iv.sha(folder/"contexts.jsonl.gz"),
                  signatures_sha256=iv.sha(folder/"signatures.jsonl.gz")))
    return packets


def planned_jobs(contexts):
    """Both attempts run, even following success. No Lean state crosses attempts."""
    jobs = []
    for engine in proofs.POLICIES:
        jobs.extend(packet.tactic_jobs(contexts, engine))
    grouped = {}
    for j in jobs:
        grouped.setdefault(j["id"], []).append(j)
    ordered = []
    for i, group in grouped.items():
        # Counterbalance prompt order. No score or label is available to this policy.
        random.Random(cx.seed_for(i, "attempt_order")).shuffle(group)
        ordered.extend(group)
    return ordered


def run_checks(root, part, plan, pin, until):
    folder = root / part
    ctx = packet.read(folder/"contexts.jsonl.gz")
    meta = json.loads((folder/"packing.json").read_bytes())
    if (iv.sha(folder/"contexts.jsonl.gz") != meta["contexts_sha256"]
            or iv.sha(folder/"signatures.jsonl.gz") != meta["signatures_sha256"]):
        raise ValueError("context digest mismatch")
    start = time.monotonic()
    jobs = planned_jobs(ctx)
    if not jobs or len(jobs) != len(plan["engines"])*len(ctx):
        raise ValueError("missing jobs")
    # Reject inconsistent generated files before starting a formal task.
    pairs = t2.tasks()
    for j in jobs:
        row, ref = pairs[j["id"]]
        t2.fill(row["formal_statement"], ref, dict(id=j["id"],
                formal_sha256=ref["formal_sha256"], proof=j["proof"]))
    prep = round(time.monotonic()-start, 6)
    packet.save_ledger(folder, jobs, plan["engines"], plan["seed"], plan["run_id"])
    rt = judge.runtime(root / "lean", until=until)
    run_start = time.time()
    try:
        judge.run(rt, jobs, pairs, folder, parallel=plan["check"]["jobs"],
                  cap=plan["check"]["attempt_seconds"], until=until, manifest=pin)
    finally:
        with (folder/"timings.jsonl").open("ab") as f:
            f.write(freeze.encode(dict(mode=part, job_setup_s=prep,
                    validation_s=round(time.time()-run_start, 4), start_utc_s=run_start)) + b"\n")


def archive(root, dest, plan, pin):
    dest.mkdir(parents=True, exist_ok=True)
    contexts, attempts, checks, terms, signatures = [], [], [], [], {}
    engine_meta, timings, templates, packing = [], [], [], []
    for part in PARTS:
        folder = root / part
        ctx = packet.read(folder/"contexts.jsonl.gz")
        contexts.extend(ctx)
        packing.append(json.loads((folder/"packing.json").read_bytes()))
        for s in packet.read(folder/"signatures.jsonl.gz"):
            if signatures.setdefault(s["name"], s) != s:
                raise ValueError("inconsistent metadata")
        metadata = json.loads((folder/"environment.json").read_bytes())
        if metadata["manifest"] != pin or metadata["inputs"] != t2.digest(freeze.lines(planned_jobs(ctx))):
            raise ValueError("mixed runs")
        engine_meta.append(dict(part=part, **metadata))
        attempts.extend(packet.read(folder/"attempts.jsonl"))
        checks.extend(packet.read(folder/"checks.jsonl"))
        terms.extend(packet.read(folder/"proofs.jsonl.gz"))
        timings.extend(packet.read(folder/"timings.jsonl"))
        templates.extend(dict(mode=part, **r) for r in packet.read(folder/"templates.jsonl"))
    for name, rows in [("contexts.jsonl.gz", contexts), ("attempts.jsonl", attempts),
                       ("checks.jsonl", checks), ("proofs.jsonl.gz", terms),
                       ("templates.jsonl", templates), ("signatures.jsonl.gz", signatures.values())]:
        packet.save(dest/name, rows)
    t2.write_json(dest/"validation.json", dict(plan_sha256=pin, packing=packing,
                  check_environments=engine_meta, checker_times=timings))
    report.report(dest, dest, plan)


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["prepare", "check", "archive", "all"])
    parser.add_argument("root", type=Path)
    parser.add_argument("--part", choices=PARTS, default="core")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    plan, pin = load_plan()
    if args.stage == "archive":
        archive(root, args.out or root/"archive", plan, pin)
        return
    root.mkdir(exist_ok=True, parents=True)
    timing = root / "deadline.txt"
    if not timing.exists():
        with timing.open("x", encoding="ascii") as f:
            f.write(str(time.time()+plan["budget"]["machine_seconds"]))
    until = float(timing.read_text())
    if not 0 < until-time.time() <= plan["budget"]["machine_seconds"]:
        raise TimeoutError("machine deadline")
    for part in PARTS if args.stage == "all" else [args.part]:
        if args.stage == "prepare" or (args.stage == "all" and not (root/part/"packing.json").exists()):
            prepare(root, part, plan)
        if args.stage in ("check", "all"):
            run_checks(root, part, plan, pin, until)
    if args.stage == "all":
        archive(root, args.out or root/"archive", plan, pin)


if __name__ == "__main__":
    cli()
