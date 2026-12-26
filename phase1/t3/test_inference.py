"""Small offline invariants. No accelerator, runtime DLLs or corpus required."""
import io
import pickle
import unittest

import numpy as np

from . import corpus
from .dense import search, top, validate_vectors, check_header, reference_check
from .native import Engine, batches, shared_length
from .prepare import plan_data, rows_and_masks, frozen_ok


class TestIndex(unittest.TestCase):
    def test_full_sort(self):
        rng = np.random.default_rng(20261219)
        docs = rng.normal(size=(123, 16)).astype(np.float32)
        docs[120] = docs[0]
        docs /= np.linalg.norm(docs, axis=1, keepdims=True)
        q = docs[:13].copy()
        exact = np.einsum("ik,jk->ij", q, docs, dtype=np.float64)
        reference = np.argsort(-exact.astype(np.float32), kind="stable")[:, :17]
        for block in (1, 9, 17, 128):
            scores, ids, _ = search(q, docs, 17, block)
            np.testing.assert_array_equal(reference, ids)
            report = reference_check(q, docs, scores, ids, [0, 5])
            self.assertEqual(report[0]["matching_positions"], 17)
            ids[0, 0] = 20
            with self.assertRaises(ValueError):
                reference_check(q, docs, scores, ids, [0])

    def test_ties_at_cut(self):
        scores, ids = top(np.array([3, 4, 3, 3, 2]), np.array([7, 9, 8, 1, 2]), 2)
        self.assertEqual(ids.tolist(), [9, 1])
        self.assertEqual(scores.tolist(), [4, 3])

    def test_bad_vectors(self):
        for v in ([[0]], [[2]], [[np.nan]], [[np.inf]]):
            with self.assertRaises(ValueError):
                validate_vectors(np.array(v, dtype=np.float32))
        with self.assertRaises(ValueError):
            search(np.eye(3, dtype="f"), np.eye(3, dtype="f"), 4)

    def test_header(self):
        f = io.BytesIO()
        np.save(f, np.zeros((5, 2), np.float32))
        f.seek(0)
        check_header(f, (5, 2), "<f4")
        self.assertEqual(len(f.read()), 40)
        f.seek(0)
        with self.assertRaises(ValueError):
            check_header(f, (2, 5), "<f4")

    def test_restrict_pickle(self):
        with self.assertRaises(pickle.UnpicklingError):
            corpus.Plain(io.BytesIO(pickle.dumps(str))).load()


class TestTokenization(unittest.TestCase):
    def test_exact_document(self):
        row = dict(kind="theorem", name=["Foo", "bar"], informal_name="sample",
                   informal_description="abc", type="True", value="hidden")
        self.assertEqual(corpus.represent(row),
                         "Represent the following mathematical theorem in lean repository for semantic search: \n"
                         " Informal content: \n ['theorem']: sample: abc \n Formal content: \n Foo.bar True := by sorry")
        row.update(kind="definition", informal_description="x" * 10001)
        text = corpus.represent(row)
        self.assertTrue(text.endswith("Foo.bar True hidden"))
        self.assertIn("x" * 10000 + "...(truncated)", text)
        self.assertTrue(corpus.prompt("λ").endswith("instance.. Query: λ"))

    def test_truncation(self):
        model = Engine.__new__(Engine)
        model.prefix, model.suffix, model.limit = [41], [42, 43], 6
        model.tokens = lambda x: list(range(len(x)))
        self.assertEqual(model.embed_tokens("x" * 8), ([0, 1, 2, 3, 4, 151643], 3))
        row, n = model.rank_tokens("abc", "def")
        self.assertEqual(row, [41, 0, 1, 2, 42, 43])
        self.assertEqual(n, len(corpus.pair("abc", "def")) - 3)

    def test_reference_eos(self):
        from .token_check import reference_query
        for size in (2, 5, 8):
            full = list(range(size)) + [151643]
            self.assertEqual(reference_query(full, 6), full[:-1][:5] + [151643])
        with self.assertRaises(ValueError):
            reference_query([0, 1, 2], 3)

    def test_common_prefix_and_slots(self):
        self.assertEqual(shared_length([[0, 9], [0, 7], [0, 9]]), 1)
        self.assertEqual(shared_length([[0, 9], [0, 9]]), 1)
        self.assertEqual(shared_length([[0], [1]]), 0)
        groups = list(batches([[0, 1], [2], [3], [4, 5]], 2, 3))
        self.assertEqual(groups, [[[0, 1], [2]], [[3], [4, 5]]])
        with self.assertRaises(ValueError):
            list(batches([[0, 1, 2]], 1, 2))


class TestExport(unittest.TestCase):
    def test_original_inputs_and_masks(self):
        plan = plan_data()
        rows, masks = rows_and_masks(plan)
        frozen_ok(rows, plan)
        self.assertEqual(len(rows), 1084)
        self.assertEqual([r["text"].count("[MASK]") for r in masks], [2, 1])
        self.assertEqual(rows[986]["text"].count("IsNonarchimedean"), 2)
        self.assertEqual(rows[986]["gold"], masks[0]["gold"])
        self.assertEqual(len(set(r["text"] for r in rows)), 1083)


if __name__ == "__main__":
    unittest.main()
