"""AIL/0.1: closed registry. Ranking never sees the instance's structured goal."""
from pathlib import Path
import json
from itertools import product
import engine

ROOT = Path(__file__).resolve().parent
def read(name):
    return json.loads((ROOT / name).read_text(encoding="utf8"))

def dump(name, value):
    dest = ROOT / name
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(value, ensure_ascii=False, indent=2)+"\n",encoding="utf8")

IDS = engine.INTERVAL + engine.SEQUENCE
# A declared contract can only be bound to an audited built-in implementation.
SIGNATURES = [
    ("max","subset","cardinality","points"),
    ("max","subset","sum(weight_i)","upper"),
    ("min","assignment","distinct(resources)","peak"),
    ("min","permutation","sum(C_i)","duration_order"),
    ("min","permutation","sum(weight_i*C_i)","ratio_order"),
    ("min","permutation","max(C_i-deadline_i)","deadline_order")
]
def family(goal):
    if goal not in IDS:
        raise ValueError("unknown objective")
    return "interval" if goal in engine.INTERVAL else "sequence"

def compile_ail(doc):
    if doc.get('language') != 'AIL/0.1' or set(doc) != {'language','families','cards'}:
        raise ValueError("unsupported library")
    if doc["families"] != {
        "interval":{"row":["start:Nat","end:Nat","weight:Pos"],
                    "requires":["finite_nonempty","start<end","fixed_intervals","offline","uniform_gap:Nat"],
                    "compatibility":"end_i + gap <= start_j"},
        "sequence":{"row":["duration:Pos","weight:Pos","deadline:Pos"],
                    "requires":["finite_nonempty","release=0","gap=0","single_machine","no_preemption","no_idle","no_precedence"],
                    "completion":"C_i=sum(duration_j through i)"}}:
        raise ValueError("unknown family signature")
    by_id = {}
    for c in doc["cards"]:
        goal = c["id"]
        if goal not in IDS or goal in by_id:
            raise ValueError('unknown or duplicate id')
        sense, output, expression, evidence = SIGNATURES[IDS.index(goal)]
        required={'family':family(goal),'mode':'standard','objective':goal}
        known={'sense':sense,'output':output,'expression':expression}
        if (set(c) != {'id','requires','ensures','evidence','solver','key'} or
             c['requires'] != required or c['ensures'] != known or
             c['evidence'] != evidence or c['solver'] != goal or
             type(c['key']) is not str or not c['key'].strip()):
            raise ValueError('untrusted contract: '+goal)
        by_id[goal] = c
    if set(by_id) != set(IDS):
        raise ValueError('incomplete library')
    return {m:by_id[m] for m in IDS}

CARDS = compile_ail(read("library.ail.json"))
KEYS = [CARDS[m]['key'] for m in IDS]

def matches(task, card):
    return engine.valid(task) and all(task[k] == v for k,v in card['requires'].items())

def execute(task, ranked, limit=3):
    """Only an independently supplied task can authorize output. Never infer missing fields."""
    if not engine.valid(task):
        return {'status':'unsupported'}
    for i,m in enumerate(ranked[:limit],1):
        c = CARDS[m]
        if matches(task,c):
            proposed = engine.solve(task, c['solver'])
            if engine.verify(task,proposed):
                return {'status':'accepted','rank':i,'proposal':proposed}
            return {'status':'certificate_failed'}
    return {'status':'no_match'}

def task_for(m, rows, gap=0):
    return dict(family=family(m),mode='standard',gap=gap,objective=m,jobs=rows)

def distinguish(methods):
    """Find a tiny instance with mutually strictly preferred example actions.
    'rooms' has different output semantics and is confirmed separately.
    This is a bounded search, not a claim of minimality.
    """
    methods = tuple(methods)
    if len(set(methods)) != len(methods) or len(methods)<2 or not (
        set(methods)<= {'count','weight'} or set(methods)<=set(engine.SEQUENCE)):
        raise ValueError('choose 2-3 objectives with the same output shape')
    if 'count' in methods:
        candidates = ([[0,1,a],[1,2,b],[0,2,c]] for a,b,c in product(range(1,5),repeat=3))
    else:
        # Fixed processing times, vary relative costs and due dates.
        candidates = ([[i+1,v[i],v[i+3]] for i in range(3)]
                      for v in product(range(1,5),repeat=6))
    for tested, rows in enumerate(candidates,1):
        tasks = [task_for(m,rows) for m in methods]
        proposals = [engine.solve(t,m) for t,m in zip(tasks,methods)]
        scores = [[engine.value(t,p) for p in proposals] for t in tasks]
        if all(all(i==j or (score[j]<score[i] if CARDS[m]['ensures']['sense']=='max'
                            else score[j]>score[i]) for j in range(len(methods)))
               for i,(m,score) in enumerate(zip(methods,scores))):
            if not all(engine.verify(t,p) and engine.oracle(t)==p['claim']
                       for t,p in zip(tasks,proposals)):
                raise RuntimeError('unverified distinguishing input')
            return {'objectives':list(methods),'jobs':rows,'plans':[p['plan'] for p in proposals],
                    'scores_by_objective':scores,'candidates_tried':tested}
    return None
