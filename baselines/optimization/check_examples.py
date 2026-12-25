"""Independent arithmetic checks of two README examples. No Lean code is run."""
from fractions import Fraction as Q
import json
from pathlib import Path


# Maximize c.x for x >= 0 and A.x <= b. Rows are (A_i, b_i).
C = (3, 5)
ROWS = (((1, 0), 4), ((0, 2), 12), ((3, 2), 18))


def dot(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def check_lp(rows, point, multipliers):
    """Check a primal/dual pair using only exact rationals."""
    if len(point) != len(C) or len(multipliers) != len(rows):
        raise ValueError("wrong certificate dimensions")
    if any(type(v) not in (int, Q) for v in (*point, *multipliers)):
        raise ValueError("rational numbers required")
    a, b = zip(*rows)
    primal = min(point) >= 0 and all(dot(r, point) <= t for r, t in rows)
    dual = min(multipliers) >= 0 and all(
        dot(col, multipliers) >= c for col, c in zip(zip(*a), C, strict=True)
    )
    value, bound = dot(C, point), dot(b, multipliers)
    return dict(point=point, multipliers=multipliers, primal_feasible=primal,
                dual_feasible=dual, value=value, dual_value=bound,
                accepted=primal and dual and value == bound)


def sqrt_example():
    # Coefficient pairs (a,b) denote a + b*sqrt(2). Use exact arithmetic.
    a, b = 0, -1
    shift, limit = 3, 2  # y = 2*x - shift and x^2 <= limit
    x_sq = (a*a + 2*b*b, 2*a*b)
    y = (2*a - shift, 2*b)
    t = (a - y[0], b - y[1])
    # The modified problem uses y = 2*x + 3 and omits x-y >= 0.
    # Real.sqrt(t)^2 = max(0,t), including on negative inputs.
    witnesses = []
    for x in (0, -1):
        u = x - (2*x + 3)
        witnesses.append(dict(x=x, radicand=u, sqrt_squared=max(0, u)))
    first, second = witnesses
    return dict(original=dict(x=(a, b), x_squared=x_sq, y=y, radicand=t,
                              domain_implied=shift >= 0 and shift**2 >= limit),
                modified=witnesses,
                tie_broken=(first["sqrt_squared"] == second["sqrt_squared"]
                            and first["radicand"] != second["radicand"]))


def report():
    dual = (0, Q(3, 2), 1)
    return {
        "cvxlean_example": sqrt_example(),
        "lp_full": check_lp(ROWS, (2, 6), dual),
        "lp_suboptimal": check_lp(ROWS, (2, 5), dual),
        "lp_missing_row_3": check_lp(ROWS[:2], (4, 6), (3, Q(5, 2))),
        "lp_rechecked_full": check_lp(ROWS, (4, 6), dual),
    }


def serialize():
    def number(q):
        return q.numerator if q.denominator == 1 else str(q)
    return json.dumps(report(), indent=2, default=number) + "\n"


if __name__ == "__main__":
    output = serialize()
    Path(__file__).with_name("results.json").write_text(output, encoding="utf-8", newline="\n")
