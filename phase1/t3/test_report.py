"""Adversarial and small deterministic checks for the rescorable rankings."""
import gzip
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from .archive import permutation, validate_trace, write_rankings
from .prepare import plan_data
from .plot import ticks
from .report import (check_mapping, checked_rank, decode, key, metrics, paired,
                     resource_summary, transitions)


class TestReports(unittest.TestCase):
    def setUp(self):
        self.q = dict(task="MPR", id="dev", style="joint", exclude="target", gold=[
            {"kind": "original", "docs": ["one", "one.alt"]},
            {"kind": "original", "docs": ["two"]},
            {"kind": "alternative", "docs": ["other"]}])
        self.item = dict(task="MPR", id="dev", style="joint", method="a", retrieved=["one"])

    def test_coverage_routes(self):
        self.assertEqual(metrics(self.q, ["one.alt", "two"])["Covered@50"], 1)
        self.assertEqual(metrics(self.q, ["one"])["Covered@50"], 0)
        self.assertEqual(metrics(self.q, ["other"])["Covered@50"], 1)
        self.assertAlmostEqual(metrics(self.q, ["one.alt", "two"])["Recall_group@50"], 2/3)
        result = metrics(self.q, ["x"] * 50 + ["other"])
        self.assertEqual((result["Covered@50"], result["pool"]), (0, 1))

    def test_strict(self):
        for bad in (["target"], ["x", "x"], [" x"], ["x::3"], [None], "text",
                    [str(i) for i in range(101)]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                checked_rank(dict(self.item, retrieved=bad), self.q, "a")
        self.assertEqual(checked_rank(dict(self.item, retrieved=[]), self.q, "a"), [])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fixture.gz"
            for n in (0, 2):
                with gzip.open(path, "wt") as f:
                    f.write((json.dumps(self.item) + "\n") * n)
                with self.assertRaises(ValueError):
                    decode(path, [self.q], ["a"])

    def test_qr_notation_is_literal(self):
        question = dict(self.q, task="QR", exclude=None)
        item = dict(self.item, task="QR", retrieved=["Multiset.term_::ₘ_", "NzsNum.term_::_"])
        self.assertEqual(checked_rank(item, question, "a"), item["retrieved"])
        for name in ("Mathlib::foo", "foo::5", "Multiset.term_::ₘ_::2", "Other.term_::_"):
            with self.assertRaises(ValueError):
                checked_rank(dict(item, retrieved=[name]), question, "a")

    def test_stable_prefix_evidence(self):
        prob = np.array([.4, .4, .9])
        self.assertEqual(permutation(prob, 4), [2, 0, 1, 3])
        by_id, by_name = {}, {}
        check_mapping(["a", "b", "c", "d"], ["c", "a", "b", "d"], [1, 2, 3, 4], prob,
                      by_id, by_name)
        with self.assertRaises(ValueError):
            check_mapping(["a", "b", "c", "d"], ["c", "b", "a", "d"], [1, 2, 3, 4], prob,
                          by_id, by_name)
        with self.assertRaises(ValueError):
            check_mapping(["a"], ["a"], [999], np.array([1.]), by_id, by_name)

    def test_encoded_rankings(self):
        z = {"row": [[1, 0, 2]], "r_yes": np.array([[0.1, 0.7, 0.7]])}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "fixture.gz"
            write_rankings(path, [self.q], 0, ["one", "two", "three"], z, dict(methods=["a", "b"]))
            data = decode(path, [self.q], ["a", "b"])
            self.assertEqual(data["a"][key(self.q)], ["two", "one", "three"])
            self.assertEqual(data["b"][key(self.q)], ["one", "three", "two"])

    def test_cluster_bootstrap(self):
        # Within-cluster aliases cancel exactly. A row-wise bootstrap would not.
        n, bounds = paired(np.array([[1.], [-1.], [0.]]), ["a", "a", "b"], 1, 500)
        self.assertEqual(n, 2)
        np.testing.assert_array_equal(bounds, [[0., 0.]])
        self.assertEqual(transitions(np.array([1, 2, 3]), np.array([1, 0, 4])),
                         dict(better=1, worse=1, same=1))

    def test_chart_units_include_zero(self):
        for lo, hi in ((-.12, -.10), (.25, .51), (0., 0.), (-.03, .12)):
            for factor in (1, 100):
                axis = ticks([dict(lo=lo, hi=hi)], factor)
                self.assertIn(0, axis)
                self.assertLess(axis[0], axis[-1])
                self.assertLessEqual(axis[0], lo * factor)
                self.assertGreaterEqual(axis[-1], hi * factor)

    def test_trace(self):
        plan = plan_data()
        n, k = 3, 100
        z = dict(row=np.tile(np.arange(k, dtype=np.int32), (n, 1)), cosine=np.ones((n, k)),
                 r_yes=np.zeros((n, k)), r_lengths=np.full((n, k), 300), r_cuts=np.zeros((n, k)),
                 q_tokens=np.ones(n), q_cut=np.zeros(n), q_elapsed_s=np.ones(n),
                 r_prefix=np.full(n, 50), r_calls=np.full(n, k+1),
                 r_elapsed_s=np.ones(n), r_token_s=np.zeros(n))
        validate_trace(z, n, plan)
        self.assertEqual(resource_summary(z, 2)["main"]["rank_processed_tokens"], 50100)
        for name, value in (("r_cuts", 1), ("r_yes", 1.1), ("cosine", np.nan),
                            ("row", 2), ("r_prefix", 300), ("q_tokens", 2049), ("r_calls", 100)):
            copy = z[name].copy()
            copy.flat[0] = value
            with self.subTest(name=name), self.assertRaises(ValueError):
                validate_trace({**z, name: copy}, n, plan)


if __name__ == "__main__":
    unittest.main()
