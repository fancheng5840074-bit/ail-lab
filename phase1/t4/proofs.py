"""Proof terms only. No change to statements, imports, options or hypotheses."""
from __future__ import annotations

import re

# Only ordinary canonical identifiers from the enumerated, imported library.
IDENT = re.compile(r"(?:[^\W\d][\w']*\.)*[^\W\d][\w']*\Z")


def automatic(lemmas):
    """One fixed backtracking script. No suggestions or external service."""
    if len(lemmas) != len(set(lemmas)) or not all(IDENT.fullmatch(x) for x in lemmas):
        raise ValueError("expected distinct ordinary constant names")
    args = ["_root_." + name for name in lemmas]
    extra = " [" + ", ".join(args) + "]" if args else ""
    # Both application and rewriting receive the same ordered theorem names.
    steps = [
        "rfl", "assumption",
        "solve_by_elim (maxDepth := 3) (symm := false)" + extra,
        "simp_all" + extra + " <;> done",
        "intros; solve_by_elim (maxDepth := 4)" + extra,
        "constructor <;> intros <;> solve_by_elim (maxDepth := 3)" + extra,
        "simp_all <;> done", "grind",
    ]
    return ("by\n  classical\n  first\n" +
            "\n".join("  | (" + s + ")" for s in steps))


def uncomment(src):
    """Strip comments while keeping line boundaries for Lean's layout parser."""
    out = []
    nesting = 0
    i = 0
    while i < len(src):
        if src.startswith("/-", i):
            nesting += 1
            out.append("  ")
            i += 2
        elif nesting and src.startswith("-/", i):
            nesting -= 1
            out.append("  ")
            i += 2
        elif not nesting and src.startswith("--", i):
            end = src.find("\n", i)
            i = end if end >= 0 else len(src)
        else:
            c = src[i]
            out.append(" " if nesting and c != "\n" else c)
            i += 1
    if nesting:
        raise ValueError("unfinished comment")
    return "\n".join(s.rstrip() for s in "".join(out).splitlines())


# T2 accepts reviewed local proof terms only. This additional conservative
# screen rejects commands, metaprogramming, online tactics and tools for
# scanning the whole library. It cannot isolate third-party Lean programs.
FORBIDDEN = re.compile(
    r'["\x60#\\]|/-|-/|--|[\x00-\x08\x0b-\x1f\x7f\u202a-\u202e\u2066-\u2069]'
    r'|\b(?:sorry|admit|sorryAx|native_decide|ofReduceBool|ofReduceNat|run_tac|run_cmd|'
    r'run_elab|by_elab|evalTactic|unsafe|partial|axiom|initialize|builtin_initialize|'
    r'elab|macro|syntax|import|namespace|section|export|attribute|set_option|open|'
    r'opaque|def|instance|theorem|lemma|example|end|where|IO|System|Lean|TacticM|'
    r'MetaM|TermElabM|CommandElabM|liftIO|implemented_by|extern|says|plausible|'
    r'exact\?|apply\?|rw\?|simp\?|hint|try\?|leansearch|loogle|moogle|'
    r'exact_search|library_search|suggestions|leandex|hammer|aesop\?|do|mut|eval|'
    r'meta|derive|deriving|elab_rules|macro_rules|unsafeCast)(?![\w\'])')


def guard(proof):
    if not isinstance(proof, str) or not re.match(r"by(?:\s|$)", proof) or not proof[2:].strip():
        raise ValueError("missing tactic body")
    m = FORBIDDEN.search(proof)
    if m or any(c in proof for c in "«»"):
        raise ValueError("restricted syntax " + (m[0] if m else "quoted name"))
    return proof


def best_first(lemmas):
    """Separate fixed attempt with local application rules and no persistent state."""
    if len(lemmas) != len(set(lemmas)) or not all(IDENT.fullmatch(x) for x in lemmas):
        raise ValueError("expected distinct ordinary constant names")
    args = ["_root_." + n for n in lemmas]
    rules = ", ".join("50% apply " + n for n in args)
    hints = " [" + ", ".join(args) + "]" if args else ""
    add = " (add " + rules + ")" if rules else ""
    aesop = ("aesop" + add + " (config := { terminal := true, maxRuleApplications := 120, "
             "maxRuleApplicationDepth := 16 })")
    steps = [aesop, "ext <;> simp_all" + hints + " <;> done", "grind" + hints]
    return "by\n  classical\n  first\n" + "\n".join("  | ("+s+")" for s in steps)


POLICIES = {"automation": automatic, "aesop": best_first}
