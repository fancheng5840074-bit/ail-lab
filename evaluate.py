"""Run all leave-out, semantic mismatch, and instance-certificate experiments."""
from collections import Counter
from copy import deepcopy
import csv, json, platform, random, sys
import numpy as np
import torch
from ail import ROOT, IDS, CARDS, family, task_for, dump, execute, distinguish
from retrieval import SEEDS, TRAIN, CAP, tfidf_scores, ranked, load_model
import engine

OUT=ROOT/'results'
SEED=20261219

def write_csv(path,rows):
    with (OUT/path).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

def inputs(rng, fam, n):
    if fam=='interval':
        starts=[rng.randint(0,12) for _ in range(n)]
        return [[s,s+rng.randint(1,6),rng.randint(1,12)] for s in starts],rng.randrange(3)
    return [[rng.randint(1,9),rng.randint(1,9),rng.randint(1,35)] for _ in range(n)],0

def ranks(texts):
    for mode in ('cards','centroid','ridge'):
        yield mode,0,ranked(tfidf_scores(texts,mode))
    for attn in (False,True):
        for seed in SEEDS:
            m=load_model(seed,attn)
            yield ('attention' if attn else 'no_attention'), seed, ranked(m.score(texts))

def avg(numbers):
    return float(np.mean(numbers))

def retrieval_experiment():
    samples=[json.loads(s) for s in (ROOT/'challenge.jsonl').read_text(encoding='utf8').splitlines()]
    assert len(set(q['text'] for q in samples))==len(samples)==len(set(q['id'] for q in samples))==60
    assert not ({q['text'] for q in samples} & {s for s,_ in TRAIN})
    assert all(family(q['objective'])==q['family'] and len(q['text'])<=CAP for q in samples)
    data=[q for q in samples if q['mode']=='standard']
    assert Counter(q['objective'] for q in data)=={m:8 for m in IDS}
    rng=random.Random(SEED+1)
    for q in samples:
        rows,gap=inputs(rng,q['family'],6)
        q['task']={**task_for(q['objective'],rows,gap),'mode':q['mode']}
    dump('results/queries.json',samples)
    direct=sum(execute(q['task'],[q['objective']])['status']=='accepted' for q in data)
    for q in data:
        q['opt']=engine.oracle(q['task'])
        assert execute(q['task'],[q['objective']])['proposal']['claim']==q['opt']
    out_scope=[q for q in samples if q['mode']!='standard']
    ood=[]
    for q in out_scope:
        t=q['task']
        ood.append({'id':q['id'],'mode':t['mode'],'with_flag':execute(t,IDS,6)['status'],
            'flag_overwritten':execute(dict(t,mode='standard'),IDS,6)['status']})
    write_csv('out_of_scope.csv',ood)
    runs=[]; records=[]
    for name,seed,orders in ranks([q['text'] for q in data]):
        group=[]
        for q,order in zip(data,orders):
            t=q['task']; gold=t['objective']
            pos=order.index(gold)+1
            within=[m for m in order if family(m)==q['family']]
            inferred=within[0]
            self_task=dict(t,objective=inferred)
            p=engine.solve(self_task,inferred)
            self_pass=engine.verify(self_task,p)
            realized=engine.value(t,p)
            true_opt=realized==q['opt']
            independent=engine.verify(t,p)
            # Actual run under independently supplied task. Ranker never sees the task.
            answers=[execute(t,order,k) for k in (1,2,3,6)]
            for a,k in zip(answers,(1,2,3,6)):
                assert (a['status']=='accepted')==(pos<=k)
                if a['status']=='accepted':
                    assert a['proposal']['claim']==q['opt']
            group.append(dict(method=name,seed=seed,id=q['id'],gold=gold,order=' '.join(order),
                        rank=pos,rr=1/pos,top1=int(pos==1),top2=int(pos<=2),top3=int(pos<=3),
                        family1=int(inferred==gold),family2=int(gold in within[:2]),
                        self_pass=int(self_pass),bound_pass=int(independent),
                        plan_optimal=int(true_opt),infeasible=int(realized is None),
                        suboptimal=int(realized is not None and not true_opt),
                        accidental=int(inferred!=gold and true_opt),inferred=inferred,
                        canonical_score=realized,optimum=q['opt']))
        records.extend(group)
        run={'method':name,'seed':seed}
        run.update({key:avg([d[key] for d in group]) for key in
            'top1 top2 top3 rr family1 family2 self_pass bound_pass plan_optimal infeasible suboptimal accidental'.split()})
        runs.append(run)
    write_csv('rankings.csv',records)
    write_csv('runs.csv',runs)
    metrics={}
    for name in dict.fromkeys(r['method'] for r in runs):
        subset=[r for r in runs if r['method']==name]
        metrics[name]={k:{'mean':avg([r[k] for r in subset]),
                          'sd':float(np.std([r[k] for r in subset],ddof=1)) if len(subset)>1 else None}
                       for k in subset[0] if k not in ('method','seed')}
    per_goal=[]
    for m in IDS:
        for name in metrics:
            g=[d for d in records if d['method']==name and d['gold']==m]
            per_goal.append(dict(goal=m,method=name,n_queries=8,
                top1=avg([r['top1'] for r in g]),top3=avg([r['top3'] for r in g])))
    write_csv('by_goal.csv',per_goal)
    # Resample eight held-out texts per stratum. Never treat seeds as new requests.
    rng=np.random.default_rng(SEED)
    bootstrap=np.zeros(10000)
    for m in IDS:
        differences=[]
        for q in data:
            if q['objective']!=m: continue
            def metric(model):
                return avg([d['top1'] for d in records if d['method']==model and d['id']==q['id']])
            differences.append(metric('attention')-metric('ridge'))
        bootstrap+=rng.choice(differences,size=(10000,len(differences)),replace=True).mean(axis=1)/len(IDS)
    gap={'top1_attention_minus_ridge':metrics['attention']['top1']['mean']-metrics['ridge']['top1']['mean'],
         'paired_percentiles':np.quantile(bootstrap,[.025,.975]).tolist()}
    return dict(n=len(data),out_of_scope=len(ood),reject_with_flag=sum(r['with_flag']=='unsupported' for r in ood),
             accept_if_overwritten=sum(r['flag_overwritten']=='accepted' for r in ood),direct=direct,
             max_text_length=max(len(q['text']) for q in samples),metrics=metrics,bootstrap=gap)

