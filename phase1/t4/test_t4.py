"""Reproducible tests for the shared T4 experiment contract. No downloads."""
import json
from pathlib import Path
import tempfile
import unittest

from .. import validator as t2
from . import audit, contexts as cx, diagnostics as dx, inventory as iv, judge, proofs
from .dev import dev_pairs
from . import packet, report, replay, transfer

RESULTS = iv.HERE / "results"


class Visibility(unittest.TestCase):
    def test_inventory_lock(self):
        src = RESULTS / "audit"
        meta = json.loads((src / "inventory.json").read_bytes())
        self.assertEqual(meta["runtime"]["lean_commit"], t2.PINS["lean_commit"])
        self.assertEqual(meta["runtime"]["mathlib_commit"], t2.PINS["mathlib_commit"])
        self.assertEqual(len(meta["groups"]), 30)
        self.assertEqual(len(iv.read_inventory(src)), 50)
        old = {r["id"]: r["imports"] for r in t2.read_rows(iv.HERE.parent/"results/preflight.jsonl")}
        for r in iv.problems():
            self.assertEqual(list(iv.imports(r)), old[r["id"]])

    def test_changed_masks_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            for name in ("inventory.json", "inventory.bin.gz"):
                (path/name).write_bytes((RESULTS/"audit"/name).read_bytes())
            x = json.loads((path/"inventory.json").read_bytes())
            x["groups"][1]["sha256"] = "0"*64
            t2.write_json(path/"inventory.json", x)
            with self.assertRaisesRegex(ValueError, "invalid group"):
                iv.read_inventory(path)

    def test_full_ranking_denominator(self):
        rankings = cx.ranks()
        self.assertEqual(len(rankings), 252)
        self.assertEqual(len({i for i, _, _ in rankings}), 50)
        self.assertTrue(all(len(names) == len(set(names)) == 100 for names in rankings.values()))

    def test_frozen_visibility_report(self):
        src = RESULTS / "audit"
        with tempfile.TemporaryDirectory() as tmp:
            rows = audit.export(src, Path(tmp), False)
            for key in ("availability.csv", "imports.csv"):
                self.assertEqual((src/key).read_bytes(), (Path(tmp)/key).read_bytes())
        p3 = next(r for r in rows if r["method"] == "P3")
        self.assertEqual((p3["covered_before"], p3["covered_after"]), (11, 9))
        self.assertEqual(p3["not_found"], 512)


class Packing(unittest.TestCase):
    @staticmethod
    def corpus():
        for n, kind in [("A", "theorem"), ("B", "theorem"), ("C", "definition"),
                        ("D", "definition"), ("E", "theorem"), ("F", "theorem"),
                        ("G", "theorem"), ("H", "instance"), ("I", "instance")]:
            yield {"name": [n], "kind": kind, "type": "X"*100 if n == "B" else "X",
                   "value": "hidden answer", "informal_description": "do not expose"}

    def setUp(self):
        self.c = cx.Catalog(len, self.corpus)
        self.mask = bytes([2, 2, 1, 1, 0, 2, 2, 2, 2])

    def test_whole_rows_and_no_proof(self):
        shown, reasons = self.c.select(self.mask, ["B", "E", "A", "C", "D"], 30, 2)
        self.assertEqual(shown, ["A", "C"])
        self.assertEqual(reasons, ["length", "not_imported", "ok", "ok", "count"])
        self.assertEqual(self.c.doc["A"]["text"], "-- A : X\n")
        self.assertEqual(self.c.eligible(self.mask, "Z"), "absent")
        self.assertEqual(self.c.eligible(self.mask, "H"), "ok")

    def test_random_control_and_ablation(self):
        names = ["A", "C", "H"]
        def match(delete):
            return self.c.replacements("test", "P1", self.mask, names, delete, 40)
        repl = match(names)
        self.assertEqual(repl, match(names))
        self.assertFalse(set(repl) & set(names))
        self.assertNotIn("E", repl)
        self.assertEqual(list(map(self.c.kind, names)), list(map(self.c.kind, repl)))
        self.assertEqual(list(map(self.c.cost, names)), list(map(self.c.cost, repl)))
        self.assertEqual(match(["C"]), ["A", "D", "H"])
        with self.assertRaises(ValueError):
            match(["nonexistent"])

    def test_reference_is_diagnostic(self):
        g = [{"kind": "original", "docs": ["A", "B"]},
             {"kind": "original", "docs": ["E", "C"]},
             {"kind": "alternative", "docs": ["H", "B"]}]
        self.assertEqual(dx.reference(g), ["A", "E", "H", "B", "C"])
        ctx = dx.diagnostic(self.c, "tiny", self.mask, g, 40, 3)
        self.assertEqual(ctx["shown"], ["A", "H", "C"])
        self.assertEqual(ctx["theorem_args"], ["A"])
        self.assertEqual(dx.rating(["H"], g), (1/3, 1))
        self.assertEqual(dx.rating(["A"], g), (1/3, 0))
        # B belongs to the first original group and the complete alternative.
        self.assertEqual(dx.rating(["A", "B"], g), (2/3, 1))
        self.assertEqual(dx.rating(["B", "C"], g), (1, 1))


