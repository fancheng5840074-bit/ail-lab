"""Validate the archived T1/T2 evidence and regenerate its summary offline."""
import argparse
from collections import Counter
import json
from pathlib import Path

if __package__:
    from . import validator as v
else:
    import validator as v


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def check_environment(folder, mode):
    env = json.loads((folder / f"{mode}_environment.json").read_bytes())
    require(env["mode"] == mode and env["lean_commit"] == v.PINS["lean_commit"], "Lean mismatch")
    require(env["timeout_s"] == v.TIMEOUT and env["lean_threads"] == v.SETTINGS["lean_threads"],
            "Process limits differ")
    if mode == "preflight":
        require(env["mathlib_olean_present"] and env["mathlib_commit"] == v.PINS["mathlib_commit"]
                and env["lake_manifest_sha256"] == v.PINS["lake_manifest_sha256"], "Mathlib mismatch")
        require(env["dependencies"] == {k: p["commit"] for k, p in v.PINS["dependencies"].items()},
                "Unexpected dependency revision")
    fixed = {"Inspect.lean", "validator.py", "config.json", "environment.json", "freeze.py",
             "protocol.md", "fixtures/Task.lean", "fixtures/cases.json", "frozen/tasks.jsonl",
             "frozen/evaluation/manifest.json"}
    require(set(env["sha256"]) == fixed, "Incomplete environment record")
    for name, expected in env["sha256"].items():
        require(v.digest((v.ROOT / name).read_bytes()) == expected, f"Input changed: {name}")
    return env


def audit(folder):
    tasks = v.tasks()
    check_environment(folder, "controls")
    check_environment(folder, "preflight")
    controls = v.read_rows(folder / "checks.jsonl")
    cases = json.loads((v.DEV / "cases.json").read_bytes())
    require(len(cases) == len(controls) == 16, "Expected exactly 16 development cases")
    dev_sha = v.digest((v.DEV / "Task.lean").read_bytes())
    allowed = set(v.SETTINGS["allowed_axioms"])
    for case, record in zip(cases, controls, strict=True):
        name = case["case"]
        require(record["case"] == name and record["matched"] and record["formal_sha256"] == dev_sha
                and record["status"] == record["expected"] == case["expected"], f"Control failed: {name}")
        if record["status"] == "verified":
            require(record["replayed"] and set(record["axioms"]) <= allowed
                    and not record["local_axioms"] and not record["matching_imported_types"], name)
        if name in ("tactic_admit", "retained_sorry", "transitive_sorry"):
            require("sorryAx" in record["axioms"] and record["replayed"], name)
    preflight = v.read_rows(folder / "preflight.jsonl")
    require([row["id"] for row in preflight] == list(tasks), "Missing, duplicate or reordered tasks")
    by_id = {row["id"]: row for row in preflight}
    for key, (task, ref) in tasks.items():
        r = by_id[key]
        require(r["formal_sha256"] == ref["formal_sha256"] and r["target"] == ref["target_name"]
                and "candidate_sha256" not in r, f"Wrong task or answer: {key}")
        require(r["status"] not in ("verified", "pending"), f"Not a completed preflight: {key}")
        if r["status"] == "template_ok":
            require(r["stage"] == "inspect" and r["replayed"] and r["type_hash"]
                    and not r["imported_target"] and not r["matching_imported_types"]
                    and not r["local_axioms"] and "sorryAx" in r["axioms"]
                    and set(r["axioms"]) <= allowed | {"sorryAx"}, f"Bad replay: {key}")
            require(set(ref["imports"]) <= set(r["imports"]), f"Wrong imports: {key}")
            require(set(ref["auxiliary_names"]) <= set(r["related_declarations"]), f"Missing definitions: {key}")
        else:
            require(bool(r.get("detail") or r.get("matching_imported_types")), f"Missing diagnosis: {key}")

    example = json.loads((v.DEV / "negative_003.json").read_bytes())
    negative = json.loads((folder / "negative_003.json").read_bytes())
    row, ref = tasks["mathlibmpr_003"]
    expected = v.fill(row["formal_statement"], ref, example)
    require(negative["status"] == "forbidden_axiom" and negative["replayed"]
            and "sorryAx" in negative["axioms"] and negative["id"] == row["id"]
            and negative["formal_sha256"] == ref["formal_sha256"]
            and negative["candidate_sha256"] == v.digest(expected.encode())
            and negative["type_hash"] == by_id[row["id"]]["type_hash"], "Public negative control failed")
    summary = {
        "scope": "Templates and development controls only. No P0-P3 proof experiment.",
        "vsr": None, "tasks": len(tasks),
        "preflight_counts": dict(Counter(r["status"] for r in preflight)),
        "preflight_exceptions": {r["id"]: r["status"] for r in preflight if r["status"] != "template_ok"},
        "controls": dict(Counter(r["status"] for r in controls)),
        "controls_matching_expectation": len(controls),
        "public_003_placeholder": negative["status"],
        "source_hash": v.PINS["tasks_sha256"],
        "evidence_sha256": {s: v.digest((folder/s).read_bytes()) for s in [
            "preflight_environment.json", "controls_environment.json", "preflight.jsonl",
            "checks.jsonl", "negative_003.json"]},
    }
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dir", type=Path, default=v.ROOT / "results")
    p.add_argument("--write", action="store_true", help="Regenerate summary after a new run")
    args = p.parse_args()
    summary = audit(args.dir)
    path = args.dir / "summary.json"
    if args.write:
        v.write_json(path, summary)
    require(summary == json.loads(path.read_bytes()), "Summary or archived logs differ")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
