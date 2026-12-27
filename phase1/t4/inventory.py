"""T4 shared import audit, independent of all retrieval methods and labels."""
from __future__ import annotations

import argparse
import concurrent.futures as futures
import gzip
import hashlib
import json
import os
import tempfile
import time
from pathlib import Path

from .. import freeze, validator as t2
from ..t3.corpus import N, records

HERE = Path(__file__).resolve().parent
LIB = HERE / "Library.lean"
TASKS = HERE.parent / "frozen/tasks.jsonl"


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def problems():
    if sha(TASKS) != t2.PINS["tasks_sha256"]:
        raise ValueError("unexpected task content")
    rows = t2.read_rows(TASKS)
    if len(rows) != 50 or len({r["id"] for r in rows}) != 50:
        raise ValueError("expected 50 unique tasks")
    return rows


def imports(row):
    # These ordinary files all have implicit Init and explicit import commands.
    return ("Init", *freeze.locate_target(row["formal_statement"])["imports"])


def group_ids(rows):
    values = {}
    for row in rows:
        values.setdefault(imports(row), []).append(row["id"])
    return values


def mask(rt, tmp, modules, names, index, expected):
    out = tmp / f"{index}.mask"
    start = time.monotonic()
    proc = rt.call(tmp, "--run", str(LIB), "inventory", str(names), str(out), *modules)
    if proc.returncode or not out.is_file():
        raise RuntimeError(proc.stdout[:1200] + proc.stderr[:1200])
    data = out.read_bytes()
    out.unlink()
    if len(data) != expected or max(data) > 2 or not data.count(2):
        raise ValueError("corrupt availability vector")
    return dict(sha256=t2.digest(data), present=expected-data.count(0),
                theorem=data.count(2), seconds=round(time.monotonic()-start, 3)), data


def run(rt, folder, jobs):
    start = time.monotonic()
    folder.mkdir(exist_ok=True, parents=True)
    groups = group_ids(problems())
    with tempfile.TemporaryDirectory(dir=rt.scratch) as name:
        tmp = Path(name)
        names = tmp / "names.txt"
        with names.open("xb") as stream:
            for rec in records():
                item = ".".join(rec["name"])
                if len(item.splitlines()) != 1 or item != item.strip():
                    raise ValueError("invalid name")
                stream.write((item + "\n").encode())
        if len(names.read_bytes().splitlines()) != N:
            raise ValueError("incomplete corpus")
        def work(pair):
            index, modules = pair
            desc, data = mask(rt, tmp, modules, names, index, N)
            print(index, groups[modules][0], desc["present"], desc["seconds"], flush=True)
            return dict(imports=modules, ids=groups[modules], **desc), data
        with futures.ThreadPoolExecutor(jobs) as pool:
            results = list(pool.map(work, enumerate(groups)))
        info, masks = zip(*results)
        meta = dict(runtime=rt.info, jobs=jobs, corpus_names_sha256=sha(names),
                    library_sha256=sha(LIB), tasks_sha256=sha(TASKS), n=N, groups=info,
                    elapsed_s=round(time.monotonic()-start, 3))
        (folder / "inventory.bin.gz").write_bytes(gzip.compress(b"".join(masks), mtime=0))
        t2.write_json(folder / "inventory.json", meta)
    read_inventory(folder)


def read_inventory(folder):
    meta = json.loads((folder / "inventory.json").read_bytes())
    raw = gzip.decompress((folder / "inventory.bin.gz").read_bytes())
    groups = group_ids(problems())
    if (meta["library_sha256"] != sha(LIB) or meta["tasks_sha256"] != sha(TASKS)
            or meta["n"] != N or len(raw) != N * len(groups)):
        raise ValueError("inventory inputs changed")
    masks = {}
    for i, (mods, g) in enumerate(zip(groups, meta["groups"], strict=True)):
        data = raw[i*N:(i+1)*N]
        if (list(mods) != g["imports"] or groups[mods] != g["ids"]
                or t2.digest(data) != g["sha256"] or max(data) > 2
                or g["present"] != N-data.count(0) or g["theorem"] != data.count(2)):
            raise ValueError("invalid group inventory")
        for task in g["ids"]:
            masks[task] = data
    return masks


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--scratch", required=True, type=Path)
    parser.add_argument("--jobs", default=3, type=int, choices=range(1, 5))
    args = parser.parse_args()
    run(t2.Runtime.load(os.getenv("AIL_MATHLIB"), args.scratch.resolve()),
        args.out.resolve(), args.jobs)