class ProofChecking(unittest.TestCase):
    def test_intervention_probes(self):
        for name, expected, used in [
                ("probe", ["empty","supplied","replaced"], "Real.sin_two_mul"),
                ("transfer", ["empty","dense_top3","rerank_top3","replace_rank2"],
                 "iSup_iInf_le_iInf_iSup")]:
            folder = RESULTS / name
            logs = t2.read_rows(folder / "checks.jsonl")
            self.assertEqual([x["method"] for x in logs], expected)
            self.assertEqual([x["status"] for x in logs],
                             ["verified" if i == 1 else "proof_compile_error" for i in range(len(logs))])
            [(key, source, _, check)] = replay.files(folder, name)
            self.assertEqual(key, judge.proof_key(logs[1]))
            self.assertIn(used, check["direct_dependencies"])
            self.assertNotIn(used, check["trace"]["type_closure_hits"])
            self.assertEqual(next(folder.glob("*.lean")).read_bytes(), source.encode())

    def test_development_ranking_is_genuine(self):
        folder = RESULTS / "transfer"
        ctx = transfer.inputs()
        self.assertEqual(packet.read(folder/"contexts.jsonl.gz"), ctx)
        for r, j in zip(packet.read(folder/"proofs.jsonl.gz"), packet.tactic_jobs(ctx), strict=True):
            self.assertEqual(r, {k:v for k,v in j.items() if k != "pool"})
        dense, _, deleted = [r["theorem_args"] for r in ctx[1:]]
        self.assertEqual(list(map(len, dense)), list(map(len, deleted)))
        self.assertEqual(set(dense)-set(deleted), {"iSup_iInf_le_iInf_iSup"})

    def test_guard(self):
        for bad in ("by sorry", "by admit", "by exact sorryAx _ true", "by run_tac foo",
                    "by native_decide", "by exact?", "by leansearch", "by run_cmd foo",
                    "by set_option maxHeartbeats 0 in simp", "by apply?", "by #eval x",
                    "by «x»", "by", "import Foo"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                proofs.guard(bad)
        self.assertEqual(proofs.guard("by\n  exact Nat.add_comm _ _"), "by\n  exact Nat.add_comm _ _")
        self.assertNotIn("sorry", proofs.uncomment("by -- sorry\n  /- /- sorry -/ -/ rfl"))
        with self.assertRaises(ValueError):
            proofs.uncomment("by /- never closed")

    def test_no_injected_tactics(self):
        for names in (["A", "A"], ["a, b"], ["foo\naxiom b"], ["x()"], ["a --"]):
            with self.assertRaises(ValueError):
                proofs.automatic(names)

    def test_dev_proofs_bound_to_t2(self):
        dev = RESULTS / "dev"
        env = json.loads((dev/"environment.json").read_bytes())
        self.assertEqual(iv.sha(t2.INSPECTOR), env["inspector"])
        self.assertEqual(iv.sha(Path(t2.__file__)), env["validator"])
        self.assertEqual(iv.sha(dev/"jobs.jsonl"), env["inputs"])
        controls = t2.read_rows(dev/"checks.jsonl")
        self.assertEqual([r["status"] for r in controls],
                         ["verified", "verified", "proof_compile_error"])
        pairs = dev_pairs()
        for r, check in zip(t2.read_rows(dev/"jobs.jsonl"), controls, strict=True):
            task, ref = pairs[r["id"]]
            self.assertEqual(judge.proof_key(r), judge.proof_key(check))
            body = proofs.automatic([] if r["method"] == "empty" else r["pool"])
            self.assertEqual(r["proof"], body)
            src = t2.fill(task["formal_statement"], ref, dict(id=r["id"], proof=body,
                          formal_sha256=ref["formal_sha256"]))
            self.assertEqual(t2.digest(src.encode()), check["candidate_sha256"])
        self.assertIn("Nat.pow_add", controls[1]["direct_dependencies"])
        self.assertNotIn("Nat.pow_add", controls[1]["trace"]["type_closure_hits"])


class Statistics(unittest.TestCase):
    def test_alternate_route_and_primary_endpoint(self):
        # Synthetic outcomes test denominators only and never leave memory.
        zeros = dict.fromkeys(("pool_recall", "pool_covered", "shown_recall", "shown_covered",
                               "tactic_recall", "tactic_covered", "shown_n", "tactic_n",
                               "context_cost", "input_tokens", "output_tokens", "compiles",
                               "inspections", "allocated_generation_s", "check_s"), 0)
        rows = [dict(id=str(i), method=m, solved=int(i == 3 and m == "P3"), **zeros,
                     automation="verified" if i == 3 and m == "P3" else "proof_compile_error")
                for i in range(50) for m in cx.METHODS]
        rows.append({"method": "P3_mask", "id": "2", "solved": 1})
        stats, contrasts = report.aggregate(rows, ["automation"])
        self.assertEqual(contrasts[0]["net_pp"], 2)
        self.assertEqual(contrasts[0]["gained_ids"], "3")
        self.assertEqual(sum(r["primary"] for r in contrasts), 1)
        self.assertEqual(next(r for r in stats if r["method"] == "P3")["shown0_verified1"], 1)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            report.aggregate(rows[1:], ["automation"])

    def test_binding_and_ablation(self):
        jobs = t2.read_rows(RESULTS / "dev/jobs.jsonl")
        rows = t2.read_rows(RESULTS / "dev/checks.jsonl")
        yes, job = rows[1], jobs[1]
        report.verify_check(yes, job, job["proof"], *dev_pairs()[job["id"]])
        for change in (dict(replayed=False), dict(axioms=["sorryAx"]), dict(imported_target=True),
                       dict(candidate_sha256="forged"), dict(compiler_calls=0)):
            with self.assertRaises(ValueError):
                report.verify_check({**yes, **change}, job, job["proof"], *dev_pairs()[job["id"]])
        ctx = {"theorem_args": ["Nat.add_comm", "Nat.pow_add"]}
        self.assertEqual(packet.candidates_to_remove(ctx, [yes]), (["Nat.pow_add"], "direct"))
        self.assertEqual(packet.candidates_to_remove(ctx, [rows[0]]), (["Nat.add_comm"], "transitive"))
        self.assertEqual(packet.candidates_to_remove(ctx, [rows[2]]), ([], "none"))
        self.assertEqual(packet.candidates_to_remove(ctx, [rows[2]], fallback=True),
                         (["Nat.add_comm"], "first_theorem"))

    def test_ledger_does_not_silently_deduplicate(self):
        fake = {"id": "dev", "method": "P0", "pool": [], "theorem_args": []}
        with self.assertRaises(ValueError):
            packet.index([fake, fake])
        with self.assertRaises(ValueError):
            packet.make_job(fake, 2, None)
        self.assertIsNone(packet.make_job(fake, 2, None, "no_proof")["proof_sha256"])
        jobs = packet.tactic_jobs([fake])
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)
            packet.save_ledger(p, jobs, ["automation"], cx.SEED, "test")
            result = packet.read(p/"proofs.jsonl.gz")
        self.assertEqual(result[0]["proof"], proofs.automatic([]))

    def test_paired_and_missing(self):
        a, b = dict(enumerate([1, 0, 1, 1, 0])), dict(enumerate([1, 0, 0, 0, 1]))
        s = dx.paired(a, b, 500)
        self.assertEqual([s[k] for k in ("both", "neither", "gained", "lost", "net_pp")],
                         [1, 1, 2, 1, 20.0])
        with self.assertRaises(ValueError):
            dx.paired(a, {0: 0})

    def test_all_tied_does_not_mean_equivalent(self):
        a = dict.fromkeys(range(50), 0)
        s = dx.paired(a, a, 100)
        self.assertEqual(s["degenerate"], 1)
        self.assertAlmostEqual(s["discordance_upper95_pp"], 5.8155, 3)
        self.assertEqual(s["exact_p"], 1.0)
        b = {i:int(i<6) for i in a}
        self.assertEqual(dx.paired(b, a, 100)["exact_p"], .03125)
