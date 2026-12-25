"""Post-pilot replication on a second synthetic set, plus separation diagnostics."""
import json
import numpy as np
import torch
from ail import ROOT, IDS, CARDS, family, dump, distinguish
from retrieval import TRAIN, CAP, grams, ranked
from evaluate import SEED, ranks, write_csv
import engine

def memory(texts, heads=3):
    """Fixed attention over example keys; values point to the six AIL cards."""
    keys=[s for s,_ in TRAIN]
    values=np.eye(len(IDS))[[i for _,i in TRAIN]]
    def channel(width):
        counts=[grams(t) for t in keys]
        terms=sorted({g for d in counts for g in d if width==0 or len(g)==width})
        idf=np.array([np.log((1+len(keys))/(1+sum(g in d for d in counts)))+1 for g in terms])
        def emb(rows):
            mat=np.array([[row.get(g,0) for g in terms] for row in rows])*idf
            return mat/np.maximum(np.linalg.norm(mat,axis=1,keepdims=True),1e-12)
        dots=emb([grams(t) for t in texts])@emb(counts).T
        a=np.exp(10*(dots-np.max(dots,axis=1,keepdims=True)))
        return (a/a.sum(axis=1,keepdims=True))@values
    if heads==1:
        return channel(0)
    if heads!=3:
        raise ValueError('1 or 3 heads')
    return sum(channel(n) for n in (1,2,3))/3

def text_experiment():
    samples=[json.loads(s) for s in (ROOT/'replicate.jsonl').read_text(encoding='utf8').splitlines()]
    assert len({q['text'] for q in samples})==len(samples)==72
    excluded={s for s,_ in TRAIN}|{json.loads(s)['text'] for s in (ROOT/'challenge.jsonl').read_text(encoding='utf8').splitlines()}
    assert not (excluded & {q['text'] for q in samples})
    assert all(q['id']==f'R{i+1:03}' and q['mode']=='standard' and family(q['objective'])==q['family'] and
               len(q['text'])<=CAP for i,q in enumerate(samples))
    assert all({q['objective'] for q in samples[i:i+6]}==set(IDS) for i in range(0,72,6))
    texts=[q['text'] for q in samples]
    results=list(ranks(texts))
    for h in (1,3):
        results.append((f'memory_{h}',0,ranked(memory(texts,h))))
    stats={}; per_method={}; raw=[]
    for name,seed,orders in results:
        rows=[]
        for q,order in zip(samples,orders):
            pos=order.index(q['objective'])+1
            rows.append([pos==1,pos<=2,pos<=3,1/pos])
            raw.append({'method':name,'seed':seed,'id':q['id'],'gold':q['objective'],
                        'rank':pos,'order':' '.join(order)})
        per_method.setdefault(name,[]).append(np.array(rows,dtype=float))
    write_csv('replication.csv',raw)
    for name,recs in per_method.items():
        matrix=np.array(recs).mean(axis=1)
        stats[name]={k:{'mean':a.mean(),'sd':a.std(ddof=1) if len(a)>1 else None}
                    for k,a in zip(['top1','top2','top3','mrr'],matrix.T)}
    diff=(per_method['memory_3'][0][:,0]-per_method['ridge'][0][:,0]).reshape(12,6).mean(axis=1)
    boot=np.random.default_rng(SEED).choice(diff,size=(10000,12),replace=True).mean(axis=1)
    return {'n':72,'metrics':stats,'memory3_minus_ridge':diff.mean(),
            'paired_by_scenario':np.quantile(boot,[.025,.975]).tolist()}

def crosscheck():
    groups={}
    for line in (ROOT/'results/instances.jsonl').read_text(encoding='utf8').splitlines():
        r=json.loads(line);t=r['task'];m=t['objective']
        if m=='rooms': continue
        key=t['family']+'-'+r['id'].split('-')[1]
        groups.setdefault(key,[]).append(r)
    raw=[]; summary={}
    for key,block in groups.items():
        fam=block[0]['task']['family']; n=len(block[0]['task']['jobs'])
        assert [r['task']['objective'] for r in block]==list(
                engine.SEQUENCE if fam=='sequence' else ('count','weight'))
        assert all(r['task']['jobs']==block[0]['task']['jobs'] and
                   r['task']['gap']==block[0]['task']['gap'] and
                   engine.verify(r['task'],r['proposal']) for r in block)
        scores=[[engine.value(r['task'],v['proposal']) for v in block] for r in block]
        assert all(scores[i][i]==r['oracle'] for i,r in enumerate(block))
        strict=all(all(scores[i][j]!=r['oracle'] for j in range(len(block)) if j!=i)
                   for i,r in enumerate(block))
        raw.append(dict(group=key,n=n,strict=int(strict),scores=json.dumps(scores)))
        stat=summary.setdefault(fam,{'tables':0,'strict':0})
        stat['tables']+=1;stat['strict']+=int(strict)
    write_csv('contrast.csv',raw)
    return {'original':summary,'generated':[distinguish(['count','weight']),distinguish(engine.SEQUENCE)]}

if __name__=='__main__':
    torch.set_num_threads(2)
    torch.use_deterministic_algorithms(True)
    out={'contrasts':crosscheck(),'replication':text_experiment()}
    dump('results/supplement.json',out)
    print(json.dumps(out,indent=1))
