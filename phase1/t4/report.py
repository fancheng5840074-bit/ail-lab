"""Score fixed T4 ledgers. A missing attempt is an archive error, never a smaller denominator."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import mean

from .. import validator as t2
from . import contexts as cx, diagnostics as dx, inventory as iv, packet, proofs
from .audit import write_csv

KEY = ("id", "method", "attempt")


def verify_check(r, job, proof, row, ref):
    """Validate accounting and binding. Actual kernel verification happens in T2."""
    if ((r["target"], r["formal_sha256"]) != (ref["target_name"], ref["formal_sha256"])
            or r["proof_sha256"] != job["proof_sha256"]
            or r["status"] in ("pending", "template_ok")
            or r["compiler_calls"] not in (0, 1) or r["inspector_calls"] not in (0, 1)
            or r["inspector_calls"] > r["compiler_calls"] or r["seconds"] < 0):
        raise ValueError("attempt/check binding")
    if proof is None:
        if (not job["reason"] or job["proof_sha256"] is not None or r["compiler_calls"]
                or r["status"] == "verified" or
                (r["stage"] != "template" and r["status"] != job["reason"])):
            raise ValueError("missing proof must be counted as unresolved")
        return
    if t2.digest(proof.encode()) != job["proof_sha256"] or job.get("reason") is not None:
        raise ValueError("submitted proof digest mismatch")
    if r["compiler_calls"]:
        sub = dict(id=row["id"], formal_sha256=ref["formal_sha256"], proof=proofs.guard(proof))
        src = t2.fill(row["formal_statement"], ref, sub)
        if t2.digest(src.encode()) != r["candidate_sha256"]:
            raise ValueError("candidate file digest mismatch")
    if r["status"] == "verified":
        if not (r["stage"] == "inspect" and r["inspector_calls"] == 1 and r["replayed"]
                and not r["local_axioms"] and not r["matching_imported_types"]
                and not r["imported_target"] and set(r["axioms"]) <= set(t2.SETTINGS["allowed_axioms"])
                and r["imports"] == list(iv.imports(row)) and "trace" in r):
            raise ValueError("incomplete success evidence")


def verified_names(r, names):
    if r["status"] != "verified":
        return [], [], []
    trace = r["trace"]
    direct = set(r["direct_dependencies"])
    proof = set(trace["proof_closure_hits"])
    goal = set(trace["type_closure_hits"])
    items = set(names)
    if not (items & direct <= proof and (proof | goal) <= items):
        raise ValueError("inconsistent dependency trace")
    return ([n for n in names if n in direct], [n for n in names if n in proof and n not in direct],
            [n for n in names if n in goal])


def attribution(r, ctx, job):
    """Dependencies of a proof term may also be present in the goal type."""
    method = job["engine"]
    shown = ctx["theorem_args"] if method == "automation" else ctx["shown"]
    direct, secondary, goal = verified_names(r, ctx["pool"])
    return {**{k: r[k] for k in KEY}, "engine": method, "verified": int(r["status"] == "verified"),
            "displayed": len(shown), "direct": " ".join(n for n in direct if n in shown),
            "indirect": " ".join(n for n in secondary if n in shown),
            "goal_closure": " ".join(n for n in goal if n in shown),
            "direct_outside_display": " ".join(n for n in direct if n not in shown),
            "direct_theorems": " ".join(n for n in direct if n in ctx["theorem_args"])}


def table(folder, plan):
    tasks = t2.tasks()
    labels = dx.groups()
    contexts = packet.index(packet.read(folder / "contexts.jsonl.gz"))
    attempts = packet.index(packet.read(folder / "attempts.jsonl"), KEY)
    checks = packet.index(packet.read(folder / "checks.jsonl"), KEY)
    terms = packet.index(packet.read(folder / "proofs.jsonl.gz"), KEY)
    core = [(i, m) for i in tasks for m in cx.METHODS]
    diagnostics = [("mathlibmpr_027", m+"_mask") for m in ("P3", "P3_rerank")]
    drops = [(i, "P3_drop") for i in tasks if (i, "P3_drop") in contexts]
    if set(contexts) != set(core + diagnostics + drops):
        raise ValueError("expected all 8 arms, 50 IDs and two separate mask checks")
    keys = {(i, m, a) for (i, m) in contexts for a in range(1, 1+len(plan["engines"]))}
    if not (set(checks) == set(attempts) == set(terms) == keys):
        raise ValueError("unaccounted proof attempt or missing check")
    detail, attribution_rows = [], []
    for key in core + diagnostics + drops:
        i, method = key
        context, group = contexts[key], labels[i]
        data = dict(id=i, method=method, pool_n=len(context["pool"]),
                    shown_n=len(context["shown"]), tactic_n=len(context["theorem_args"]),
                    context_cost=sum(context["slot_costs"]))
        for level, names in [("pool", context["pool"]), ("shown", context["shown"]),
                             ("tactic", context["theorem_args"])]:
            data[level+"_recall"], data[level+"_covered"] = dx.rating(names, group)
        data.update(compiles=0, inspections=0, check_s=0., allocated_generation_s=0.,
                    input_tokens=0, output_tokens=0, solved=0)
        for num, engine in enumerate(plan["engines"], 1):
            a = (*key, num)
            attempt, check, proof = attempts[a], checks[a], terms[a]["proof"]
            if (attempt["engine"] != engine or attempt["run_id"] != plan["run_id"]
                    or attempt["seed"] != plan["seed"]):
                raise ValueError("run identity changed")
            if engine == "automation" and proof != proofs.automatic(context["theorem_args"]):
                raise ValueError("tactic script differs from policy")
            verify_check(check, attempt, proof, *tasks[i])
            data[engine] = check["status"]
            data[engine+"_category"] = dx.classify(check)
            data["solved"] |= int(check["status"] == "verified")
            data["compiles"] += check["compiler_calls"]
            data["inspections"] += check["inspector_calls"]
            data["check_s"] += check["seconds"]
            for k in ("input_tokens", "output_tokens", "allocated_generation_s"):
                data[k] += attempt.get(k, 0)
            attribution_rows.append(attribution(check, context, attempt))
        data["check_s"] = round(data["check_s"], 4)
        detail.append(data)
    return detail, attribution_rows


def aggregate(rows, engines):
    # The same 50 IDs in upstream order for every comparison. No masks or
    # leave-one-out trials contribute to the main endpoint.
    stats, success = [], {}
    for method in cx.METHODS:
        arm = [r for r in rows if r["method"] == method]
        success[method] = {r["id"]: r["solved"] for r in arm}
        if len(arm) != 50 or len(success[method]) != 50:
            raise ValueError("incomplete paired sample")
        solved = sum(success[method].values())
        row = dict(method=method, solved=solved, n=len(arm), vsr=solved/len(arm))
        for e in engines:
            row[e+"_solved"] = sum(r[e] == "verified" for r in arm)
        for level in ("pool", "shown", "tactic"):
            row[level+"_recall"] = round(mean(r[level+"_recall"] for r in arm), 8)
            row[level+"_covered"] = sum(r[level+"_covered"] for r in arm)
        for cover, solve in [(1,1), (1,0), (0,1), (0,0)]:
            row[f"shown{cover}_verified{solve}"] = sum(
                (r["shown_covered"], r["solved"]) == (cover, solve) for r in arm)
        for k in ("shown_n", "tactic_n", "context_cost", "input_tokens", "output_tokens",
                  "compiles", "inspections", "allocated_generation_s", "check_s"):
            row[k] = round(sum(r[k] for r in arm), 6)
        stats.append(row)
    pairs = [("P3", "P0"), ("P3", "P1"), ("P3", "P2_formal"), ("P3", "P2_informal"),
             ("P3", "P2_rrf60"), ("P3_rerank", "P3"), ("P6", "P3")]
    pairs += [(m, "P0") for m in cx.METHODS if m not in ("P0", "P3")]
    contrasts = []
    for a, b in pairs:
        add, lost = ([i for i in success[a] if success[a][i]-success[b][i] == delta] for delta in (1,-1))
        contrasts.append(dict(method=a, comparator=b, primary=int((a,b)==("P3","P0")),
                              **dx.paired(success[a], success[b]),
                              gained_ids=" ".join(add), lost_ids=" ".join(lost)))
    return stats, contrasts


def report(folder, out, plan):
    rows, attr = table(folder, plan)
    summary, paired = aggregate(rows, plan["engines"])
    failures = []
    for method in cx.METHODS:
        for e in plan["engines"]:
            cases = [r for r in rows if r["method"] == method]
            count = Counter(r[e+"_category"] for r in cases)
            for why, n in sorted(count.items()):
                failures.append(dict(method=method, engine=e, category=why, n=n,
                                     ids=" ".join(r["id"] for r in cases if r[e+"_category"] == why)))
    out.mkdir(exist_ok=True, parents=True)
    for name, data in {"per_task": rows, "attribution": attr, "summary": summary,
                       "paired": paired, "categories": failures}.items():
        write_csv(out / (name+".csv"), data)
    return summary, paired


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--plan", type=Path, default=iv.HERE/"plan.json")
    p.add_argument("--source", type=Path, default=iv.HERE/"results")
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    print(report(args.source, args.out, json.loads(args.plan.read_bytes()))[1][0])
