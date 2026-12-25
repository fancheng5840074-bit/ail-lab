"""Additional post-hoc checks: metric translation, optima sets, snapshot vs proof."""
from itertools import combinations, permutations
from fractions import Fraction
from copy import deepcopy
import json
from ail import ROOT, read, dump, task_for, IDS, execute
from evaluate import faults, write_csv
import engine

def recover(task,cost,kind):
    n=len(task['jobs'])
    if kind=='declined_weight':
        return sum(r[2] for r in task['jobs'])-cost
    if kind=='declined_count':
        return n-cost
    if kind=='min_slack':
        return -cost
    if kind=='average':
        return Fraction(cost,n)
    if kind=='weighted_average':
        return Fraction(cost,sum(r[1] for r in task['jobs']))
    raise ValueError('unknown display metric')

def review():
    views={'H018':'declined_weight','H026':'declined_count','H032':'weighted_average',
           'H035':'min_slack','H041':'min_slack','H045':'average','H047':'average','H052':'average'}
    rows={}; gaps={}; nonzero=0
    for q in read('results/queries.json'):
        t=q['task']
        if not engine.valid(t): continue
        canonical=engine.oracle(t)
        if t['gap']:
            nonzero+=1
            alt=engine.oracle(dict(t,gap=0))
            if alt!=canonical:
                gaps[q['id']]=[canonical,alt]
        if q['id'] in views:
            k=views[q['id']]
            rows[q['id']]=[k,canonical,str(recover(t,canonical,k))]
    assert set(rows)==set(views)
    return dict(manual_views=rows,nonzero_gap=nonzero,changed_when_gap_zero=gaps)

def optima(methods,jobs,gap):
    """Enumerate all optimal action sets using direct objective definitions."""
    n=len(jobs)
    assert 1<=n<=7
    best={m:None for m in methods}
    choices={m:set() for m in methods}
    if 'count' in methods:
        def actions():
            for mask in range(2**n):
                indices=tuple(i for i in range(n) if (mask>>i)&1)
                if any(not (jobs[i][1]+gap<=jobs[j][0] or jobs[j][1]+gap<=jobs[i][0])
                       for i,j in combinations(indices,2)):
                    continue
                yield tuple(sorted(indices,key=lambda x: jobs[x][0])),{
                    'count':-len(indices),'weight':-sum(jobs[i][2] for i in indices)}
    else:
        def actions():
            for order in permutations(range(n)):
                times=[sum(jobs[j][0] for j in order[:k+1]) for k in range(n)]
                yield order,{'completion':sum(times),
                             'wcompletion':sum(t*jobs[j][1] for t,j in zip(times,order)),
                             'lateness':max(t-jobs[j][2] for t,j in zip(times,order))}
    for a, obj in actions():
        for m,v in obj.items():
            if best[m] is None or v<best[m]:
                best[m]=v; choices[m]={a}
            elif v==best[m]:
                choices[m].add(a)
    disjoint=all(not (choices[m]&choices[k]) for m,k in combinations(methods,2))
    for m in methods:
        expected=-best[m] if 'count' in methods else best[m]
        assert engine.oracle(task_for(m,jobs,gap))==expected
    return disjoint,{m:sorted(c) for m,c in choices.items()}

def stronger_witness(t,q):
    """Make the suboptimal proposal superficially consistent, including exact lengths."""
    z=deepcopy(q)
    c=z['certificate']
    if z['method']=='weight':
        c['upper']=[min(v,z['claim']) for v in c['upper']]
    elif z['method']=='count':
        c['points']=c['points'][:z['claim']]
    elif z['method']=='rooms':
        # All rooms used. Keep a real time but it cannot have enough simultaneous jobs.
        c['peak']=t['jobs'][0][0]
    else:
        c['margins']=list(map(abs,c['margins']))
    return z

def superficial(t,z):
    c=z['certificate']; n=len(t['jobs']); m=t['objective']
    if t!=c['input'] or z['method']!=m or engine.value(t,z)!=z['claim']:
        return False
    if m=='weight':
        u=c['upper']
        return len(u)==n+1 and u[0]==0 and u[-1]==z['claim'] and sorted(u)==u
    if m=='count':
        return len(c['points'])==z['claim'] and sorted(set(c['points']))==c['points']
    if m=='rooms':
        return type(c['peak']) is int
    return len(c['margins'])==n-1 and min(c['margins'],default=0)>=0

def enumerations():
    generated=[]
    for w in read('results/choices.json'):
        flag,sets=optima(w['objectives'],w['jobs'],0)
        assert flag and all(tuple(plan) in sets[m] for m,plan in zip(w['objectives'],w['plans']))
        generated.append(sets)
    stats={'interval':0,'sequence':0}
    unchanged=stillvalid=cases=0
    attempts=[]
    for line in (ROOT/'results/instances.jsonl').read_text(encoding='utf8').splitlines():
        r=json.loads(line); t=r['task']; p=r['proposal']; m=t['objective']
        if m in ('count','completion'):
            methods=engine.SEQUENCE if m=='completion' else ('count','weight')
            stats[t['family']]+=int(optima(methods,t['jobs'],t['gap'])[0])
        other=deepcopy(t); other['jobs'][0][2]+=1
        cert=engine.solve(other,m)['certificate']; cert['input']=t
        unchanged+=int(cert==p['certificate'])
        stillvalid+=int(engine.verify(t,dict(p,certificate=cert)))
        cases+=1
        for kind,q in faults(t,p):
            if kind!='feasible_suboptimal':
                continue
            z=stronger_witness(t,q)
            assert z['claim']!=r['oracle'] and engine.value(t,z)==z['claim']
            attempts.append(dict(id=r['id'],superficial=int(superficial(t,z)),
                                 verified=int(engine.verify(t,z)),claim=z['claim'],best=r['oracle']))
    write_csv('adaptive.csv',attempts)
    return dict(generated_optimal_sets=generated,all_pairwise_disjoint=stats,
                adaptive=dict(n=len(attempts),superficial=sum(a['superficial'] for a in attempts),
                              verified=sum(a['verified'] for a in attempts)),
                transplanted={'n':cases,'same_evidence':unchanged,'valid_after_rebinding':stillvalid})

if __name__=='__main__':
    stats=review()|enumerations()
    dump('results/audit.json',stats)
    demo=read('examples/home.json')
    dump('examples/home.proof.json',execute(demo['task'],IDS,6)['proposal'])
    print(json.dumps(stats,ensure_ascii=False))
