"""Reproduce the pinned MathlibMPR-Prop task packet (Python 3.11, no network).

Only tasks.jsonl is a model-facing artifact. Do not grant a prover access to
the evaluation folder, the upstream benchmark, source repositories or rankings.
This script locates the hole in these fixed templates. Lean checks the parsed
declaration separately. Byte ranges are zero-based and half-open in the UTF-8
formal_statement. Lines and Unicode character columns are one-based.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
BASE = ROOT.parent / "baselines"
FROZEN = ROOT / "frozen"
MPR = "upstream/MathlibMPR.json"
ID_LIST = "upstream/MathlibMPR_Prop_ids.txt"
PINS = {
    "sources.json": "d811c16df01cfb0b633d0cd3ceb15f577d9e99fad7771aea2b485a2dce361996",
    MPR: "91a52d4998e81663effcf94cfe72908054577a2a9c16ddd7b32bc61657f4f9a7",
    ID_LIST: "4c53d9edbe5dcbcf84d9e687f0a292b8dcc6d162c24a71abc84a0d3a0655f4cc",
}
ENV = {
    "environment": "phase1/environment.json",
    "lean_toolchain": "leanprover/lean4:v4.28.0-rc1",
    "lean_commit": "3b0f2862196c6a8af9eb0025ee650252694013dd",
    "mathlib_commit": "5352afccd6866369be9de43f5b7ec47203555f44",
}
FIELDS = ("id", "formal_statement", "NL_main_result")
AUDIT = "evaluation/corpus_audit.json"


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def encode(obj, *, pretty=False):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, allow_nan=False,
                      indent=2 if pretty else None,
                      separators=None if pretty else (",", ":")).encode("utf-8")


def lines(rows):
    return b"".join(encode(item) + b"\n" for item in rows)


def load_sources(base):
    raw = {}
    for path, pin in PINS.items():
        data = (base / path).read_bytes()
        if sha256(data) != pin:
            raise ValueError(f"Source SHA-256 mismatch: {path}")
        raw[path] = data
    manifest = json.loads(raw["sources.json"])
    for path in (MPR, ID_LIST):
        data = raw[path]
        blob = hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
        if blob != manifest["github"][path]["github_blob"]:
            raise ValueError(f"Git blob mismatch: {path}")
    ids = [s for s in raw[ID_LIST].decode("utf-8").splitlines() if s and not s.startswith("#")]
    return select(json.loads(raw[MPR]), ids), manifest


def select(rows, ids):
    by_id = {r["id"]: r for r in rows}
    if len(by_id) != len(rows):
        raise ValueError("Duplicate benchmark ID")
    if len(ids) != 50 or len(set(ids)) != 50 or not set(ids) <= by_id.keys():
        raise ValueError("Expected 50 distinct known Prop IDs")
    return [by_id[i] for i in ids]  # Preserve official order, including 029 at the end.


def locate_target(formal):
    # Fixed templates use flat block comments, no strings, at most one
    # namespace and one lemma/theorem. Fail closed outside this grammar.
    def mask(match):
        return re.sub(r"[^\n]", " ", match[0])

    code = re.sub(r"/-.*?-/", mask, formal, flags=re.S)
    if any(t in code for t in ('"', "/-", "-/", "--")) or formal.count("sorry") != 1:
        raise ValueError("Unexpected comment, string or hole count")
    ns = re.findall(r"^namespace +(\S+)", code, re.M)
    targets = list(re.finditer(r"^(?:protected )?(?:lemma|theorem) +(\S+)", code, re.M))
    if len(ns) > 1 or len(targets) != 1:
        raise ValueError("Expected one target declaration")
    decl = targets[0]
    prefix = ns[0] + "." if ns else ""
    hole = re.search(r":=\s*(sorry)\s*(?:end +\S+\s*)?\Z", code)
    if not hole or hole.start() <= decl.end():
        raise ValueError("Expected a single final proof hole")
    start = hole.start(1)
    before = formal[:start]
    start_byte = len(before.encode())
    return {
        "target_name": prefix + decl[1],
        "declaration_line": formal.count("\n", 0, decl.start()) + 1,
        "declaration_start_byte": len(formal[:decl.start()].encode()),
        "declaration_sha256": sha256(formal[decl.start():start].encode()),
        "imports": re.findall(r"^import +(\S+)", code, re.M),
        "auxiliary_names": [prefix + x for x in re.findall(
            r"^(?:noncomputable )?(?:class|def) +(\S+)", code[:decl.start()], re.M)],
        "hole": {"start_byte": start_byte, "end_byte": start_byte + len(b"sorry"),
                 "line": before.count("\n") + 1, "column": start - before.rfind("\n")},
    }


def metadata(row, task):
    names = sorted({n for g in row["premise_group"] for n in g["docs"]})
    mentions = [
        {"name": name, "field": key, "line": i}
        for key in ("NL_main_result", "formal_statement")
        for i, line in enumerate(task[key].splitlines(), 1)
        for name in names if name in line
    ]
    return {
        "id": row["id"], "pr": row["pr"], "formal_main_result": row["formal_main_result"],
        "task_sha256": sha256(encode(task)),
        "formal_sha256": sha256(task["formal_statement"].encode()),
        "literal_premise_mentions": mentions,
        **locate_target(task["formal_statement"]), **ENV,
    }


def scan_corpus(path, manifest, meta, labels):
    digest = hashlib.sha256()
    names = set()
    count = 0
    with path.open("rb") as stream:
        for count, line in enumerate(stream, 1):
            digest.update(line)
            names.add(".".join(map(str, json.loads(line)["name"])))
    if path.stat().st_size != manifest["bytes"] or digest.hexdigest() != manifest["sha256"]:
        raise ValueError("Corpus size or SHA-256 mismatch")
    checked = {name for m in meta for name in (m["formal_main_result"], m["target_name"])}
    if collisions := checked & names:
        raise ValueError(f"Target name present in corpus: {sorted(collisions)}")
    groups = [g for item in labels for g in item["premise_group"]]
    refs = {d for g in groups for d in g["docs"]}
    return {
        "version": manifest["version"], "sha256": digest.hexdigest(), "bytes": manifest["bytes"],
        "rows": count, "distinct_names": len(names), "distinct_target_names_checked": len(checked),
        "exact_target_collisions": [], "premise_groups": len(groups),
        "distinct_premise_names": len(refs), "missing_premise_names": sorted(refs - names),
        "groups_without_candidate": sum(not names.intersection(g["docs"]) for g in groups),
        "scope": "Exact full names in the retrieval snapshot only. No semantic or Lean environment check.",
    }


def build(base=BASE, frozen=FROZEN, *, scan=False):
    rows, manifest = load_sources(base)
    tasks = [{k: row[k] for k in FIELDS} for row in rows]
    meta = [metadata(r, t) for r, t in zip(rows, tasks, strict=True)]
    labels = [{"id": r["id"], "premise_group": r["premise_group"]} for r in rows]
    for key in ("target_name", "formal_sha256", "task_sha256"):
        if len({m[key] for m in meta}) != len(rows):
            raise ValueError(f"Duplicate {key}")
    audit = (scan_corpus(base / "data/mathlib.jsonl", manifest, meta, labels)
             if scan else json.loads((frozen / AUDIT).read_bytes()))
    files = {
        "tasks.jsonl": lines(tasks),
        "evaluation/metadata.jsonl": lines(meta),
        "evaluation/labels.jsonl": lines(labels),
        AUDIT: encode(audit, pretty=True) + b"\n",
    }
    summary = {
        "benchmark": "MathlibMPR-Prop", "split": "exploratory", "count": len(tasks),
        "model_input": "tasks.jsonl", "source_sha256_relative_to_baselines": PINS,
        "artifacts_sha256": {path: sha256(data) for path, data in files.items()},
        "hashes": {
            "task_sha256": "UTF-8 JSONL row without LF, keys sorted, compact JSON, unescaped Unicode",
            "formal_sha256": "UTF-8 of original decoded formal_statement, including imports and suffix",
            "declaration_sha256": "formal_statement UTF-8 bytes [declaration_start_byte, hole.start_byte)",
        },
        "positions": "Bytes [start,end) from zero. Lines and Unicode character columns from one.",
        "upstream_name_differences": [m["id"] for m in meta if m["formal_main_result"] != m["target_name"]],
        "literal_premise_mentions": [m["id"] for m in meta if m["literal_premise_mentions"]],
        "distinct_prs": len({m["pr"] for m in meta}),
        **ENV,
    }
    files["evaluation/manifest.json"] = encode(summary, pretty=True) + b"\n"
    return files


def verify(files, root=FROZEN):
    for path, data in files.items():
        if (root / path).read_bytes() != data:
            raise ValueError(f"Frozen artifact mismatch: {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true", help="Check archive (default, no corpus required)")
    group.add_argument("--write", action="store_true", help="Regenerate all artifacts including corpus audit")
    parser.add_argument("--audit-corpus", action="store_true", help="Recompute audit using pinned local corpus")
    args = parser.parse_args()
    scan = args.write or args.audit_corpus
    files = build(scan=scan)
    if args.write:
        for path, data in files.items():
            target = FROZEN / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    verify(files)
    print("Verified 50 MathlibMPR-Prop tasks and separate labels.")
    print("tasks.jsonl SHA-256:", sha256(files["tasks.jsonl"]))
    print("Corpus audit:", "recomputed" if scan else "archived only; use --audit-corpus for a fresh scan")


if __name__ == "__main__":
    main()
