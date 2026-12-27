"""Independent standard-library recount. Does not import the runner, T2 checker or T3 scorer."""
import argparse
from collections import Counter
import csv
import gzip
import hashlib
import json
from math import comb
from pathlib import Path
import textwrap

HERE = Path(__file__).resolve().parent


def read(path):
    with (gzip.open if path.suffix == ".gz" else open)(path, "rb") as f:
        return list(map(json.loads, f))


def table(path):
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def keyed(rows, *columns):
    keys = {tuple(r[c] for c in columns): r for r in rows}
    if len(keys) != len(rows):
        raise ValueError("duplicate keys in ledger")
    return keys


def check(cond, label):
    if not cond:
        raise ValueError(str(label))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def route(ref, names):
    available = set(names)
    found = [int(bool(available.intersection(g["docs"]))) for g in ref]
    kinds = {g["kind"] for g in ref}
    return (sum(found)/len(found),
            int(any(all(hit for g, hit in zip(ref, found) if g["kind"] == k) for k in kinds)))


def verify(folder, plan_path=None):
    plan_blob = (plan_path or HERE / "plan.json").read_bytes()
    plan = json.loads(plan_blob)
    run = json.loads((folder / "validation.json").read_bytes())
    check(sha(plan_blob) == run["plan_sha256"]
          and all(x["manifest"] == sha(plan_blob) for x in run["check_environments"]),
          "wrong plan digest")
    frozen = HERE.parent/"frozen"
    arms = ["P0","P1","P2_formal","P2_informal","P2_rrf60","P3","P3_rerank","P6"]
    goals = {r["id"]:r["formal_statement"] for r in read(frozen/"tasks.jsonl")}
    refs = {r["id"]:r for r in read(frozen/"evaluation/metadata.jsonl")}
    labels = {r["id"]:r["premise_group"] for r in read(frozen/"evaluation/labels.jsonl")}
    check(len(goals)==len(refs)==len(labels)==50 and set(goals)==set(refs)==set(labels), "tasks")
    primary = {(task, m) for task in goals for m in arms}
    contexts = keyed(read(folder/"contexts.jsonl.gz"), "id", "method")
    masked = {("mathlibmpr_027", m+"_mask") for m in ["P3","P3_rerank"]}
    deleted = {k for k in contexts if k[0] in goals and k[1]=="P3_drop"}
    check(set(contexts) == primary | masked | deleted, "wrong arms")
    check(all((i, "P3_drop") in deleted for i in plan["context"]["drop_probes"]
              if contexts[i, "P3"]["theorem_args"]), "missing removal probe")
    keys = ("id", "method", "attempt")
    logs = keyed(read(folder/"checks.jsonl"), *keys)
    attempts = keyed(read(folder/"attempts.jsonl"), *keys)
    terms = keyed(read(folder/"proofs.jsonl.gz"), *keys)
    engines = plan["engines"]
    check(set(logs)==set(terms)==set(attempts)=={(*k,a) for k in contexts
           for a in range(1,len(engines)+1)}, "unpaired logs")
    scores = keyed(table(folder/"per_task.csv"), "id", "method")
    check(scores.keys()==contexts.keys(), "score IDs")
    libs = {n: x for (n,), x in keyed(read(folder/"signatures.jsonl.gz"), "name").items()}
    ok = set()
    verified = 0
    for (i, m, a), row in logs.items():
        job = attempts[i,m,a]
        src = goals[i].encode()
        ref = refs[i]
        proof = terms[i,m,a]["proof"]
        check(job["engine"] == engines[a-1] and job["run_id"] == plan["run_id"]
              and job["seed"] == plan["seed"], (i,m,a,"identity"))
        check(row["target"]==ref["target_name"] and row["formal_sha256"]==sha(src)
              and ref["formal_sha256"]==sha(src), (i,m,"goal"))
        check(scores[i,m][job["engine"]]==row["status"], (i,m,"status"))
        check(row["status"] not in ("pending", "template_ok")
              and row["inspector_calls"] in (0, 1) and row["compiler_calls"] in (0, 1)
              and row["inspector_calls"] <= row["compiler_calls"]
              and (row["compiler_calls"] or row["stage"] == "template"), (i,m,a,"calls"))
        check(row["proof_sha256"]==job["proof_sha256"]==(sha(proof.encode()) if proof else None),
              (i,m,a,"term"))
        if row["compiler_calls"]:
            hole = ref["hole"]
            left, right = hole["start_byte"], hole["end_byte"]
            check(proof and src[left:right]==b"sorry", (i,m,"hole"))
            body = "(\n"+textwrap.indent(proof.strip(),"  ")+"\n)"
            check(row["candidate_sha256"]==sha(src[:left]+body.encode()+src[right:]),
                  (i,m,"file"))
        if row["status"]=="verified":
            check(proof and row["compiler_calls"]==row["inspector_calls"]==1
                  and row["replayed"] and not row["imported_target"] and not row["local_axioms"]
                  and not row["matching_imported_types"] and row["imports"]==["Init",*ref["imports"]]
                  and set(row["axioms"]) <= {"propext","Quot.sound","Classical.choice"},
                  (i,m,"evidence"))
            ok.add((i,m))
            verified += 1
    scores_by_arm = {}
    for (i,m), ctx in contexts.items():
        r = scores[i,m]
        check(int(r["solved"]) == ((i,m) in ok), (i,m,"any verified"))
        shown = ctx["shown"]
        check(len(shown)==len(set(shown))<=plan["context"]["max_items"] and
              [n for n in shown if libs[n]["kind"]=="theorem"]==ctx["theorem_args"]==shown and
              [libs[n]["cost"] for n in shown]==ctx["slot_costs"]==list(map(len,shown)) and
              sum(ctx["slot_costs"])<=plan["context"]["cap"], (i,m,"packing"))
        check(len(ctx["pool"]) == len(ctx["reasons"]) == len(set(ctx["pool"])) and
              shown == [n for n, why in zip(ctx["pool"], ctx["reasons"]) if why == "ok"]
              and (m != "P0" or not ctx["pool"]), (i, m, "shown order"))
        for key,col in (("pool","pool"),("shown","shown"),("theorem_args","tactic")):
            recall, cover = route(labels[i], ctx[key])
            check(abs(float(r[col+"_recall"])-recall)<1e-10 and int(r[col+"_covered"])==cover,
                  (i,m,col))
        if m == "P1":
            orig = contexts[i,"P3"]
            check(ctx["kinds"]==orig["kinds"] and ctx["slot_costs"]==orig["slot_costs"]
                  and not set(shown).intersection(orig["shown"]),
                  (i,"matched control"))
        if m == "P3_drop":
            orig = contexts[i,"P3"]
            check(ctx["kinds"]==orig["kinds"] and ctx["slot_costs"]==orig["slot_costs"]
                  and len(ctx["removed"]) == 1 and set(orig["shown"])-set(shown)==set(ctx["removed"]),
                  (i,"removal"))
    stats = keyed(table(folder/"summary.csv"), "method")
    check(set(stats)=={(m,) for m in arms},"summary arms")
    for m in arms:
        wins = {i for i in goals if (i,m) in ok}
        scores_by_arm[m] = len(wins)
        r = stats[m,]
        check(int(r["solved"])==len(wins) and int(r["n"])==50
              and float(r["vsr"])==len(wins)/50, (m,"VSR"))
        for level in ("pool", "shown", "tactic"):
            observed = sum(int(scores[i,m][level+"_covered"]) for i in goals)
            check(int(r[level+"_covered"])==observed, (m,level))
            recall = sum(float(scores[i,m][level+"_recall"]) for i in goals) / len(goals)
            check(abs(float(r[level+"_recall"])-recall) < 1e-8, (m,level,"recall"))
        for engine in engines:
            expected = sum(scores[i,m][engine]=="verified" for i in goals)
            check(int(r[engine+"_solved"])==expected, (m,engine,"count"))
        for col, key in (("compiles","compiler_calls"), ("inspections","inspector_calls")):
            check(int(r[col]) == sum(v[key] for (_, arm, _), v in logs.items() if arm == m), (m,col))
        for c,v in [(1,1),(1,0),(0,1),(0,0)]:
            count = sum((int(scores[i,m]["shown_covered"]),int(i in wins))==(c,v) for i in goals)
            check(count==int(r[f"shown{c}_verified{v}"]), (m,c,v))
    pairs = table(folder/"paired.csv")
    expected = {(m, "P0") for m in arms if m != "P0"}
    expected.update(("P3", m) for m in ("P1", "P2_formal", "P2_informal", "P2_rrf60"))
    expected.update({("P3_rerank", "P3"), ("P6", "P3")})
    check(set(keyed(pairs, "method", "comparator")) == expected, "missing contrast")
    check([(r["method"],r["comparator"]) for r in pairs if r["primary"]=="1"]==[("P3","P0")],
          "primary comparison")
    for r in pairs:
        m,n = r["method"], r["comparator"]
        counts = Counter(((i,m) in ok,(i,n) in ok) for i in goals)
        for name,cell in (("both",(1,1)),("gained",(1,0)),("lost",(0,1)),("neither",(0,0))):
            check(int(r[name])==counts[cell], (m,n,name))
        check(float(r["net_pp"])==2*(counts[1,0]-counts[0,1]), (m,n,"paired effect"))
        gained = [i for i in goals if (i, m) in ok and (i, n) not in ok]
        lost = [i for i in goals if (i, n) in ok and (i, m) not in ok]
        check(int(r["n"]) == len(goals) and gained == r["gained_ids"].split()
              and lost == r["lost_ids"].split(), (m,n,"paired IDs"))
        changes = len(gained) + len(lost)
        tail = sum(comb(changes, j) for j in range(min(len(gained), len(lost)) + 1))
        check(abs(float(r["exact_p"]) - min(1, 2*tail / 2**changes)) < 1e-8, (m,n,"sign test"))
        if not changes:
            check(r["degenerate"] == "1" and float(r["lo_pp"]) == float(r["hi_pp"]) == 0
                  and abs((1 - float(r["discordance_upper95_pp"])/100)**len(goals)-.05) < 1e-6,
                  (m,n,"zero discordance"))
    return dict(main_cells=len(primary), sensitivities=len(masked), removals=len(deleted),
                attempts=len(logs), accepted_proofs=verified, solved_out_of_50=scores_by_arm)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",type=Path,default=HERE/"results")
    parser.add_argument("--plan",type=Path,default=HERE/"plan.json")
    args = parser.parse_args()
    print(json.dumps(verify(args.source, args.plan), indent=2))
