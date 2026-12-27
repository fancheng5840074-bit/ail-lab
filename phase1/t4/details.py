"""Descriptive diagnostics for a completed T4 ledger. No new proof attempts."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import gzip
import json
from pathlib import Path
import re
from statistics import mean

from . import contexts as cx, diagnostics as dx, inventory as iv, packet, plot, report
from .audit import write_csv
from .run import load_plan

STAGES = ("top50", "present", "eligible", "shown", "count_only", "characters_only")
INVENTORY = iv.HERE / "results/audit"
INFRA = {"environment_error", "inspector_error", "timeout", "task_timeout", "template_compile_error"}


def pack(names, *, count=None, cap=None):
    """Replay the order and whole-name budget independently, without labels."""
    out = []
    for name in names:
        if count is not None and len(out) >= count:
            break
        if cap is not None:
            if len(name) > cap:
                continue
            cap -= len(name)
        out.append(name)
    return out


def stages(ctx, mask, lookup, config):
    raw = ctx["pool"]
    why = dict(zip(raw, ctx["reasons"], strict=True))
    found = [n for n in raw if mask[lookup[n]] > 0]
    eligible = [n for n in raw if why[n] in {"ok", "count", "length"}]
    shown = pack(eligible, count=config["max_items"], cap=config["cap"])
    if (len(why) != 50 or len(raw) != 50 or shown != ctx["theorem_args"] or shown != ctx["shown"]
            or [n for n in raw if why[n] == "ok"] != shown
            or not all(mask[lookup[n]] == 2 for n in eligible)):
        raise ValueError((ctx["id"], ctx["method"], "inconsistent selection"))
    # The last two conditions are post-hoc ranking diagnostics only.
    return (raw, found, eligible, shown, pack(eligible, count=config["max_items"]),
            pack(eligible, cap=config["cap"]))


def funnel(contexts, config):
    masks = iv.read_inventory(INVENTORY)
    lookup = json.loads(gzip.decompress((INVENTORY / "lookup.json.gz").read_bytes()))
    bank = cx.ranks()
    labels = dx.groups()
    rows = []
    for method, name in cx.FROM_T3.items():
        groups = defaultdict(list)
        for task, group in labels.items():
            ctx = contexts[task, method]
            if ctx["pool"] != bank[task, name, False][:50]:
                raise ValueError((task, method, "unexpected T3 ranking"))
            for stage, names in zip(STAGES, stages(ctx, masks[task], lookup, config), strict=True):
                recall, covered = dx.rating(names, group)
                groups[stage].append((task, len(names), recall, covered))
        for stage in STAGES:
            records = groups[stage]
            ids = [i for i, _, _, covered in records if covered]
            rows.append(dict(method=method, stage=stage, tasks=len(records),
                             positions=sum(r[1] for r in records),
                             macro_recall=round(mean(r[2] for r in records), 8),
                             covered=len(ids), covered_ids=" ".join(ids)))
    return rows


def first_error(check):
    """First visible error in T2's retained output. Earlier backtracking is hidden."""
    if check["status"] != "proof_compile_error":
        return check["status"]
    # Lean emits both "error:" and named diagnostics such as
    # "error(lean.synthInstanceFailed):". Do not count a later fallback instead.
    text = check.get("detail", "")
    hit = re.search(r"\berror(?:\([^) \n]+\))?:[ \t]*(.*)", text)
    message = hit[1].strip().lower() if hit else ""
    if message.endswith("nested error:"):
        message += " " + text[hit.end():].lstrip().partition("\n")[0].lower()
    if "failed to synthesize" in message or "typeclass instance" in message:
        return "missing_instance"
    if "invalid `grind` theorem" in message:
        return "grind_rule_rejected"
    if "heartbeats" in message or "(deterministic) timeout" in message:
        return "lean_heartbeats"
    if "maximum recursion depth" in message or "stack overflow" in message:
        return "lean_depth"
    if "grind" in message and "failed" in message:
        return "grind_failed"
    if "unsolved goals" in message:
        return "unsolved"
    if "unknown identifier" in message or "unknown constant" in message:
        return "unknown_name"
    return "other_error" if message else "no_visible_error"


def failures(checks, engines):
    groups = defaultdict(list)
    for (i, method, attempt), check in checks.items():
        case = (method, engines[attempt - 1], first_error(check), check.get("exit_code"))
        groups[case].append(i)
    return [dict(method=m, engine=e, visible=why, exit_code=code, n=len(ids), ids=" ".join(ids))
            for (m, e, why, code), ids in groups.items()]


