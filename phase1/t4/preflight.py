"""Confirm both tactic syntaxes on unrelated goals under every frozen import list."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import time

from . import inventory, judge, proofs
from .. import validator as t2


def development(modules):
    src = "".join("import "+name+"\n" for name in modules[1:])
    for build in proofs.POLICIES.values():
        src += "\nexample : True := "+build([])+"\n"
        src += ("\nexample (n k : Nat) : n ^ (k + 2) = n ^ k * n ^ 2 := " +
                build(["Nat.pow_add", "Nat.add_comm"])+"\n")
    src += ("\nexample (n k : Nat) : n ^ (k + 2) = n ^ k * n ^ 2 := by\n"
            "  aesop (add 50% apply _root_.Nat.pow_add, 50% apply _root_.Nat.add_comm) "
            "(config := { terminal := true, maxRuleApplications := 120, "
            "maxRuleApplicationDepth := 16 })\n")
    return src


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    rt = judge.runtime(args.scratch.resolve())
    groups = inventory.group_ids(inventory.problems())
    start = time.monotonic()
    def run(modules):
        with tempfile.TemporaryDirectory(dir=rt.scratch) as tmp:
            tick = time.monotonic()
            src = development(modules)
            out, result = t2.compile_file(rt, Path(tmp)/"fixture", src, False)
            row = dict(ids=groups[modules], sha256=t2.digest(src.encode()),
                       elapsed_s=round(time.monotonic()-tick,3), passed=bool(out))
            if out is None:
                row.update(result)
            print(row["ids"][0], row["elapsed_s"], row["passed"], flush=True)
            return row

    with ThreadPoolExecutor(4) as pool:
        rows = list(pool.map(run, groups))
    t2.write_json(args.out, dict(groups=rows, elapsed_s=round(time.monotonic()-start,3),
                                source_sha256=inventory.sha(Path(__file__)),
                                policies_sha256=inventory.sha(Path(proofs.__file__))))
    if not all(r["passed"] for r in rows):
        raise ValueError("incompatible imports")


if __name__ == "__main__":
    main()
