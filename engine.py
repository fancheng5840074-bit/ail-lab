"""Exact scheduling solvers, certificate checker and small exhaustive oracle.

The checker never calls a solver or the oracle. JSON integers exclude booleans.
All job and resource indices are zero based. See CERTIFICATES.md for semantics.
"""

from bisect import bisect_left, bisect_right
from fractions import Fraction
from heapq import heappop, heappush
from itertools import permutations


INTERVAL = ("count", "weight", "rooms")
SEQUENCE = ("completion", "wcompletion", "lateness")
_FIELDS = {"family", "objective", "jobs", "gap", "mode"}


def valid(task):
    """Accept exactly the supported, nonempty, integer-valued input schema."""
    if type(task) is not dict or task.keys() != _FIELDS:
        return False
    if any(type(k) is not str for k in task):
        return False
    if any(type(task[k]) is not str for k in ("family", "objective", "mode")):
        return False
    if task["mode"] != "standard":
        return False
    gap, jobs = task["gap"], task["jobs"]
    if type(gap) is not int or gap < 0 or type(jobs) is not list or not jobs:
        return False
    if task["family"] == "interval":
        if task["objective"] not in INTERVAL:
            return False
    elif task["family"] == "sequence":
        if task["objective"] not in SEQUENCE or gap != 0:
            return False
    else:
        return False
    for job in jobs:
        if type(job) is not list or len(job) != 3 or any(type(x) is not int for x in job):
            return False
        a, b, c = job
        if task["family"] == "interval":
            if not (0 <= a < b and c > 0):
                return False
        elif min(a, b, c) <= 0:
            return False
    return True


def _count(jobs, gap):
    plan, points = [], []
    free = 0
    for i in sorted(range(len(jobs)), key=lambda j: jobs[j][1]):
        s, e, _ = jobs[i]
        if s >= free:
            plan.append(i)
            free = e + gap
            points.append(free - 1)
    return plan, len(plan), {"points": points}


def _weight(jobs, gap):
    order = sorted(range(len(jobs)), key=lambda i: jobs[i][1])
    ends = [jobs[i][1] + gap for i in order]
    upper, parent = [0], []
    for k, i in enumerate(order):
        s, _, w = jobs[i]
        p = bisect_right(ends, s, 0, k)
        take = upper[p] + w
        parent.append(p if take > upper[-1] else None)
        upper.append(max(upper[-1], take))
    plan = []
    k = len(order)
    while k:
        p = parent[k - 1]
        if p is None:
            k -= 1
        else:
            plan.append(order[k - 1])
            k = p
    return plan[::-1], upper[-1], {"upper": upper}


def _rooms(jobs, gap):
    heap, plan = [], [0] * len(jobs)
    for i in sorted(range(len(jobs)), key=lambda j: jobs[j][0]):
        s, e, _ = jobs[i]
        if heap and heap[0][0] <= s:
            _, room = heappop(heap)
        else:
            room = len(heap)
            peak = s
        plan[i] = room
        heappush(heap, (e + gap, room))
    return plan, len(heap), {"peak": peak}


def _sequence(jobs, method):
    if method == "completion":
        plan = sorted(range(len(jobs)), key=lambda i: jobs[i][0])
    elif method == "wcompletion":
        plan = sorted(range(len(jobs)), key=lambda i: Fraction(*jobs[i][:2]))
    else:
        plan = sorted(range(len(jobs)), key=lambda i: jobs[i][2])
    clock, total, worst = 0, 0, None
    margins = []
    for k, i in enumerate(plan):
        p, w, d = jobs[i]
        clock += p
        total += clock * (w if method == "wcompletion" else 1)
        worst = clock - d if worst is None else max(worst, clock - d)
        if k:
            a, b, c = jobs[plan[k - 1]]
            margins.append({"completion": p - a, "wcompletion": p*b - a*w,
                            "lateness": d - c}[method])
    return plan, worst if method == "lateness" else total, {"margins": margins}


def solve(task, method):
    """Propose a solution to a supported method, even if its objective differs."""
    if not valid(task):
        raise ValueError("invalid task")
    allowed = INTERVAL if task["family"] == "interval" else SEQUENCE
    if type(method) is not str or method not in allowed:
        raise ValueError("method is not applicable to this family")
    jobs, gap = task["jobs"], task["gap"]
    if method == "count":
        plan, claim, cert = _count(jobs, gap)
    elif method == "weight":
        plan, claim, cert = _weight(jobs, gap)
    elif method == "rooms":
        plan, claim, cert = _rooms(jobs, gap)
    else:
        plan, claim, cert = _sequence(jobs, method)
    cert["input"] = {**task, "jobs": [row[:] for row in jobs]}
    return {"method": method, "plan": plan, "claim": claim, "certificate": cert}


def _integers(xs, length):
    return type(xs) is list and len(xs) == length and all(type(x) is int for x in xs)


