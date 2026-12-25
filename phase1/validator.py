"""T2 offline preflight and proof validation (Python 3.11 + pinned Lean).

Only compile locally reviewed terms. Lean elaboration executes code. This is a
correctness harness, not an execution sandbox. Never load submitted .oleans.
"""
from __future__ import annotations

import argparse
import concurrent.futures as futures
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
from dataclasses import dataclass
from pathlib import Path

if __package__:
    from . import freeze
else:
    import freeze

ROOT = Path(__file__).resolve().parent
CONFIG = json.loads((ROOT / "config.json").read_bytes())
SETTINGS = CONFIG["verification"]
PINS = json.loads((ROOT / "environment.json").read_bytes())
TIMEOUT = SETTINGS["per_process_timeout_s"]
DEV = ROOT / "fixtures"
INSPECTOR = ROOT / "Inspect.lean"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, item):
    path.write_bytes(freeze.encode(item, pretty=True) + b"\n")


def read_rows(path):
    return [json.loads(line) for line in path.read_bytes().splitlines()]


def tasks():
    """Verify the published bytes against the pinned upstream before compilation."""
    folder = ROOT / "frozen"
    freeze.verify(freeze.build())
    if digest((folder / "tasks.jsonl").read_bytes()) != PINS["tasks_sha256"]:
        raise ValueError("Task file does not match the environment lock")
    rows = read_rows(folder / "tasks.jsonl")
    meta = read_rows(folder / "evaluation/metadata.jsonl")
    if len(rows) != CONFIG["tasks"]:
        raise ValueError("Unexpected denominator")
    pairs = {}
    for row, ref in zip(rows, meta, strict=True):
        if row["id"] != ref["id"] or any(ref[k] != PINS[k] for k in freeze.ENV if k != "environment"):
            raise ValueError("Invalid target binding")
        pairs[row["id"]] = row, ref
    return pairs


def command(args, cwd, env=None):
    p = subprocess.run(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                       encoding="utf-8", errors="replace", timeout=TIMEOUT)
    if p.returncode:
        raise RuntimeError(p.stderr.strip() or p.stdout.strip() or f"Exit code {p.returncode}")
    return p.stdout.strip()


def revision(path, expected):
    head = command(["git", "rev-parse", "HEAD"], path)
    if head != expected:
        raise ValueError(f"{path.name} has revision {head}, expected {expected}")
    if command(["git", "status", "--porcelain", "--untracked-files=normal"], path):
        raise ValueError(f"Modified source checkout: {path.name}")
    return head


@dataclass
class Runtime:
    lean: str
    env: dict
    info: dict
    scratch: Path

    @classmethod
    def load(cls, mathlib, scratch, *, fixtures_only=False):
        lean = shutil.which("lean")
        if not lean:
            raise ValueError("lean not on PATH. See phase1/README.md")
        scratch.mkdir(exist_ok=True, parents=True)
        env = {key: value for key, value in os.environ.items()
               if not key.upper().startswith("LEAN_")}
        # Only the prebuilt, version-locked import roots can supplement Lean.
        sysroot = Path(command([lean, "--print-prefix"], scratch, env))
        lean = str(sysroot / "bin" / ("lean.exe" if os.name == "nt" else "lean"))
        commit = command([lean, "--githash"], scratch, env)
        if commit != PINS["lean_commit"]:
            raise ValueError(f"Expected Lean {PINS['lean_commit']}, got {commit}")
        info = {"lean": command([lean, "--version"], scratch, env),
                "lean_commit": commit, "platform": platform.system(),
                "architecture": platform.machine(), "python": platform.python_version(),
                "lean_threads": SETTINGS["lean_threads"], "timeout_s": TIMEOUT}
        paths = []
        if not fixtures_only:
            if not mathlib:
                raise ValueError("Pass --mathlib DIR or set AIL_MATHLIB")
            ml = Path(mathlib).resolve(strict=True)
            if (ml / "lean-toolchain").read_text().strip() != PINS["lean_toolchain"]:
                raise ValueError("Mathlib lean-toolchain mismatch")
            lakefile = (ml / "lake-manifest.json").read_bytes().replace(b"\r\n", b"\n")
            if digest(lakefile) != PINS["lake_manifest_sha256"]:
                raise ValueError("Lake manifest digest mismatch")
            info["mathlib_commit"] = revision(ml, PINS["mathlib_commit"])
            info["lake_manifest_sha256"] = digest(lakefile)
            deps = {p["name"]: {"commit": p["rev"], "url": p["url"]}
                    for p in json.loads(lakefile)["packages"]}
            if deps != PINS["dependencies"]:
                raise ValueError("Lake package pins differ")
            info["dependencies"] = {}
            for name, pin in deps.items():
                dep = ml / ".lake/packages" / name
                info["dependencies"][name] = revision(dep, pin["commit"])
                paths.append(dep / ".lake/build/lib/lean")
            paths.append(ml / ".lake/build/lib/lean")
            info["mathlib_olean_present"] = (paths[-1] / "Mathlib.olean").is_file()
        env["LEAN_PATH"] = os.pathsep.join(map(str, paths)) if paths else str(sysroot / "lib/lean")
        env["LEAN_NUM_THREADS"] = str(SETTINGS["lean_threads"])
        return cls(lean, env, info, scratch)

    def call(self, cwd, *args):
        return subprocess.run([self.lean, *args], cwd=cwd, env=self.env, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=TIMEOUT, encoding="utf-8", errors="replace")


