"""Recover a submitted file without generation. Recheck reviewed proofs using T2."""
from __future__ import annotations

import argparse
from pathlib import Path
import tempfile

from .. import validator as t2
from . import dev, inventory as iv, judge, packet, report, transfer

DEV = {"dev": dev.dev_pairs, "probe": lambda: {"dev_shift": dev.mathlib_probe()},
       "transfer": lambda: {"grid": transfer.example()}}


def files(folder, name):
    if name == "main":
        tasks = t2.tasks()
        jobs = packet.index(packet.read(folder/"attempts.jsonl"), report.KEY)
    else:
        tasks = DEV[name]()
        jobs = None
    terms = packet.read(folder/("jobs.jsonl" if name in {"dev", "probe"} else "proofs.jsonl.gz"))
    checks = packet.index(packet.read(folder/"checks.jsonl"), report.KEY)
    if packet.index(terms, report.KEY).keys() != checks.keys():
        raise ValueError("missing checks")
    for item in terms:
        key = judge.proof_key(item)
        row, ref = tasks[item["id"]]
        proof = item["proof"]
        check = checks[key]
        report.verify_check(check, item if jobs is None else jobs[key], proof, row, ref)
        if check["status"] == "verified":
            sub = dict(id=row["id"], formal_sha256=ref["formal_sha256"], proof=proof)
            source = t2.fill(row["formal_statement"], ref, sub)
            yield key, source, (row, ref, sub), check


def one(rt, entry):
    key, _, request, archived = entry
    fresh = t2.evaluate(rt, *request)
    for k in ("status", "replayed", "target", "formal_sha256", "candidate_sha256",
              "imports", "type_hash", "direct_dependencies", "axioms", "matching_imported_types",
              "local_axioms", "imported_target"):
        if fresh.get(k) != archived[k]:
            raise ValueError((key, k, fresh.get("status"), fresh.get("detail", "")[:500]))
    print(*key, "T2 verified", fresh["seconds"], flush=True)
    return fresh


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--group", choices=[*DEV, "main"], default="main")
    p.add_argument("--source", type=Path)
    p.add_argument("--export", type=Path)
    p.add_argument("--check-reviewed", action="store_true")
    p.add_argument("--scratch", type=Path)
    args = p.parse_args()
    folder = args.source or iv.HERE/"results"
    if args.group != "main":
        folder = folder/args.group
    all_files = list(files(folder, args.group))
    print(len(all_files), "verified submissions in archive", flush=True)
    if args.export:
        args.export.mkdir(exist_ok=True, parents=True)
        for (i, m, n), source, _, _ in all_files:
            if not (i+m).replace("_", "").isalnum() or type(n) is not int:
                raise ValueError("bad filename")
            (args.export / f"{i}_{m}_{n}.lean").write_bytes(source.encode())
    if args.check_reviewed and all_files:
        if not args.scratch:
            p.error("--scratch directory required")
        args.scratch.mkdir(exist_ok=True, parents=True)
        with tempfile.TemporaryDirectory(dir=args.scratch) as d:
            rt = judge.runtime(Path(d).resolve())
            for entry in all_files:
                one(rt, entry)


if __name__ == "__main__":
    main()
