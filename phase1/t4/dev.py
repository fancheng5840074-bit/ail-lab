"""Outside MathlibMPR, test submission, tactic, controls and tracing together."""
import argparse
from pathlib import Path
import time

from .. import freeze, validator as t2
from . import judge
from .proofs import automatic


def independent(key, right):
    text = ("import Init\n\nnamespace T4Dev\n\n"
            "theorem expansion (n k : Nat) :\n"
            f"    n ^ (k + 2) = n ^ k * n ^ {right} := sorry\n\n"
            "end T4Dev\n")
    return (dict(id=key, formal_statement=text, NL_main_result="Expand the power of n."),
            dict(id=key, formal_sha256=t2.digest(text.encode()), **freeze.locate_target(text)))


def dev_pairs():
    return dict(independent_true=independent("independent_true", 2),
                independent_false=independent("independent_false", 3))


def mathlib_probe():
    """Constructed use-of-a-lemma control. Never pool its results with MPR."""
    text = ("import Mathlib\n\nnamespace T4Dev\n\n"
            "theorem shifted (x : ℝ) :\n"
            "    Real.sin (2 * (x ^ 2 + 1)) =\n"
            "      2 * Real.sin (x ^ 2 + 1) * Real.cos (x ^ 2 + 1) := sorry\n\n"
            "end T4Dev\n")
    return (dict(id="dev_shift", formal_statement=text, NL_main_result="Shifted double angle."),
            dict(id="dev_shift", formal_sha256=t2.digest(text.encode()), **freeze.locate_target(text)))


def probe(rt, out):
    # Both Mathlib names have the same length and stay imported throughout.
    names = ["Real.sin_two_mul", "Real.cos_two_mul"]
    jobs = []
    for method, extra in (("empty", []), ("supplied", names[:1]), ("replaced", names[1:])):
        proof = automatic(extra)
        jobs.append(dict(id="dev_shift", method=method, attempt=1, proof=proof,
                         proof_sha256=t2.digest(proof.encode()), pool=names))
    checks = judge.run(rt, jobs, {"dev_shift": mathlib_probe()}, out,
                       parallel=1, cap=600, until=time.time()+1800, manifest="dev-shift")
    (out / "jobs.jsonl").write_bytes(freeze.lines(jobs))
    print([r["status"] for r in checks.values()])


def demo(rt, out):
    pairs = dev_pairs()
    arguments = ["Nat.pow_add", "Nat.add_comm"]
    jobs = []
    for task, method, extra in [
        ("independent_true", "empty", []),
        ("independent_true", "with_rule", arguments),
        ("independent_false", "with_rule", arguments),
    ]:
        proof = automatic(extra)
        jobs.append(dict(id=task, method=method, attempt=1, proof=proof,
                         proof_sha256=t2.digest(proof.encode()), pool=arguments))
    cases = judge.run(rt, jobs, pairs, out, parallel=1, cap=600, until=time.time()+1200,
                      manifest="dev-t4")
    empty, supplied, false = [cases[judge.proof_key(j)] for j in jobs]
    if (empty["status"] != "verified" or supplied["status"] != "verified"
            or false["status"] != "proof_compile_error"
            or "Nat.pow_add" not in supplied["direct_dependencies"]
            or "Nat.pow_add" not in supplied["trace"]["proof_closure_hits"]
            or "Nat.pow_add" in supplied["trace"]["type_closure_hits"]):
        raise ValueError("failed development proof, attribution or negative control")
    (out / "jobs.jsonl").write_bytes(freeze.lines(jobs))
    print("T4 development passed: empty, supplied, false and trace.")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--scratch", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--probe", action="store_true")
    args = p.parse_args()
    (probe if args.probe else demo)(judge.runtime(args.scratch.resolve()), args.out.resolve())
