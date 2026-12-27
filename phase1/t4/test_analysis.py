"""Offline regression tests for T4 evidence and non-scoring diagnostics."""
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch

from .. import validator as t2
from . import case, cold, details, dev, inventory as iv, packet, recount, report, run, verify


class Evidence(unittest.TestCase):
    def test_frozen_plan_and_preflight(self):
        plan, digest = run.load_plan()
        self.assertEqual(digest, recount.DECLARED)
        self.assertEqual(plan["primary"], ["P3", "P0"])
        self.assertEqual(plan["check"]["attempts_per_cell"], len(plan["engines"]))
        recount.confirm_preflight()

    def test_recover_and_detect_edited_script(self):
        folder = iv.HERE / "results/dev"
        jobs = packet.index(packet.read(folder / "jobs.jsonl"), report.KEY)
        checks = packet.index(packet.read(folder / "checks.jsonl"), report.KEY)
        key = next(k for k in jobs if k[1] == "empty")
        job = jobs[key]
        ledger = {key: dict(job, engine="automation")}
        contexts = {key[:2]: {"theorem_args": []}}
        data = (dev.dev_pairs(), contexts, ledger, jobs, checks)
        code, _, _ = case.recover(data, key)
        self.assertEqual(t2.digest(code.encode()), checks[key]["candidate_sha256"])
        with tempfile.TemporaryDirectory() as d:
            out = Path(d) / "copy.lean"
            case.save(out, code)
            self.assertEqual(out.read_bytes(), code.encode())
            with self.assertRaises(FileExistsError):
                case.save(out, code)
        jobs[key]["proof"] += " "
        with self.assertRaisesRegex(ValueError, "intervention"):
            case.recover(data, key)

    def test_cold_is_not_an_extra_search_group(self):
        checks = {i: dict(status=s, compiler_calls=1) for i, s in
                  enumerate(["verified", "proof_compile_error", "timeout", "environment_error"])}
        checks[4] = dict(status="environment_error", compiler_calls=0)
        self.assertEqual(cold.selected(checks), [0, 2, 3])

    def test_invalid_packing_is_detected(self):
        raw = [f"n{i}" for i in range(50)]
        lookup = {n: i for i, n in enumerate(raw)}
        row = dict(id="test", method="P3", pool=raw, reasons=["not_imported"]+["ok"]*2+["count"]*47,
                   shown=raw[1:3], theorem_args=raw[1:3])
        args = (bytes([0]+[2]*49), lookup, {"max_items": 2, "cap": 99})
        self.assertEqual([len(g) for g in details.stages(row, *args)][:4], [50, 49, 49, 2])
        row["shown"] = list(reversed(row["shown"]))
        with self.assertRaisesRegex(ValueError, "selection"):
            details.stages(row, *args)

    def test_independent_caps(self):
        names = ["abc", "defg", "h", "i"]
        self.assertEqual(details.pack(names, cap=5, count=2), ["abc", "h"])
        self.assertEqual(details.pack(names, count=2), ["abc", "defg"])
        self.assertEqual(details.pack(names, cap=5), ["abc", "h", "i"])

    def test_edited_slot_cost_on_removal(self):
        contexts = {("x", "P3"): {"shown": ["A", "B"]},
                    ("x", "P3_drop"): {"shown": ["C", "B"], "removed": ["A"]}}
        logs = {("x", m, 1): dict(status="proof_compile_error") for _, m in contexts}
        rows = details.sensitivities(contexts, logs, ["automation"])
        self.assertEqual((rows[0]["retained"], rows[0]["added"]), (1, "C"))
        self.assertIsNone(rows[0]["top50_retained"])
        self.assertEqual(rows[0]["identical_order"], 0)
        contexts["x", "P3_drop"]["shown"][0] = "Long"
        with self.assertRaisesRegex(ValueError, "slot length"):
            details.sensitivities(contexts, logs, ["automation"])

    def test_failed_tactic_vs_process_failure(self):
        def cause(text):
            return details.first_error(dict(status="proof_compile_error", detail="Task.lean:9: error: " + text))
        self.assertEqual(cause("invalid \x60grind\x60 theorem"), "grind_rule_rejected")
        self.assertEqual(cause("\x60grind\x60 failed\nsome timeout"), "grind_failed")
        self.assertEqual(cause("(deterministic) timeout"), "lean_heartbeats")
        self.assertEqual(cause("Tactic failed with a nested error:\n(deterministic) timeout"),
                         "lean_heartbeats")
        record = {"status": "proof_compile_error", "detail":
                  "Task.lean:24:193: error(lean.synthInstanceFailed): failed to synthesize instance"
                  "\nTask.lean:29:4: error: \x60grind\x60 failed"}
        self.assertEqual(details.first_error(record), "missing_instance")
        self.assertEqual(details.first_error(dict(status="environment_error")), "environment_error")

    def test_no_independent_credit_for_duplicate_key(self):
        row = {"id": "x", "method": "P3", "attempt": 1}
        with self.assertRaisesRegex(ValueError, "duplicate"):
            verify.keyed([row, row], *report.KEY)


class PublishedLedger(unittest.TestCase):
    results = iv.HERE / "results"

    def test_diagnostic_clock_and_no_score_edits(self):
        dest = self.results / "cold.jsonl"
        rows = packet.read(dest)
        clock = json.loads((self.results / "timing.json").read_bytes())
        cold.audit_clock(clock, self.results, dest, rows)
        with self.assertRaisesRegex(ValueError, "timing record"):
            cold.audit_clock(dict(clock, separate_review_affects_scores=True), self.results, dest, rows)
        clock["budget_through_serial_checks"]["elapsed_s"] += 1
        with self.assertRaisesRegex(ValueError, "wall time"):
            cold.audit_clock(clock, self.results, dest, rows)

    def test_real_attempt_and_exclusion(self):
        data = case.load(self.results)
        code, _, evidence = case.recover(data, ("mathlibmpr_022", "P3", 1))
        self.assertIn("cospherical_of_two_zsmul_oangle_eq_of_not_collinear", code)
        self.assertEqual(details.first_error(evidence["check"]), "missing_instance")
        ctx = data[1]["mathlibmpr_019", "P3_rerank"]
        self.assertEqual(ctx["pool"][3], "MeasureTheory.Filtration.IsRightContinuous")
        self.assertEqual(ctx["reasons"][3], "not_theorem")
        self.assertNotIn(ctx["pool"][3], ctx["shown"])

    def test_unchanged_masked_slots_and_distinct_drop(self):
        rows = verify.keyed(verify.table(self.results / "sensitivity.csv"), "id", "method")
        mask = rows["mathlibmpr_027", "P3_mask"]
        self.assertEqual((mask["top50_retained"], mask["identical_order"]), ("47", "1"))
        drop = rows["mathlibmpr_011", "P3_drop"]
        self.assertEqual(drop["chars_before"], drop["chars_after"])
        self.assertEqual(drop["reason"], "first_theorem")

    def test_independent_recount_rejects_missing_attempt(self):
        read = verify.read
        with patch.object(verify, "read", side_effect=lambda f:
                          read(f)[:-1] if f.name == "checks.jsonl" else read(f)):
            with self.assertRaisesRegex(ValueError, "unpaired logs"):
                verify.verify(self.results)

    def test_independent_recount_rejects_wrong_interval(self):
        table = verify.table
        def altered(f):
            rows = table(f)
            if f.name == "paired.csv":
                rows[0]["hi_pp"] = "1.5"
            return rows
        with patch.object(verify, "table", side_effect=altered):
            with self.assertRaisesRegex(ValueError, "zero discordance"):
                verify.verify(self.results)
