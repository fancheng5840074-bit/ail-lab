"""Non-scoring T2 checks of the SAME files. One serial pass, no edits or retries."""
import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import tempfile
import time

from .. import freeze, validator as t2
from . import case, details, inventory as iv, judge, packet, replay, report, run


def selected(records):
    """Accepted submissions and abnormal compiler/checker runs, never ordinary failures."""
    return [k for k, r in records.items() if r["compiler_calls"] and
            (r["status"] == "verified" or r["status"] in details.INFRA)]


def audit_clock(clock, source, dest, rows):
    """Cross-check the wall-clock record from the published PowerShell run."""
    plan, pin = run.load_plan()
    if (clock["plan_sha256"] != pin or clock["run_id"] != plan["run_id"]
            or clock["formal_checks_sha256"] != iv.sha(source / "checks.jsonl")
            or clock["serial_ledger_sha256"] != iv.sha(dest)
            or clock["serial_attempts"] != len(rows) or clock["separate_review_affects_scores"]
            or clock["serial_statuses"] != Counter(r["fresh"]["status"] for r in rows)
            or clock["serial_first_errors"] != Counter(details.first_error(r["fresh"]) for r in rows)
            or clock["serial_elapsed_sum_s"] != round(sum(r["fresh"]["seconds"] for r in rows), 3)):
        raise ValueError("timing record does not match the two ledgers")

    def interval(name):
        entry = clock[name]
        start, end = [datetime.fromisoformat(entry[k]).timestamp() for k in ("start_utc", "end_utc")]
        if end - start != entry["elapsed_s"] or end < start:
            raise ValueError(("wall time", name))
        return start, end

    start, end = interval("budget_through_serial_checks")
    first, last = interval("formal_run_including_archive")
    serial, finish = interval("separate_serial_review")
    deadline = datetime.fromisoformat(clock["deadline_utc"]).timestamp()
    times = json.loads((source / "validation.json").read_bytes())["checker_times"]
    if not (start <= first <= last <= serial <= finish == end <= deadline
            and deadline - start == clock["machine_cap_s"] == plan["budget"]["machine_seconds"]
            and clock["serial_elapsed_sum_s"] <= finish - serial + 1
            and all(first <= t["start_utc_s"] <= last and
                    t["start_utc_s"] + t["validation_s"] <= last + 1 for t in times)):
        raise ValueError("inconsistent run boundaries or deadline")


def audit(source, dest):
    data = case.load(source)
    logged = data[-1]
    rows = packet.read(dest)
    keys = selected(logged)
    if [tuple(r[k] for k in report.KEY) for r in rows] != keys:
        raise ValueError("wrong diagnostic subset or duplicate")
    for k, r in zip(keys, rows, strict=True):
        original = logged[k]
        fresh = r["fresh"]
        case.recover(data, k)
        if (r["original_status"] != original["status"] or r["original_exit"] != original.get("exit_code")
                or any(fresh[f] != original[f] for f in ("id", "formal_sha256", "target", "candidate_sha256"))
                or (original["status"] == "verified" and fresh["status"] != "verified")):
            raise ValueError((k, "diagnostic evidence changed"))
    timing = dest.with_name("timing.json")
    if timing.exists():
        audit_clock(json.loads(timing.read_bytes()), source, dest, rows)
    print("unchanged inputs", len(keys), "fresh statuses", dict(Counter(r["fresh"]["status"] for r in rows)))


def run_once(source, dest, scratch, deadline):
    plan, _ = run.load_plan()
    if not 0 < deadline - time.time() <= plan["budget"]["machine_seconds"]:
        raise ValueError("missing or expired machine budget")
    data = case.load(source)
    keys = selected(data[-1])
    print("submissions for serial diagnosis", len(keys), flush=True)
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch) as d, dest.open("xb") as out:
        rt = judge.runtime(Path(d).resolve(), until=deadline)
        for key in keys:
            if time.time() >= deadline:
                raise TimeoutError("machine deadline")
            code, sub, evidence = case.recover(data, key)
            old = evidence["check"]
            if old["status"] == "verified":
                fresh = replay.one(rt, (key, code, sub, old))
            else:
                fresh = t2.evaluate(rt, *sub)
            if fresh.get("candidate_sha256") != old["candidate_sha256"]:
                raise ValueError((key, "not the original submission"))
            row = dict(zip(report.KEY, key, strict=True), original_status=old["status"],
                       original_exit=old.get("exit_code"), fresh=fresh)
            out.write(freeze.encode(row) + b"\n")
            out.flush()
            print(*key, old["status"], fresh["status"], fresh.get("exit_code"), fresh["seconds"], flush=True)
    audit(source, dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=iv.HERE / "results")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--scratch", type=Path)
    parser.add_argument("--deadline-file", type=Path, help="same deadline.txt as the T4 runner")
    args = parser.parse_args()
    if args.out is None:
        audit(args.source, args.source / "cold.jsonl")
    elif not args.scratch or not args.deadline_file:
        parser.error("for Lean checks give a separate output file, scratch directory and deadline file")
    else:
        run_once(args.source, args.out, args.scratch, float(args.deadline_file.read_text(encoding="ascii")))
