"""Which T3 candidates can be found before any proof search? No model required."""
from __future__ import annotations

import argparse
import csv
import gzip
import json
from pathlib import Path
from statistics import mean

from .contexts import FROM_T3, ranks
from .diagnostics import groups, rating
from .inventory import read_inventory
from ..t3.corpus import records


def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def availability(folder, full=False):
    """When full is false, check the published row numbers against the original masks."""
    masks = read_inventory(folder)
    pool, labels = ranks(), groups()
    names = {name for seq in pool.values() for name in seq[:50]}
    names.update(n for lab in labels.values() for g in lab for n in g["docs"])
    if full:
        lookup = {".".join(rec["name"]): i for i, rec in enumerate(records())
                  if ".".join(rec["name"]) in names}
    else:
        lookup = json.loads(gzip.decompress((folder / "lookup.json.gz").read_bytes()))
        if not (set(lookup) <= names and len(set(lookup.values())) == len(lookup)):
            raise ValueError("bad row index lookup")
    detail = []
    totals = []
    for method, tag in FROM_T3.items():
        rows = []
        for key, group in labels.items():
            raw = pool[key, tag, False][:50]
            allowed = [n for n in raw if masks[key][lookup[n]]]
            r1, c1 = rating(raw, group)
            r2, c2 = rating(allowed, group)
            row = dict(method=method, id=key, found=len(allowed), not_found=50-len(allowed),
                       recall_before=r1, recall_after=r2, covered_before=c1, covered_after=c2,
                       lost_labels=" ".join(n for n in raw if n not in allowed
                                            and any(n in g["docs"] for g in group)))
            rows.append(row)
        detail.extend(rows)
        totals.append(dict(method=method, n=len(rows), found=sum(r["found"] for r in rows),
                           not_found=sum(r["not_found"] for r in rows),
                           **{f"recall_{s}": round(mean(r[f"recall_{s}"] for r in rows), 8)
                              for s in ("before", "after")},
                           **{f"covered_{s}": sum(r[f"covered_{s}"] for r in rows)
                              for s in ("before", "after")}))
    return lookup, detail, totals


def export(folder, out, full):
    lookup, rows, totals = availability(folder, full)
    out.mkdir(parents=True, exist_ok=True)
    data = json.dumps(lookup, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    (out / "lookup.json.gz").write_bytes(gzip.compress(data.encode()+b"\n", mtime=0))
    write_csv(out / "imports.csv", rows)
    write_csv(out / "availability.csv", totals)
    return totals


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--corpus", action="store_true")
    args = p.parse_args()
    print(json.dumps(export(args.source, args.out, args.corpus), indent=2))
