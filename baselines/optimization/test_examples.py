"""Independent vertex enumeration and negative controls for check_examples."""
from fractions import Fraction as Q
from itertools import combinations
import json
from pathlib import Path
import unittest

from check_examples import ROWS, check_lp, report, serialize, sqrt_example


def vertex_max(rows):
    # Bounded nonempty polygons here. Add coordinate axes to the boundary lines.
    lines = rows + (((1, 0), 0), ((0, 1), 0))
    scores = []
    for ((a, b), u), ((c, d), v) in combinations(lines, 2):
        det = a*d - b*c
        if det:
            x, y = Q(d*u - b*v, det), Q(a*v - c*u, det)
            if min(x, y) >= 0 and all(i*x + j*y <= k for (i, j), k in rows):
                scores.append(3*x + 5*y)
    return max(scores)


class ExampleTests(unittest.TestCase):
    def test_lp_optima(self):
        for key, rows, optimum in [("lp_full", ROWS, 36), ("lp_missing_row_3", ROWS[:2], 42)]:
            case = report()[key]
            self.assertTrue(case["accepted"])
            self.assertEqual(case["value"], optimum)
            self.assertEqual(case["value"], vertex_max(rows))

    def test_bad_plans(self):
        case = report()["lp_suboptimal"]
        self.assertTrue(case["primal_feasible"])
        self.assertEqual(case["dual_value"] - case["value"], 5)
        self.assertFalse(case["accepted"])
        replay = report()["lp_rechecked_full"]
        self.assertFalse(replay["primal_feasible"])
        self.assertFalse(replay["accepted"])

    def test_invalid_dual(self):
        # Both fake certificates match the primal value. Check sign and coverage.
        for point, prices in [((0, 6), (-3, Q(1, 2), 2)), ((2, 6), (9, 0, 0))]:
            case = check_lp(ROWS, point, prices)
            self.assertEqual(case["value"], case["dual_value"])
            self.assertFalse(case["accepted"])
        with self.assertRaises(ValueError):
            check_lp(ROWS, (2, 6), (0, 1.5, 1))

    def test_sqrt_domain(self):
        data = sqrt_example()
        self.assertEqual(data["original"],
                         dict(x=(0, -1), x_squared=(2, 0), y=(-3, -2),
                              radicand=(3, 1), domain_implied=True))
        self.assertTrue(data["tie_broken"])
        for row in data["modified"]:
            self.assertLessEqual(row["x"]**2, 2)
            self.assertEqual(row["radicand"], -row["x"] - 3)
            self.assertLess(row["radicand"], 0)
            self.assertEqual(row["sqrt_squared"], 0)

    def test_saved_results(self):
        data = Path(__file__).with_name("results.json").read_text(encoding="utf-8")
        self.assertEqual(data, serialize())
        self.assertEqual(json.loads(data)["lp_full"]["multipliers"], [0, "3/2", 1])


if __name__ == "__main__":
    unittest.main()