def faults(task,p):
    """Each extra mutation starts from the clean, unmodified original."""
    q=deepcopy(p); q['claim']+=1
    yield 'wrong_claim',q
    q=deepcopy(p); q['certificate']={'input':deepcopy(task)}
    yield 'missing_witness',q
    other=deepcopy(task)
    other['jobs'][0][2]+=1
    q=deepcopy(p); q['certificate']=engine.solve(other,other['objective'])['certificate']
    yield 'different_instance',q
    q=deepcopy(p); q['plan'][0]=len(task['jobs'])
    yield 'out_of_bounds',q
    q=deepcopy(p); m=p['method']
    if m in ('count','weight'):
        q['plan'].pop()
    elif m=='rooms':
        q['plan']=list(range(len(task['jobs'])))
    else:
        q['plan'].reverse()
    v=engine.value(task,q)
    if v is not None and v!=p['claim']:
        q['claim']=v
        # Supply a plausible maximum-lateness witness if the order was reversed.
        # It must still pass the local optimality conditions to be trusted.
        if m in engine.SEQUENCE:
            q['certificate']['margins']=[-v for v in reversed(p['certificate']['margins'])]
        yield 'feasible_suboptimal',q

def numerical_experiment():
    rng=random.Random(SEED)
    records=[]
    tests=Counter()
    stats={}
    example={}
    with (OUT/'instances.jsonl').open('w',encoding='utf8') as f:
        for fam,methods in [('interval',engine.INTERVAL),('sequence',engine.SEQUENCE)]:
            for num in range(200):
                rows,gap=inputs(rng,fam,rng.randint(2,7))
                for m in methods:
                    ident=f'{m}-{num:03}'
                    t=task_for(m,rows,gap)
                    p=engine.solve(t,m)
                    best=engine.oracle(t)
                    f.write(json.dumps(dict(id=ident,task=t,proposal=p,oracle=best),separators=(',',':'))+'\n')
                    if p['claim']!=best or not engine.verify(t,p):
                        raise AssertionError((ident,p,best))
                    tests[m]+=1
                    for kind,q in faults(t,p):
                        raw=engine.value(t,q)
                        weak=raw is not None and raw==q['claim']
                        complete=engine.verify(t,q)
                        if kind=='feasible_suboptimal':
                            assert raw is not None and weak and raw!=best
                        if kind not in example or (m=='weight' and example[kind]['proposal']['method']!='weight'):
                            example[kind]={'task':t,'proposal':q,'oracle':best}
                        stat=stats.setdefault(kind,dict(attempts=0,feasible=0,recomputed=0,accepted=0))
                        for k,val in zip(stat,(1,raw is not None,weak,complete)):
                            stat[k]+=int(val)
                        records.append(dict(id=ident,mutation=kind,feasible=int(raw is not None),
                                       recomputed=int(weak),accepted=int(complete)))
    write_csv('mutations.csv',records)
    dump('results/mutant_examples.json',example)
    return {'oracle_matches':dict(tests),'mutations':stats}

def main():
    torch.set_num_threads(2)
    torch.use_deterministic_algorithms(True)
    OUT.mkdir(exist_ok=True)
    summary={'environment':dict(python=platform.python_version(),torch=str(torch.__version__),
                                 numpy=np.__version__,platform=sys.platform),
             'retrieval':retrieval_experiment(),'numeric':numerical_experiment()}
    dump('results/summary.json',summary)
    dump('results/choices.json',[distinguish(['count','weight']),distinguish(engine.SEQUENCE)])
    print(json.dumps(summary,indent=1))

if __name__=='__main__':
    main()
