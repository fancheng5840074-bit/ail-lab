"""Independent standard-library recount. Does not import the model, runner or either scorer."""
import argparse
import csv
import gzip
import hashlib
import json
import math
from pathlib import Path
from statistics import fmean

HERE = Path(__file__).resolve().parent
BASE = HERE.parents[1] / "baselines"


def require(test, message):
    if not test:
        raise ValueError(message)


def load(path):
    return json.loads(path.read_bytes())


def read_table(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def close(actual, expected):
    return math.isclose(float(actual), float(expected), abs_tol=1e-12, rel_tol=0)


def benchmark():
    upstream = BASE / "upstream"
    shared = set(load(upstream / "MathlibQR_shared171.json")["shared_declarations"])
    lines = (upstream / "MathlibMPR_Prop_ids.txt").read_text(encoding="utf-8-sig").splitlines()
    prop = {line.strip() for line in lines
            if line.strip() and not line.startswith("#")}
    gold, slices = {}, {}
    for record in load(upstream / "MathlibQR.json"):
        for question, value in record.items():
            if question in ("q1a_lean", "q1b_latex", "q1c_natural", "q2_slogan",
                            "q3_nickname", "q4_special_case") and value and value.strip():
                key = "QR", record["id"], question
                gold[key] = record["full_name"]
                slices[key] = ["QR_full"] + (["QR_shared"] if gold[key] in shared else [])
    for record in load(upstream / "MathlibMPR.json"):
        for style in ("joint", "natural"):
            key = "MPR", record["id"], style
            gold[key] = record
            slices[key] = ["MPR_" + style]
            if record["id"] in prop:
                slices[key].append("Prop_" + style)
    require(len(gold) == 1084 and len(prop) == 50, "denominators")
    return gold, slices


def independent(gold, ranking):
    if isinstance(gold, str):
        pos = ranking.index(gold) + 1 if gold in ranking else 0
        hit = int(0 < pos <= 10)
        return (1 / math.log2(1 + pos) if hit else 0, hit, str(pos) if pos else "")
    require(gold["formal_main_result"] not in ranking, "self match")
    groups = gold["premise_group"]
    require(all(g["kind"] in ("original", "alternative") for g in groups), "new route type")
    seen = set(ranking[:50])
    hits = [not seen.isdisjoint(g["docs"]) for g in groups]
    missing = {g["kind"] for g, found in zip(groups, hits) if not found}
    routes = {g["kind"] for g in groups}
    require("original" in routes, "no original route")
    complete = int(bool(routes - missing))
    return complete, fmean(hits), str(complete)


def recount(dest):
    plan, run = load(HERE / "plan.json"), load(dest / "run.json")
    require(digest(HERE / "plan.json") == run["input_check"]["plan_sha256"], "plan changed")
    require(digest(BASE / "results/ranks.jsonl") == plan["lexical_sha256"], "lexical inputs")
    for name in ("ranks.jsonl.gz", "masked.jsonl.gz", "trace.npz"):
        require(digest(dest / name) == run["files_sha256"][name], "changed " + name)
    for stage in ("encode", "search", "rerank"):
        info = run[stage + "_run"]
        require(info["stage"] == stage and info["status"] == "ok", "unsuccessful run")
        for script, expected in info["code_sha256"].items():
            require(digest(HERE / script) == expected, "inference implementation drift: " + script)
    gold, slices = benchmark()
    methods = ["formal", "informal", "rrf60", *plan["methods"]]
    results, detail = {}, {}
    for path, allowed in [(BASE / "results/ranks.jsonl", methods[:3]),
                          (dest / "ranks.jsonl.gz", methods[3:])]:
        with (gzip.open(path) if path.suffix == ".gz" else path.open("rb")) as f:
            for line in f:
                item = json.loads(line)
                k = (item["task"], item["id"], item["style"])
                name, ranked = item["method"], item["retrieved"]
                require(name in allowed and k in gold and (name, k) not in detail, "foreign/duplicate")
                require(len(ranked) == len(set(ranked)) <= 100, "bad ranking")
                a, b, position = independent(gold[k], ranked)
                detail[name, k] = (position, len(ranked))
                for label in slices[k]:
                    results.setdefault((label, name), []).append((a, b))
    require(len(detail) == 5 * 1084, "incomplete input")
    for row in read_table(dest / "per_query.csv"):
        key = row["task"], row["id"], row["style"]
        expected = detail.pop((row["method"], key))
        column = "first_hit" if key[0] == "QR" else "covered50"
        require((row[column], int(row["returned"])) == expected, f"per-query mismatch: {key}")
    require(not detail, "missing per-query result")
    require(len(results) == 30, "missing slices")
    for row in read_table(dest / "summary.csv"):
        cells = results.pop((row["slice"], row["method"]))
        hit_column = 1 if row["slice"].startswith("QR") else 0
        num = sum(cell[hit_column] for cell in cells)
        require(len(cells) == int(row["n"]) and num == int(row["successes"]), "count mismatch")
        for column, values in zip(("mean", "secondary_mean"), zip(*cells)):
            require(close(row[column], fmean(values)), "score mismatch")
    require(not results, "incomplete summary")
    print("Independent recount OK: 5,420 per-query records, 30 summary rows, 60 metric means.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=HERE / "results")
    recount(parser.parse_args().dir)
