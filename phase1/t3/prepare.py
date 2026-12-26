"""Only this export step and post-hoc scoring use benchmark annotations."""
import json
import sys
from pathlib import Path

from .corpus import BASE, HERE, records, save, sha

sys.path.insert(0, str(BASE))
from retrieval_baseline import queries, verify_sources  # noqa: E402


def plan_data():
    plan = json.loads((HERE / "plan.json").read_bytes())
    if sha(HERE / "assets.json") != plan["assets_sha256"]:
        raise ValueError("asset lock changed")
    return plan


def rows_and_masks(plan):
    rows = queries()
    if len(rows) != plan["queries"] or len({key(r) for r in rows}) != len(rows):
        raise ValueError("wrong number of queries")
    masks = []
    for m in plan["masks"]:
        row, = [r for r in rows if key(r) == ("MPR", m["id"], m["style"])]
        if row["text"].count(m["literal"]) != m["count"]:
            raise ValueError("wrong mask count")
        masks.append(dict(row, text=row["text"].replace(m["literal"], plan["mask_token"])))
    return rows, masks


def key(row):
    return row["task"], row["id"], row["style"]


def prop_ids():
    text = (BASE / "upstream/MathlibMPR_Prop_ids.txt").read_text(encoding="utf-8")
    ids = [s.strip() for s in text.splitlines() if s.strip() and not s.startswith("#")]
    if len(ids) != len(set(ids)) or len(ids) != 50:
        raise ValueError("invalid Prop list")
    return ids


def frozen_ok(rows, plan):
    path = HERE.parent / "frozen/tasks.jsonl"
    if sha(path) != plan["frozen_tasks_sha256"]:
        raise ValueError("T1 tasks changed")
    tasks = [json.loads(line) for line in path.read_bytes().splitlines()]
    if [t["id"] for t in tasks] != prop_ids():
        raise ValueError("Prop order")
    text = {key(r): r["text"] for r in rows}
    for t in tasks:
        nl = t["NL_main_result"]
        if (nl != text["MPR", t["id"], "natural"] or
                nl + "\n" + t["formal_statement"] != text["MPR", t["id"], "joint"]):
            raise ValueError("changed query: " + t["id"])


def export(root):
    plan = plan_data()
    if sha(verify_sources()) != plan["corpus_sha256"]:
        raise ValueError("unexpected corpus")
    rows, masks = rows_and_masks(plan)
    frozen_ok(rows, plan)
    # Exclusion is a no-op only after checking this property over *all* rows.
    excluded = {r["exclude"] for r in rows if r["task"] == "MPR"}
    metadata = HERE.parent / "frozen/evaluation/metadata.jsonl"
    actual = {json.loads(line)["target_name"] for line in metadata.read_bytes().splitlines()}
    names = [".".join(r["name"]) for r in records()]
    if (len(names) != len(set(names)) or len(names) != plan["documents"]
            or set(names).intersection(excluded | actual)):
        raise ValueError("non-unique names or a target present in corpus")
    gold = {r["gold"] for r in rows if r["task"] == "QR"}
    for r in rows:
        if r["task"] == "MPR":
            for group in r["gold"]:
                gold.update(group["docs"])
    if set(names[:100]).intersection(gold):
        raise ValueError("development overlap")
    inputs = [r["text"] for r in rows + masks]
    if any(type(x) is not str or not x.strip() for x in inputs):
        raise ValueError("input must be nonempty strings")
    path = root / "inputs.json"
    save(path, inputs)
    info = dict(queries=len(rows), masks=len(masks), unique_main_texts=len(set(inputs[:len(rows)])),
                upstream_targets=len(excluded), distinct_checked_names=len(actual | excluded),
                self_matches=0, dev_name_overlap=0, frozen_prop_pairs=50,
                inputs_sha256=sha(path), plan_sha256=sha(HERE / "plan.json"))
    save(root / "input_check.json", info)
    print(info)


if __name__ == "__main__":
    export(Path(sys.argv[1]))
