"""Recover one submitted T4 file and its evidence by problem, method and attempt.

Offline. Does not execute Lean, edit a score or require the Mathlib corpus.
"""
import argparse
import json
from pathlib import Path

from .. import validator as t2
from . import inventory as iv, packet, proofs, report


def load(source):
    return (t2.tasks(), packet.index(packet.read(source / "contexts.jsonl.gz")),
            *(packet.index(packet.read(source / name), report.KEY)
              for name in ("attempts.jsonl", "proofs.jsonl.gz", "checks.jsonl")))


def recover(data, key):
    tasks, contexts, attempts, terms, checks = data
    problem, method, number = key
    task, ref = tasks[problem]
    ctx = contexts[problem, method]
    job, proof, check = attempts[key], terms[key]["proof"], checks[key]
    engines = list(proofs.POLICIES)
    if (number not in range(1, 1 + len(engines)) or job["engine"] != engines[number - 1]
            or proof != proofs.POLICIES[job["engine"]](ctx["theorem_args"])):
        raise ValueError("proof does not match the archived intervention")
    report.verify_check(check, job, proof, task, ref)
    sub = dict(id=problem, formal_sha256=ref["formal_sha256"], proof=proof)
    code = t2.fill(task["formal_statement"], ref, sub)
    return code, (task, ref, sub), dict(attempt=job, context=ctx, check=check)


def save(name, code):
    if name.suffix != ".lean":
        raise ValueError("expected a new .lean file")
    name.parent.mkdir(parents=True, exist_ok=True)
    with name.open("xb") as f:
        f.write(code.encode())


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("id", help="e.g. 011 or mathlibmpr_011")
    p.add_argument("method", help="e.g. P3, P3_rerank, P3_drop")
    p.add_argument("attempt", type=int, choices=(1, 2))
    p.add_argument("--source", type=Path, default=iv.HERE / "results")
    p.add_argument("--export", type=Path, help="write the original submitted .lean file")
    p.add_argument("--json", action="store_true", help="all names, exclusion reasons and checker record")
    args = p.parse_args()
    problem = "mathlibmpr_" + args.id.zfill(3) if args.id.isdigit() else args.id
    key = (problem, args.method, args.attempt)
    data = load(args.source)
    if key not in data[-1]:
        p.error(f"no such check: {key}")
    code, _, details = recover(data, key)
    job, ctx, check = (details[k] for k in ("attempt", "context", "check"))
    if args.export:
        if not check["compiler_calls"]:
            p.error("no file was submitted to Lean")
        save(args.export, code)
    if args.json:
        print(json.dumps(details, indent=2, ensure_ascii=False))
        return
    print(*key, job["engine"], check["status"], f'{check["seconds"]}s')
    print(check["target"], check.get("candidate_sha256", "no file"))
    print("pool", len(ctx["pool"]), "shown", len(ctx["shown"]), "characters", sum(ctx["slot_costs"]))
    for name in ctx["shown"]:
        print(f'  {ctx["pool"].index(name)+1:>2}  {name}')
    if check["status"] == "verified":
        print(report.attribution(check, ctx, job))
    else:
        print(check.get("detail") or f'exit code {check.get("exit_code")}')


if __name__ == "__main__":
    main()
