"""Offline regression tests. No toolchain or network access needed."""
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

if __package__:
    from . import validator as v
else:
    import validator as v


class ValidatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pairs = v.tasks()
        cls.row, cls.ref = cls.pairs["mathlibmpr_003"]

    def test_proof_only_and_all_suffixes_preserved(self):
        for key, (row, ref) in self.pairs.items():
            with self.subTest(id=key):
                proof = "by\n  exact h"
                request = dict(id=key, formal_sha256=ref["formal_sha256"], proof=proof)
                filled = v.fill(row["formal_statement"], ref, request)
                prefix, suffix = row["formal_statement"].split("sorry")
                self.assertEqual(filled, prefix + "(\n  by\n    exact h\n)" + suffix)
                self.assertNotIn("sorry", filled)

    def test_invalid_request_does_not_start_lean(self):
        rt = Mock()
        request = dict(id=self.row["id"], formal_sha256=self.ref["formal_sha256"], proof="rfl")
        for patch in [dict(id="mathlibmpr_006"), dict(formal_sha256="0"*64),
                      dict(extra="imports"), dict(proof=""), dict(proof=4),
                      dict(proof="rfl)"), dict(proof="theorem other : True := trivial")]:
            result = v.evaluate(rt, self.row, self.ref, request | patch)
            self.assertEqual(result["status"], "invalid_submission")
        rt.call.assert_not_called()

    def test_altered_source_and_offset(self):
        req = dict(id=self.row["id"], formal_sha256=self.ref["formal_sha256"], proof="rfl")
        with self.assertRaises(ValueError):
            v.fill(self.row["formal_statement"] + " ", self.ref, req)
        altered = self.ref | {"hole": dict(start_byte=0, end_byte=5)}
        with self.assertRaises(ValueError):
            v.fill(self.row["formal_statement"], altered, req)

    def test_runtime_failures_not_misreported_as_math(self):
        with TemporaryDirectory() as path:
            rt = v.Runtime(str(Path(path) / "bin/lean"), {"LEAN_PATH": path}, {}, Path(path))
            rt.call = Mock(side_effect=subprocess.TimeoutExpired("lean", 600))
            self.assertEqual(v.evaluate(rt, self.row, self.ref)["status"], "timeout")
            rt.call = Mock(side_effect=FileNotFoundError("missing executable"))
            self.assertEqual(v.evaluate(rt, self.row, self.ref)["status"], "environment_error")
            rt.call = Mock(return_value=subprocess.CompletedProcess([], 1, "unknown module prefix", ""))
            self.assertEqual(v.evaluate(rt, self.row, self.ref)["status"], "environment_error")

    def test_inspector_requires_positive_kernel_record(self):
        rt = v.Runtime(str(v.ROOT / "bin/lean"), {"LEAN_PATH": "placeholder"}, {}, v.ROOT)
        fake = dict(status="verified", target="keep", imported_target=False, replayed=True,
                    local_axioms=[], axioms=[], matching_imported_types=[])
        for diff in [dict(replayed=False), dict(imported_target=True), dict(target="wrong"),
                     dict(local_axioms=["local"]), dict(axioms=["sorryAx"]), dict(axioms=["unexpected"])]:
            stdout = "AIL_JSON:" + json.dumps(fake | diff)
            rt.call = Mock(return_value=subprocess.CompletedProcess([], 0, stdout, ""))
            with self.assertRaises(ValueError):
                v.inspect(rt, Path("."), "keep", "template", "answer")
        rt.call = Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
        self.assertEqual(v.inspect(rt, Path("."), "keep", "t", "a")["status"], "inspector_error")
        stdout = "AIL_JSON:" + json.dumps(fake | {"matching_imported_types": ["old"]})
        rt.call = Mock(return_value=subprocess.CompletedProcess([], 0, stdout, ""))
        self.assertEqual(v.inspect(rt, Path("."), "keep", "t", "a")["status"], "imported_type_match")

    def test_configuration(self):
        self.assertEqual(set(v.SETTINGS["allowed_axioms"]), {"propext", "Classical.choice", "Quot.sound"})
        self.assertEqual(v.CONFIG["primary"]["denominator"], len(self.pairs))
        self.assertEqual(v.PINS["corpus_sha256"],
                         json.loads((v.freeze.BASE / "sources.json").read_bytes())["sha256"])
        self.assertEqual(v.TIMEOUT, 600)


if __name__ == "__main__":
    unittest.main()