def fill(formal, ref, submission):
    """Bind the proof to the decoded UTF-8 template. No file replacement interface."""
    if (type(submission) != dict or set(submission) != {"id", "formal_sha256", "proof"}
            or submission["id"] != ref["id"] or submission["formal_sha256"] != ref["formal_sha256"]):
        raise ValueError("Submission must identify exactly this task, digest and proof")
    source = formal.encode()
    start, end = (ref["hole"][field] for field in ("start_byte", "end_byte"))
    if digest(source) != ref["formal_sha256"] or source[start:end] != b"sorry":
        raise ValueError("Invalid frozen template or hole")
    proof = submission["proof"]
    if not isinstance(proof, str) or not proof.strip() or "\0" in proof:
        raise ValueError("Expected a nonempty Lean proof term")
    # The submission grammar is deliberately small. Ordinary arithmetic,
    # term proofs and by-blocks are allowed. Never use this as a sandbox.
    proof = proof.replace("\r\n", "\n").strip()
    if re.search(r'["`#\r]|/-|-/|--|\b(?:import|theorem|lemma|axiom|def|'
                 r'opaque|namespace|section|end|syntax|macro|run_cmd|unsafe|elab|initialize)\b', proof):
        raise ValueError("Unsupported command, quotation or comment in proof term")
    stack = []
    pairs = {")": "(", "]": "[", "}": "{"}
    for c in proof:
        if c in pairs.values():
            stack.append(c)
        if c in pairs and (not stack or stack.pop() != pairs[c]):
            raise ValueError("Unbalanced proof delimiter")
    if stack:
        raise ValueError("Unbalanced proof delimiter")
    body = "(\n" + textwrap.indent(proof, "  ") + "\n)"
    return (source[:start] + body.encode() + source[end:]).decode()


def clean(message, rt, directory):
    for label, path in [("<work>", directory), ("<inspector>", INSPECTOR),
                        ("<lean>", Path(rt.lean).parents[1])]:
        for spelling in [str(path), path.as_posix()]:
            message = message.replace(spelling, label)
    for entry in rt.env["LEAN_PATH"].split(os.pathsep):
        message = message.replace(entry, "<import-root>")
    return message.strip()[:2500]


def compile_file(rt, folder, source, template):
    folder.mkdir()
    (folder / "Task.lean").write_bytes(source.encode())
    out = folder / "Task.olean"
    proc = rt.call(folder, "-o", "Task.olean", "Task.lean")
    text = clean(proc.stdout + "\n" + proc.stderr, rt, folder.parent)
    if proc.returncode or not out.is_file():
        status = "template_compile_error" if template else "proof_compile_error"
        if (proc.returncode not in (0, 1) or not proc.returncode or
                any(s in text for s in ("unknown module prefix", "object file", "failed to open",
                                        "unknown package", "could not load", "out of memory"))):
            status = "environment_error"
        return None, {"status": status, "detail": text, "exit_code": proc.returncode}
    return out, {"warnings": text.count("warning:")}


def inspect(rt, work, target, original, answer=None):
    args = [str(original)] + ([str(answer)] if answer else [])
    proc = rt.call(work, "--run", str(INSPECTOR), target, *args)
    records = [line.removeprefix("AIL_JSON:") for line in proc.stdout.splitlines()
               if line.startswith("AIL_JSON:")]
    if proc.returncode or len(records) != 1:
        return {"status": "inspector_error", "exit_code": proc.returncode,
                "detail": clean(proc.stdout + "\n" + proc.stderr, rt, work)}
    record = json.loads(records[0])
    record["detail"] = clean(record.get("detail", ""), rt, work)
    expected = "verified" if answer else "template_ok"
    if record.get("target") != target or record.get("status") in ({"verified", "template_ok"} - {expected}):
        raise ValueError("Inspector response does not match requested check")
    if record.get("status") == expected:
        allowed = set(SETTINGS["allowed_axioms"])
        if answer is None:
            allowed.add(SETTINGS["template_only_axiom"])
        if (not record["replayed"] or record["imported_target"] or record["local_axioms"]
                or not set(record["axioms"]) <= allowed
                or (answer is None) != ("sorryAx" in record["axioms"])):
            raise ValueError("Inspector did not establish the required invariants")
        if record["matching_imported_types"]:
            record.update(status="imported_type_match", detail="review equivalent-looking import before scoring")
    return record