def sensitivities(contexts, checks, engines):
    rows = []
    for (i, method), ctx in contexts.items():
        if method in cx.METHODS:
            continue
        parent, variant = method.rsplit("_", 1)
        if variant not in ("drop", "mask"):
            raise ValueError("unknown sensitivity")
        base = contexts[i, parent]
        old = base["shown"]
        new = ctx["shown"]
        removed = [n for n in old if n not in new]
        added = [n for n in new if n not in old]
        if variant == "drop" and (removed != ctx["removed"] or list(map(len, old)) != list(map(len, new))):
            raise ValueError("removal or slot length mismatch")
        def result(m):
            return [checks[i, m, k + 1]["status"] for k in range(len(engines))]
        before, after = result(parent), result(method)
        rows.append(dict(id=i, method=method, parent=parent, reason=ctx.get("reason", "masked_query"),
                         top50_retained=(len(set(base["pool"]) & set(ctx["pool"])) if variant == "mask"
                                         else None),
                         n_before=len(old), n_after=len(new), retained=len(old)-len(removed),
                         identical_order=int(old == new),
                         chars_before=sum(map(len, old)), chars_after=sum(map(len, new)),
                         removed=" ".join(removed), added=" ".join(added),
                         verified_before=int("verified" in before), verified_after=int("verified" in after),
                         before=" ".join(before), after=" ".join(after)))
    return rows


def resources(folder, checks, plan, pin):
    meta = json.loads((folder / "validation.json").read_bytes())
    if meta["plan_sha256"] != pin:
        raise ValueError("manifest mismatch")
    pre = json.loads((iv.HERE / "results/preflight.json").read_bytes())
    audit = json.loads((INVENTORY / "inventory.json").read_bytes())
    timing = meta["checker_times"]
    templates = packet.read(folder / "templates.jsonl")
    start = timing[0]["start_utc_s"]
    stop = timing[-1]["start_utc_s"] + timing[-1]["validation_s"]
    results = dict(availability_s_before_run=audit["elapsed_s"], tactic_preflight_s=pre["elapsed_s"],
                   model_calls=0, model_tokens=0, model_download_bytes=0, generation_fees=0,
                   live_retrieval_calls=0, wall_cap_s=plan["budget"]["machine_seconds"],
                   parallel_tasks=plan["check"]["jobs"], lean_threads=plan["check"]["lean_threads"],
                   packing_s=round(sum(r["elapsed_s"] for r in meta["packing"]), 4),
                   script_setup_s=round(sum(r["job_setup_s"] for r in timing), 6),
                   stages_wall_s=round(sum(r["validation_s"] for r in timing), 4),
                   first_to_last_validation_s=round(stop-start, 4),
                   template_compiles=len(templates),
                   template_sum_s=round(sum(r["seconds"] for r in templates), 4))
    total = {}
    for part in ("core", "diagnostic", "drop"):
        rows = [v for (_, m, _), v in checks.items() if
                ("diagnostic" if m == "P6" else "drop" if m == "P3_drop" else "core") == part]
        total[part] = dict(attempts=len(rows), compiles=sum(r["compiler_calls"] for r in rows),
                           inspections=sum(r["inspector_calls"] for r in rows),
                           candidate_sum_s=round(sum(r["seconds"] for r in rows), 4),
                           statuses=dict(sorted(Counter(r["status"] for r in rows).items())))
    results["stages"] = total
    # Each missing infrastructure outcome could only change its still-unsolved task.
    # This is a worst-case data-quality check, not a confidence interval.
    bounds = {}
    for method in cx.METHODS:
        solved = {i for (i, m, _), r in checks.items() if m == method and r["status"] == "verified"}
        affected = {i for (i, m, _), r in checks.items() if m == method and r["status"] in INFRA}
        bounds[method] = dict(solved=len(solved), affected=sorted(affected),
                              most_if_all_affected_solved=len(solved | affected))
    results["infrastructure_sensitivity"] = bounds
    return results


def export(folder, out):
    plan, pin = load_plan()
    contexts = packet.index(packet.read(folder / "contexts.jsonl.gz"))
    checks = packet.index(packet.read(folder / "checks.jsonl"), report.KEY)
    if set(checks) != {(*k, a) for k in contexts for a in range(1, len(plan["engines"]) + 1)}:
        raise ValueError("incomplete checks")
    out.mkdir(parents=True, exist_ok=True)
    write_csv(out / "funnel.csv", funnel(contexts, plan["context"]))
    plot.draw(out)
    write_csv(out / "failure_modes.csv", failures(checks, plan["engines"]))
    write_csv(out / "sensitivity.csv", sensitivities(contexts, checks, plan["engines"]))
    costs = resources(folder, checks, plan, pin)
    (out / "resources.json").write_bytes((json.dumps(costs, indent=2, sort_keys=True) + "\n").encode())


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, default=iv.HERE / "results")
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    export(args.source, args.out)
