# SPDX-License-Identifier: Apache-2.0
"""Independent integer check of AlphaEvolve's published <2,4,5> example."""
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parent
N, M, P, TERMS, SCALE = 2, 4, 5, 32, 2


def read_factors():
    data = json.loads((ROOT / "decomposition_245.json").read_text(encoding="utf-8"))
    if (data["dimensions"], data["terms"], data["scale"]) != ([N, M, P], TERMS, SCALE):
        raise ValueError("Expected the published <2,4,5> example with 32 half-integral terms")
    for key, rows in zip("UVW", (N*M, M*P, P*N)):
        matrix = data[key]
        if not isinstance(matrix, list) or len(matrix) != rows:
            raise ValueError(f"Wrong row count for {key}")
        for row in matrix:
            if not isinstance(row, list) or len(row) != TERMS or any(type(x) is not int for x in row):
                raise ValueError(f"Expected {TERMS} integer entries per row in {key}")
    return data["U"], data["V"], data["W"]


def check(u, v, w):
    """Check all coefficients of A[i,j] B[s,t] in each output (AB)[l,k]."""
    mismatches = 0
    first = None
    checked = 0
    for a, left in enumerate(u):
        i, j = divmod(a, M)
        for b, right in enumerate(v):
            s, t = divmod(b, P)
            for c, output in enumerate(w):
                k, ell = divmod(c, N)  # W encodes the transpose of the product.
                expected = SCALE**3 if (i, j, t) == (ell, s, k) else 0
                actual = sum(left[r] * right[r] * output[r] for r in range(TERMS))
                checked += 1
                if actual != expected:
                    mismatches += 1
                    if first is None:
                        first = {"index": [a, b, c], "scaled_expected": expected, "scaled_actual": actual}
    return {"checked": checked, "mismatches": mismatches, "first_mismatch": first,
            "accepted": mismatches == 0}


def main():
    u, v, w = read_factors()
    original = check(u, v, w)
    # Change one scaled coefficient in memory only.
    changed = [row.copy() for row in u]
    changed[0][0] += 1
    negative = check(changed, v, w)
    report = {
        "sample": "decomposition_245",
        "dimensions": [N, M, P],
        "terms": TERMS,
        "tensor_scale": SCALE**3,
        "original": original,
        "mutation": {"entry": "U[0][0]", "scaled_from": u[0][0], "scaled_to": changed[0][0]},
        "negative_control": negative,
    }
    print(json.dumps(report, indent=2))
    if original["checked"] != 1600 or negative["checked"] != 1600:
        raise SystemExit("Unexpected coefficient count")
    if not original["accepted"] or negative["accepted"]:
        raise SystemExit("Original must pass and the negative control must fail")


if __name__ == "__main__":
    main()
