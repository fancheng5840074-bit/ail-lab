"""Identical scoring across complete run files. Aggregate with pinned upstream metrics."""
import csv, json,sys
from collections import defaultdict
from pathlib import Path
import numpy as np
from retrieval_baseline import OUT,queries,pm,sm,KS,STYLE

# Complete list of *literal* names containing :: in the pinned Mathlib JSONL.
# Keys are zero-based row numbers, checked against the corpus by the T3 audit.
# These names denote Lean notation declarations. Do not parse them as doc IDs.
QR_LITERAL_NAMES = {
    130069: 'Multiset.term_::ₘ_',
    138518: 'NzsNum.term_::_',
    165062: 'SNum.term_::_',
    176648: "Stream'.term_::_",
    184004: 'Sym.term_::_',
    184005: 'Sym.term_::ₛ_',
    187347: 'TypeVec.term_:::_',
    187348: 'TypeVec.term_:::__1',
    190863: 'Vector3.term_::_',
    243240: 'List.Vector.term_::ᵥ_',
    306596: 'Mathlib.Tactic.FieldSimp.NF.term_::ᵣ_',
    307092: 'Mathlib.Tactic.Module.NF.term_::ᵣ_',
}

def bare_qr_name(name):
    return '::' not in name or name in QR_LITERAL_NAMES.values()

def save_csv(p,rows):
    with p.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

def pair_summary(cache,rows):
    # Resample whole declarations, preserving all aliases in each draw.
    rng=np.random.default_rng(20261219)
    tests=[]
    for task,metric,subset in [
        ('QR','nDCG@10',[r for r in rows if r['task']=='QR' and r['shared']]),
        ('MPR','Covered@50',[r for r in rows if r['task']=='MPR' and r['style']=='joint'])]:
        for method in sorted(set(cache)-{'formal'}):
            clusters=defaultdict(list)
            for q in subset:
                key=(task,q['id'],q['style'])
                def value(m):
                    ret=cache[m][key]
                    if task=='QR': return sm.ndcg_at_k(ret,q['gold'],10)
                    return pm.score_one(ret,q['gold'])['covered'][50]
                clusters[q['id']].append(value(method)-value('formal'))
            sizes=np.array([len(a) for a in clusters.values()])
            sums=np.array([sum(a) for a in clusters.values()])
            idx=rng.integers(0,len(sizes),size=(5000,len(sizes)))
            boots=sums[idx].sum(axis=1)/sizes[idx].sum(axis=1)
            lo,hi=np.quantile(boots,[.025,.975])
            tests.append(dict(task=task,metric=metric,contrast=method+' - formal',clusters=len(sizes),
                       delta_pp=100*sums.sum()/sizes.sum(),lo_pp=100*lo,hi_pp=100*hi))
    return tests

def evaluate(path,dest):
    rows=queries()
    look={(r['task'],r['id'],r['style']):r for r in rows}
    cache=defaultdict(dict)
    with path.open(encoding='utf8') as f:
        for line in f:
            d=json.loads(line)
            key=(d['task'],d['id'],d['style'])
            m=d['method']; ret=d['retrieved']
            if key not in look or key in cache[m] or type(ret) is not list or any(type(s)!=str for s in ret):
                raise ValueError('unexpected or duplicate key or malformed ranking')
            if len(ret)>100 or any(not s or s!=s.strip() for s in ret):
                raise ValueError('at most 100 nonempty declaration names')
            if key[0]=='MPR':
                ret=[pm.short_name(s) for s in ret]
            elif any(not bare_qr_name(s) for s in ret):
                raise ValueError('use bare full declaration names for QR')
            if look[key]['exclude'] in ret: raise ValueError('self match')
            cache[m][key]=ret
    if not cache: raise ValueError('no ranks')
    qr=[];mpr=[];detail=[]
    for mode,records in cache.items():
        if set(records)!=set(look): raise ValueError('missing ranks: submit [] for failures')
        searches=[]; groups=[]
        for (task,qid,style),r in look.items():
            ret=records[(task,qid,style)]
            report=dict(method=mode,task=task,id=qid,style=style,first_hit='',covered50='',returned=len(ret))
            if task=='QR':
                searches.append(dict(shared=r['shared'],style=style,
                     ndcg={str(k):sm.ndcg_at_k(ret,r['gold'],k) for k in KS},
                     recall={str(k):sm.recall_at_k(ret,r['gold'],k) for k in KS}))
                report['first_hit']=sm.hit_position(ret,r['gold']) or ''
            else:
                sc=pm.score_one(ret,r['gold'])
                groups.append((style,sc))
                report['covered50']=sc['covered'][50]
            detail.append(report)
        for label in ['fair','full']+STYLE:
            pack=[d for d in searches if label=='full' or (label=='fair' and d['shared']) or d['style']==label]
            qr.append({'method':mode,'slice':label,**sm.summarize(pack,KS)})
        for style in ('joint','natural'):
            pack=[d for s,d in groups if style==s]
            score=pm.aggregate(pack)
            mpr.append({'method':mode,'slice':style,'n':len(pack),
                    **{f'{name}@{k}':v/100 for name,vals in score.items() for k,v in vals.items()}})
    dest.mkdir(parents=True,exist_ok=True)
    save_csv(dest/'qr.csv',qr)
    save_csv(dest/'mpr.csv',mpr)
    save_csv(dest/'per_query.csv',detail)
    if 'formal' in cache and len(cache)>1:
        scores=pair_summary(cache,rows);save_csv(dest/'paired.csv',scores)
        print(scores)
    for d in qr:
        if d['slice'] in ('fair','full','q1c_natural'):
            print(d['method'],d['slice'],d['n'],round(d['ndcg@10'],5),round(d['recall@10'],5))
    for d in mpr:
        print(d['method'],d['slice'],d['n'],round(d['recall_group@50'],5),round(d['covered@50'],5))

if __name__=='__main__':
    if len(sys.argv)==1: evaluate(OUT/'ranks.jsonl',OUT)
    elif len(sys.argv)==3: evaluate(Path(sys.argv[1]),Path(sys.argv[2]))
    else: raise SystemExit('python score.py [ranks.jsonl destination_directory]')
