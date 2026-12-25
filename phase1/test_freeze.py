"""Offline regression tests for the pinned 50-task release."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

if __package__:
    from . import freeze
else:
    import freeze


class FreezeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = freeze.build()
        cls.tasks = list(map(json.loads, cls.files["tasks.jsonl"].splitlines()))
        cls.meta = list(map(json.loads, cls.files["evaluation/metadata.jsonl"].splitlines()))
        cls.labels = list(map(json.loads, cls.files["evaluation/labels.jsonl"].splitlines()))

    def test_archive_rebuild_and_scope(self):
        freeze.verify(self.files)
        self.assertEqual(len(self.tasks), 50)
        self.assertEqual(len({m["pr"] for m in self.meta}), 50)
        self.assertEqual(sum(len(r["premise_group"]) for r in self.labels), 164)
        self.assertEqual(self.tasks[-1]["id"], "mathlibmpr_029")
        report = json.loads(self.files[freeze.AUDIT])
        self.assertEqual(report["distinct_names"], 310579)
        self.assertEqual(report["distinct_target_names_checked"], 53)
        self.assertEqual(report["groups_without_candidate"], 0)
        self.assertEqual(report["exact_target_collisions"], [])

    def test_unmodified_task_text_and_separate_labels(self):
        rows = json.loads((freeze.BASE / freeze.MPR).read_bytes())
        by_id = {r["id"]: r for r in rows}
        for task, label in zip(self.tasks, self.labels, strict=True):
            source = by_id[task["id"]]
            self.assertEqual(set(task), {"id", "formal_statement", "NL_main_result"})
            self.assertEqual(task, {k: source[k] for k in task})
            self.assertEqual(label, {"id": source["id"], "premise_group": source["premise_group"]})

    def test_hole_and_hashes_are_byte_exact(self):
        for raw, t, m in zip(self.files["tasks.jsonl"].splitlines(), self.tasks, self.meta, strict=True):
            self.assertEqual(t["id"], m["id"])
            b = t["formal_statement"].encode()
            h = m["hole"]
            s, e = h["start_byte"], h["end_byte"]
            self.assertEqual(b[s:e], b"sorry")
            self.assertEqual(b.count(b"sorry"), 1)
            self.assertEqual(h["line"], 1 + b[:s].count(b"\n"))
            self.assertEqual(h["column"], 1 + len(b[:s].decode().split("\n")[-1]))
            self.assertEqual(hashlib.sha256(raw).hexdigest(), m["task_sha256"])
            self.assertEqual(hashlib.sha256(b).hexdigest(), m["formal_sha256"])
            decl = b[m["declaration_start_byte"]:s]
            self.assertEqual(hashlib.sha256(decl).hexdigest(), m["declaration_sha256"])
        by_id = {m["id"]: m for m in self.meta}
        self.assertEqual(by_id["mathlibmpr_072"]["hole"]["column"], 3)
        self.assertEqual(by_id["mathlibmpr_029"]["auxiliary_names"], ["Probability.cauchyPDFReal"])
        self.assertEqual(len(by_id["mathlibmpr_050"]["auxiliary_names"]), 2)

    def test_ambiguous_names_and_literal_mentions(self):
        mismatches = {m["id"]: m["target_name"] for m in self.meta
                      if m["target_name"] != m["formal_main_result"]}
        self.assertEqual(mismatches, {
            "mathlibmpr_003": "finite_quotient_iff_exists_finset_iUnion_eq_univ",
            "mathlibmpr_043": "UnitAddTorus.integral_preimage",
            "mathlibmpr_055": "CategoryTheory.eq_of_zeroHypercover_target",
        })
        mentions = [(m["id"], hit["name"], hit["line"]) for m in self.meta
                    for hit in m["literal_premise_mentions"]]
        self.assertEqual(mentions, [("mathlibmpr_027", "IsNonarchimedean", i) for i in (3, 8)])

    def test_duplicate_and_missing_ids_rejected(self):
        ids = [t["id"] for t in self.tasks]
        for rows, order in [(self.tasks + self.tasks[:1], ids), (self.tasks, ids[:-1]),
                            (self.tasks, ids[:-1] + ids[:1]), (self.tasks[:-1], ids)]:
            with self.assertRaises(ValueError):
                freeze.select(rows, order)

    def test_malformed_holes_rejected(self):
        for formal in ("lemma bad : True := by trivial", "/- sorry -/\nlemma bad : True := by trivial",
                       "lemma bad : True := sorry\n#check Nat",
                       "lemma bad : True := sorry\nlemma extra : True := sorry"):
            with self.assertRaises(ValueError):
                freeze.locate_target(formal)

    def test_drift_in_source_or_output_rejected(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "sources.json").write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "Source SHA-256 mismatch"):
                freeze.load_sources(root)
            (root / "tasks.jsonl").write_bytes(self.files["tasks.jsonl"] + b"\n")
            with self.assertRaisesRegex(ValueError, "Frozen artifact mismatch"):
                freeze.verify(self.files, root)

    def test_corpus_digest_and_target_check(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "test.jsonl"
            data = b'{"name":["UnitAddTorus","integral_preimage"]}\n'
            path.write_bytes(data)
            manifest = {"bytes": len(data), "sha256": "bad"}
            with self.assertRaisesRegex(ValueError, "Corpus size or SHA-256 mismatch"):
                freeze.scan_corpus(path, manifest, self.meta, self.labels)
            manifest["sha256"] = hashlib.sha256(data).hexdigest()
            with self.assertRaisesRegex(ValueError, "Target name present"):
                freeze.scan_corpus(path, manifest, self.meta, self.labels)


if __name__ == "__main__":
    unittest.main()
