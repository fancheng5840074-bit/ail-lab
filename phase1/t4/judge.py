"""Run T2 on locally reviewed attempts, keeping candidate workspaces separate.

No untrusted remote input. Use the same inspector and pins as T2, reusing
only the original Task.olean within one problem. Every attempted proof has
its own cwd and process. Neither .oleans nor full paths leave the scratch dir.
"""
from __future__ import annotations

import concurrent.futures
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time

from .. import validator as t2, freeze
from .inventory import LIB, sha
from .proofs import guard

TIMEOUT = t2.TIMEOUT


def runtime(scratch, *, until=None):
    rt = t2.Runtime.load(os.environ["AIL_MATHLIB"], scratch)
    # Forward only the local compiler settings, not model paths, profiles,
    # network credentials or unrelated tools from the invoking terminal.
    rt.env = {k: v for k, v in rt.env.items()
              if k.upper() in {"LEAN_PATH", "LEAN_NUM_THREADS", "SYSTEMROOT",
                              "WINDIR", "SYSTEMDRIVE", "COMSPEC", "LANG", "LC_ALL"}}
    rt.env["PATH"] = os.pathsep.join([str(Path(rt.lean).parent),
                                       str(Path(os.getenv("SystemRoot", "/usr")) / "System32")])
    rt.env["TMP"] = rt.env["TEMP"] = str(scratch)
    if until is not None:
        def call(cwd, *args):
            # A global wall clock cap applies even inside an individual compiler call.
            left = until-time.time()
            if left <= 0:
                raise TimeoutError("machine deadline")
            return subprocess.run([rt.lean, *args], cwd=cwd, env=rt.env, stdin=subprocess.DEVNULL,
                                  capture_output=True, encoding="utf-8", errors="replace",
                                  timeout=min(TIMEOUT, left))
        rt.call = call
    return rt


def trace(rt, folder, target, candidate, names, record):
    pool = folder / "names.txt"
    pool.write_bytes("".join(s + "\n" for s in sorted(set(names))).encode())
    p = rt.call(folder, "--run", str(LIB), "trace", str(candidate), target, str(pool))
    rows = [json.loads(s.removeprefix("AIL_TRACE:")) for s in p.stdout.splitlines()
            if s.startswith("AIL_TRACE:")]
    if p.returncode or len(rows) != 1:
        raise RuntimeError(t2.clean(p.stdout + "\n" + p.stderr, rt, folder))
    data = rows[0]
    if data.pop("target") != target or data.pop("direct") != record["direct_dependencies"]:
        raise ValueError("dependency audit did not reproduce T2")
    return data


def check_one(rt, folder, original, row, ref, job, start, cap, pool):
    """Only the proof field of this frozen goal is filled. All failures count."""
    target = ref["target_name"]
    result = dict(id=row["id"], method=job["method"], attempt=job["attempt"],
                  formal_sha256=ref["formal_sha256"], target=target,
                  proof_sha256=job.get("proof_sha256"), replayed=False,
                  stage="submission", status="pending", compiler_calls=0, inspector_calls=0)
    try:
        if job["proof"] is None:
            result.update(status=job["reason"])
            return result
        if job["proof_sha256"] != t2.digest(job["proof"].encode()):
            raise ValueError("proof digest mismatch")
        try:
            proof = guard(job["proof"])
            answer = t2.fill(row["formal_statement"], ref, dict(
                id=row["id"], formal_sha256=ref["formal_sha256"], proof=proof))
        except ValueError as exc:
            result.update(status="invalid_submission", detail=str(exc))
            return result
        result["candidate_sha256"] = t2.digest(answer.encode())
        result.update(stage="proof", compiler_calls=1)
        t0 = time.monotonic()
        candidate, report = t2.compile_file(rt, folder / "candidate", answer, False)
        result["compile_s"] = round(time.monotonic()-t0, 4)
        if not candidate:
            result.update(report)
            return result
        result.update(proof_warnings=report["warnings"], stage="inspect", inspector_calls=1)
        t0 = time.monotonic()
        result.update(t2.inspect(rt, folder, target, original, candidate))
        result["inspect_s"] = round(time.monotonic()-t0, 4)
        if result["status"] == "verified":
            if time.monotonic()-start > cap:
                result.update(status="task_timeout", detail="after independent inspection")
                return result
            # This diagnostic has no access to the model. It is outside the
            # proof deadline and may not turn a failure into a success.
            t0 = time.monotonic()
            try:
                result["trace"] = trace(rt, folder, target, candidate, pool, result)
            except (ValueError, RuntimeError, subprocess.TimeoutExpired, OSError) as exc:
                result["trace_error"] = t2.clean(str(exc), rt, folder)
            result["trace_s"] = round(time.monotonic()-t0, 4)
    except subprocess.TimeoutExpired:
        result.update(status="timeout", detail=f"{result['stage']} exceeded {TIMEOUT}s")
    except (OSError, ValueError, KeyError) as exc:
        result.update(status="environment_error", detail=t2.clean(str(exc), rt, folder))
    finally:
        result["seconds"] = round(time.monotonic()-start, 4)
    return result