def value(task, proposal):
    """Re-evaluate a compatible plan on the requested objective, ignoring its proof."""
    if not valid(task) or type(proposal) is not dict:
        return None
    method, plan = proposal.get("method"), proposal.get("plan")
    jobs, goal, gap = task["jobs"], task["objective"], task["gap"]
    n = len(jobs)
    if type(method) is not str or type(plan) is not list or len(plan) > n:
        return None
    if any(type(i) is not int or not 0 <= i < n for i in plan):
        return None
    if goal == "rooms":
        if method != "rooms" or len(plan) != n:
            return None
        by_room = {}
        for room, row in zip(plan, jobs):
            by_room.setdefault(room, []).append(row)
        for group in by_room.values():
            group.sort()
            if any(a[1] + gap > b[0] for a, b in zip(group, group[1:])):
                return None
        return len(by_room)
    if goal in ("count", "weight"):
        if method not in ("count", "weight") or len(set(plan)) != len(plan):
            return None
        if any(jobs[i][1] + gap > jobs[j][0] for i, j in zip(plan, plan[1:])):
            return None
        return len(plan) if goal == "count" else sum(jobs[i][2] for i in plan)
    if method not in SEQUENCE or len(plan) != n or len(set(plan)) != n:
        return None
    t, terms = 0, []
    for i in plan:
        duration, weight, due = jobs[i]
        t += duration
        if goal == "lateness":
            terms.append(t - due)
        else:
            terms.append(t * weight if goal == "wcompletion" else t)
    return max(terms) if goal == "lateness" else sum(terms)


def verify(task, proposal):
    """Check applicability, feasibility, value and an instance-specific optimum witness."""
    score = value(task, proposal)
    if score is None or proposal["method"] != task["objective"]:
        return False
    if type(proposal.get("claim")) is not int or score != proposal["claim"]:
        return False
    cert = proposal.get("certificate")
    if type(cert) is not dict or not valid(cert.get("input")) or cert["input"] != task:
        return False
    goal, jobs, gap = task["objective"], task["jobs"], task["gap"]
    if goal == "count":
        points = cert.get("points")
        if cert.keys() != {"input", "points"} or not _integers(points, score):
            return False
        if any(x >= y for x, y in zip(points, points[1:])):
            return False
        for s, e, _ in jobs:
            k = bisect_left(points, s)
            if k == score or points[k] >= e + gap:
                return False
        return True
    if goal == "weight":
        u = cert.get("upper")
        if cert.keys() != {"input", "upper"} or not _integers(u, len(jobs) + 1):
            return False
        if u[0] != 0 or u[-1] != score:
            return False
        rows = sorted(jobs, key=lambda row: row[1])
        ends = [e for _, e, _ in rows]
        for i, (s, _, w) in enumerate(rows, 1):
            p = bisect_right(ends, s - gap, 0, i - 1)
            if u[i] < u[i - 1] or u[i] < w + u[p]:
                return False
        return True
    if goal == "rooms":
        t = cert.get("peak")
        if cert.keys() != {"input", "peak"} or type(t) is not int:
            return False
        return sum(s <= t < e + gap for s, e, _ in jobs) == score
    margins = cert.get("margins")
    if cert.keys() != {"input", "margins"} or not _integers(margins, len(jobs) - 1):
        return False
    plan = proposal["plan"]
    for i, j, m in zip(plan, plan[1:], margins):
        a, b, c = jobs[i]
        p, w, d = jobs[j]
        if goal == "wcompletion":
            expected = b*p - w*a
        elif goal == "completion":
            expected = p - a
        else:
            expected = d - c
        if m < 0 or m != expected:
            return False
    return True


def oracle(task):
    """Independent exhaustive optimum for at most seven jobs. No solver/checker calls."""
    if not valid(task) or len(task["jobs"]) > 7:
        raise ValueError("oracle needs a valid instance with at most seven jobs")
    jobs, objective, gap = task["jobs"], task["objective"], task["gap"]
    n = len(jobs)
    best = None
    if task["family"] == "sequence":
        for perm in permutations(jobs):
            elapsed = 0
            scores = []
            for length, weight, deadline in perm:
                elapsed += length
                if objective == "completion":
                    scores.append(elapsed)
                elif objective == "wcompletion":
                    scores.append(weight * elapsed)
                else:
                    scores.append(elapsed - deadline)
            cost = max(scores) if objective == "lateness" else sum(scores)
            if best is None or cost < best:
                best = cost
        return best
    # Compute pairwise conflicts directly, in original input order.
    conflicts = [set() for _ in jobs]
    for i, (s, e, _) in enumerate(jobs):
        for j in range(i):
            t, f, _ = jobs[j]
            if max(t - e, s - f) < gap:
                conflicts[i].add(j)
    if objective == "rooms":
        # Enumerate feasible partitions, ignoring arbitrary renamings of rooms.
        def partitions(labels, used):
            i = len(labels)
            if i == n:
                yield used
                return
            blocked = {labels[j] for j in conflicts[i]}
            for label in range(used + 1):
                if label not in blocked:
                    yield from partitions(labels + [label], max(used, label + 1))
        return min(partitions([], 0))
    best = 0
    for mask in range(1 << n):
        selected = {i for i in range(n) if mask & (1 << i)}
        if any(conflicts[i] & selected for i in selected):
            continue
        result = len(selected) if objective == "count" else sum(jobs[i][2] for i in selected)
        best = max(best, result)
    return best
