"""Run from this folder with python -B -m unittest -v test_engine."""

import json
import random
import unittest
from copy import deepcopy
from unittest.mock import patch

import engine


def instance(goal, rows=None, gap=0):
    family = "interval" if goal in engine.INTERVAL else "sequence"
    if rows is None:
        if family == "interval":
            rows = [[9, 10, 3], [10, 11, 3], [9, 11, 10], [11, 12, 4]]
        else:
            rows = [[4, 8, 20], [1, 1, 30], [2, 4, 10]]
    return dict(family=family, objective=goal, jobs=rows, gap=gap, mode="standard")


ALL = engine.INTERVAL + engine.SEQUENCE


class EngineTests(unittest.TestCase):
    def check_result(self, task, expected=None):
        original = deepcopy(task)
        prop = engine.solve(task, task["objective"])
        self.assertEqual(original, task)
        prop = json.loads(json.dumps(prop))
        self.assertTrue(engine.verify(task, prop))
        self.assertEqual(prop["claim"], engine.value(task, prop))
        self.assertEqual(prop["claim"], engine.oracle(task))
        if expected is not None:
            self.assertEqual(expected, prop["claim"])
        self.assertEqual(original, task)
        return prop

    def test_campaigns(self):
        self.check_result(instance("count"), 3)
        prop = self.check_result(instance("weight"), 14)
        self.assertEqual([2, 3], prop["plan"])
        self.assertEqual([0, 3, 6, 10, 14], prop["certificate"]["upper"])
        self.check_result(instance("rooms"), 2)
        for goal, expected in zip(engine.INTERVAL, [2, 10, 3]):
            task = instance(goal, gap=1)
            self.check_result(task, expected)
            self.assertFalse(engine.verify(task, prop))
            self.assertIsNone(engine.value(task, prop))

    def test_signed_lateness_and_ties(self):
        self.check_result(instance("lateness"), -8)
        for goal, expected in zip(engine.SEQUENCE, [6, 18, -6]):
            self.check_result(instance(goal, [[2, 3, 10], [2, 3, 10]]), expected)
        for goal in ALL:
            self.check_result(instance(goal, [[1, 2, 3]]))

    def test_exact_integer_order(self):
        k = 10**50
        prop = self.check_result(instance("wcompletion", [[k + 1, k, 1], [k, k, 1]]))
        self.assertEqual([1, 0], prop["plan"])

    def test_boundaries_and_duplicate_jobs(self):
        for gap in (0, 1, 2):
            for goal in engine.INTERVAL:
                self.check_result(instance(goal, [[2, 3, 2], [0, 1, 5], [2, 3, 4]], gap))
        for goal in engine.INTERVAL:
            self.check_result(instance(goal, [[0, 1, 2]] * 7))
            self.check_result(instance(goal, [[k, k + 1, 2] for k in range(7)]))

    def test_deterministic_random_crosscheck(self):
        rng = random.Random(230628)
        for n in range(1, 8):
            for trial in range(12):
                starts = [rng.randrange(10) for _ in range(n)]
                rows = [[s, s + rng.randint(1, 5), rng.randint(1, 7)] for s in starts]
                jobs = [[rng.randint(1, 8), rng.randint(1, 9), rng.randint(1, 40)]
                        for _ in starts]
                for goal in ALL:
                    with self.subTest(goal=goal, n=n, trial=trial):
                        task = (instance(goal, rows, trial % 3) if goal in engine.INTERVAL
                                else instance(goal, jobs))
                        self.check_result(task)

    def test_malformed_input(self):
        good = instance("count")
        prop = engine.solve(good, "count")
        bad_tasks = [None, [], 3, {}, {**good, "extra": 1}, instance("completion", gap=1)]
        for key in good:
            bad_tasks.append({k: v for k, v in good.items() if k != key})
        for key, values in {
            "family": ["sequence", "other", 1, []],
            "objective": ["completion", "other", 0, {}],
            "mode": ["online", None, {}],
            "gap": [True, -1, 1.0, "1"],
            "jobs": [[], {}, (), [1], [[0, 1]], [[0, 1, 2, 3]], [(0, 1, 2)],
                     [[False, 1, 2]], [[0, 1, 0]], [[1, 1, 2]], [[-1, 2, 1]], [[0, 1.0, 2]]],
        }.items():
            bad_tasks.extend({**good, key: v} for v in values)
        for row in ([0, 1, 1], [1, 0, 1], [1, 1, 0], [1, True, 2]):
            bad_tasks.append(instance("completion", [row]))
        for task in bad_tasks:
            with self.subTest(task=task):
                self.assertFalse(engine.valid(task))
                self.assertFalse(engine.verify(task, prop))
                self.assertIsNone(engine.value(task, prop))
                with self.assertRaises(ValueError):
                    engine.solve(task, "count")
                with self.assertRaises(ValueError):
                    engine.oracle(task)
        for method in ("completion", "other", None, [], True):
            with self.assertRaises(ValueError):
                engine.solve(good, method)
        with self.assertRaises(ValueError):
            engine.oracle(instance("completion", [[1, 1, 1]] * 8))

    def test_distinct_compatibility_and_objective_checks(self):
        task = instance("weight")
        prop = engine.solve(task, "count")
        self.assertEqual(3, prop["claim"])
        self.assertEqual(10, engine.value(task, prop))
        self.assertFalse(engine.verify(task, prop))
        self.assertIsNone(engine.value(instance("rooms"), prop))
        self.assertIsNone(engine.value(instance("completion"), prop))
        for goal in ALL:
            family = engine.INTERVAL if goal in engine.INTERVAL else engine.SEQUENCE
            for method in family:
                task = instance(goal)
                prop = engine.solve(task, method)
                self.assertEqual(goal == method, engine.verify(task, prop))
                if ("rooms" in (goal, method)) and goal != method:
                    self.assertIsNone(engine.value(task, prop))
                else:
                    self.assertIsNotNone(engine.value(task, prop))
                self.assertEqual(prop["claim"], engine.oracle(instance(method)))

    def test_malformed_proposals_and_replay(self):
        for goal in ALL:
            task = instance(goal)
            good = engine.solve(task, goal)
            for bad in (None, False, [], {}, 0):
                self.assertFalse(engine.verify(task, bad))
            for key in good:
                self.assertFalse(engine.verify(task, {k: v for k, v in good.items() if k != key}))
                for bad in (None, False, [], [True], {}, "wrong", 1.0):
                    self.assertFalse(engine.verify(task, {**good, key: bad}))
            cert = good["certificate"]
            for key in cert:
                for bad in (None, False, [], [True], {}, "wrong", 1.0):
                    prop = {**good, "certificate": {**cert, key: bad}}
                    self.assertFalse(engine.verify(task, prop))
            changed = deepcopy(task)
            changed["jobs"][0][2] += 1
            self.assertFalse(engine.verify(changed, good))
            task["jobs"][0][2] += 1
            self.assertNotEqual(task, good["certificate"]["input"])
        task = instance("count", [[0, 1, 1]])
        good = engine.solve(task, "count")
        self.assertFalse(engine.verify(task, {**good, "claim": True}))
        good["certificate"]["input"]["gap"] = False
        self.assertFalse(engine.verify(task, good))

    def test_bad_plans(self):
        for goal in ALL:
            task = instance(goal)
            prop = engine.solve(task, goal)
            for plan in ([-1], [0, 0], [4], [True], [0.0], [[0]], [0, 0, 0, 0]):
                self.assertIsNone(engine.value(task, {**prop, "plan": plan}))
        task = instance("weight")
        self.assertEqual(0, engine.value(task, {"method": "weight", "plan": []}))
        self.assertIsNone(engine.value(task, {"method": "weight", "plan": [0, 2]}))

    def test_feasible_but_suboptimal(self):
        for goal, plan in (("count", [2, 3]), ("weight", [0, 1, 3]),
                           ("rooms", [0, 1, 2, 3]), ("completion", [0, 1, 2]),
                           ("wcompletion", [1, 0, 2]), ("lateness", [1, 0, 2])):
            task = instance(goal)
            prop = engine.solve(task, goal)
            prop["plan"] = plan
            score = engine.value(task, prop)
            self.assertIsNotNone(score)
            self.assertNotEqual(prop["claim"], score)
            prop["claim"] = score
            if goal == "count":
                prop["certificate"]["points"] = [9, 11]
            if goal == "weight":
                prop["certificate"]["upper"] = [0, 3, 6, 6, 10]
            self.assertFalse(engine.verify(task, prop))

    def test_independent_checker_and_oracle(self):
        for goal in ALL:
            task = instance(goal)
            prop = engine.solve(task, goal)
            with patch.object(engine, "solve", side_effect=AssertionError):
                with patch.object(engine, "oracle", side_effect=AssertionError):
                    self.assertTrue(engine.verify(task, prop))
                with patch.object(engine, "verify", side_effect=AssertionError), \
                     patch.object(engine, "value", side_effect=AssertionError):
                    self.assertEqual(engine.oracle(task), prop["claim"])
        task = instance("weight")
        prop = engine.solve(task, "weight")
        prop["certificate"]["upper"] = [0, 4, 8, 10, 14]  # Slack is allowed.
        self.assertTrue(engine.verify(task, prop))


if __name__ == "__main__":
    unittest.main()