def original_for_task(rt, tmp, row):
    t0 = time.monotonic()
    try:
        out, report = t2.compile_file(rt, tmp / "orig", row["formal_statement"], True)
    except subprocess.TimeoutExpired:
        out, report = None, {"status": "timeout"}
    except OSError as exc:
        out, report = None, {"status": "environment_error", "detail": t2.clean(str(exc), rt, tmp)}
    return out, dict(id=row["id"], seconds=round(time.monotonic()-t0, 4), **report)


def proof_key(r):
    return (r["id"], r["method"], r["attempt"])


def run(rt, jobs, pairs, out, *, parallel, cap, until, manifest):
    """Checkpoint at proof boundaries. Do not select or retry bad attempts."""
    if not jobs or len(set(map(proof_key, jobs))) != len(jobs):
        raise ValueError("no attempts or duplicate attempt keys")
    out.mkdir(exist_ok=True, parents=True)
    env = dict(runtime=rt.info, parallel=parallel, cap_s=cap, library=sha(LIB),
               inspector=sha(t2.INSPECTOR), validator=sha(Path(t2.__file__)),
               inputs=t2.digest(freeze.lines(jobs)), manifest=manifest)
    meta = out / "environment.json"
    if meta.exists() and json.loads(meta.read_bytes()) != env:
        raise ValueError("refusing to mix results")
    t2.write_json(meta, env)
    log = out / "checks.jsonl"
    completed = t2.read_rows(log) if log.exists() else []
    done = set(map(proof_key, completed))
    if len(done) != len(completed) or not done <= set(map(proof_key, jobs)):
        raise ValueError("invalid checkpoint")
    batches = {}
    for j in jobs:
        if proof_key(j) not in done:
            batches.setdefault(j["id"], []).append(j)
    lock = threading.Lock()
    def save(path, row):
        with lock, path.open("ab") as stream:
            stream.write(freeze.encode(row) + b"\n")

    def work(item):
        task, group = item
        row, ref = pairs[task]
        with tempfile.TemporaryDirectory(dir=rt.scratch) as d:
            tmp = Path(d)
            if time.time() >= until:
                raise TimeoutError("machine budget")
            original, meta = original_for_task(rt, tmp, row)
            save(out / "templates.jsonl", meta)
            for job in group:
                if time.time() >= until:
                    raise TimeoutError("machine budget")
                t0 = time.monotonic()
                if original is None:
                    result = dict(id=task, method=job["method"], attempt=job["attempt"],
                                  stage="template", formal_sha256=ref["formal_sha256"],
                                  status=meta["status"], proof_sha256=job.get("proof_sha256"),
                                  target=ref["target_name"], replayed=False, seconds=0,
                                  compiler_calls=0, inspector_calls=0)
                else:
                    with tempfile.TemporaryDirectory(dir=tmp) as name:
                        result = check_one(rt, Path(name), original, row, ref, job, t0, cap,
                                           job["pool"])
                save(log, result)
                print(task, job["method"], job["attempt"], result["status"],
                      result["seconds"], flush=True)
            print(task, "checked", len(group), flush=True)

    with concurrent.futures.ThreadPoolExecutor(parallel) as executor:
        list(executor.map(work, batches.items()))
    checks = {proof_key(r): r for r in t2.read_rows(log)}
    if set(checks) != set(map(proof_key, jobs)):
        raise ValueError("incomplete proof records")
    # Keep canonical order independent of machine scheduling.
    log.write_bytes(freeze.lines(checks[proof_key(j)] for j in jobs))
    return checks