def evaluate(rt, row, ref, submission=None, *, fixture_source=None):
    """The raw fixture path exercises independent checks on known local mutations."""
    begun = time.monotonic()
    source = row["formal_statement"]
    result = {"id": row["id"], "formal_sha256": ref["formal_sha256"],
              "target": ref["target_name"], "status": "pending", "replayed": False}
    stage = "binding"
    try:
        answer = fixture_source
        if submission is not None:
            try:
                answer = fill(source, ref, submission)
            except ValueError as e:
                result.update(status="invalid_submission", detail=str(e))
                return result
        if answer is not None:
            result["candidate_sha256"] = digest(answer.encode())
        with tempfile.TemporaryDirectory(dir=rt.scratch) as path:
            tmp = Path(path)
            stage = "template"
            original, report = compile_file(rt, tmp / "orig", source, True)
            if original is None:
                result.update(report)
                return result
            result["template_warnings"] = report["warnings"]
            candidate = None
            if answer is not None:
                stage = "proof"
                candidate, report = compile_file(rt, tmp / "candidate", answer, False)
                if candidate is None:
                    result.update(report)
                    return result
                result["proof_warnings"] = report["warnings"]
            stage = "inspect"
            result.update(inspect(rt, tmp, ref["target_name"], original, candidate))
    except subprocess.TimeoutExpired:
        result.update(status="timeout", detail=f"{stage} exceeded {TIMEOUT}s")
    except (ValueError, KeyError, OSError) as e:
        result.update(status="environment_error", detail=clean(str(e), rt, rt.scratch))
    finally:
        result.update(stage=stage, seconds=round(time.monotonic()-begun, 3))
    return result


def fixture_cases(rt):
    original = (DEV / "Task.lean").read_text(encoding="utf-8")
    row = {"id": "dev_identity", "formal_statement": original}
    ref = {**freeze.locate_target(original), "id": row["id"],
           "formal_sha256": digest(original.encode())}
    for case in json.loads((DEV / "cases.json").read_bytes()):
        if "mutation" in case:
            changed = original
            for key, replacement in case["mutation"]:
                if changed.count(key) != 1:
                    raise ValueError(f"Ambiguous fixture mutation {case['case']}")
                changed = changed.replace(key, replacement)
            r = evaluate(rt, row, ref, fixture_source=changed)
        elif "proof" in case:
            submission = dict(id=case.get("submitted_id", row["id"]),
                              formal_sha256=ref["formal_sha256"], proof=case["proof"])
            r = evaluate(rt, row, ref, submission)
        else:
            r = evaluate(rt, row, ref)
        r.update(case=case["case"], expected=case["expected"], matched=r["status"] == case["expected"])
        print(r["case"], r["status"], r["matched"], flush=True)
        yield r


def evidence(rt, folder, mode, jobs):
    hashes = {name: digest((ROOT / name).read_bytes()) for name in (
        "freeze.py", "validator.py", "Inspect.lean", "config.json", "environment.json",
        "protocol.md", "fixtures/Task.lean", "fixtures/cases.json",
        "frozen/tasks.jsonl", "frozen/evaluation/manifest.json")}
    write_json(folder / f"{mode}_environment.json",
               {**rt.info, "jobs": jobs, "mode": mode, "sha256": hashes})


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("preflight", "controls", "check"))
    p.add_argument("--mathlib", default=os.getenv("AIL_MATHLIB"))
    p.add_argument("--scratch", type=Path, help="empty work area outside source trees")
    p.add_argument("--out", type=Path)
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--submission", type=Path, help="reviewed proof-only JSON for check")
    a = p.parse_args()
    if a.jobs < 1 or (a.mode != "preflight" and a.jobs != 1):
        p.error("Use positive --jobs for preflight only")
    if bool(a.submission) != (a.mode == "check"):
        p.error("check requires --submission, other modes do not accept it")
    if a.mode != "check" and a.out is None:
        p.error("--out directory required")
    corpus = tasks()
    if a.scratch:
        a.scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=a.scratch) as temp:
        rt = Runtime.load(a.mathlib, Path(temp), fixtures_only=a.mode == "controls")
        if a.mode == "check":
            submission = json.loads(a.submission.read_bytes())
            if type(submission) is not dict or submission.get("id") not in corpus:
                p.error("Unknown task")
            result = evaluate(rt, *corpus[submission["id"]], submission)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result["status"] == "verified" else 1
        a.out.mkdir(parents=True, exist_ok=True)
        evidence(rt, a.out, a.mode, a.jobs)
        if a.mode == "controls":
            rows = list(fixture_cases(rt))
            (a.out / "checks.jsonl").write_bytes(freeze.lines(rows))
            return 0 if rows and all(row["matched"] for row in rows) else 1

        def run(item):
            row, ref = item
            result = evaluate(rt, row, ref)
            print(result["id"], result["status"], result["seconds"], flush=True)
            return result

        with futures.ThreadPoolExecutor(a.jobs) as pool:
            rows = list(pool.map(run, corpus.values()))
        (a.out / "preflight.jsonl").write_bytes(freeze.lines(rows))
        return 0 if all(r["status"] == "template_ok" for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
