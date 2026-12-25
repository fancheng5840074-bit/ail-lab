"""Post-hoc complementarity checks, deliberately separate from PLAN.md endpoints."""
import json
from collections import defaultdict
from retrieval_baseline import OUT, queries, MODES, pm
def analyze():
    data=defaultdict(dict)
    for s in (OUT/'ranks.jsonl').read_text(encoding='utf8').splitlines():
        r=json.loads(s)
        data[(r['task'],r['id'],r['style'])][r['method']]=r['retrieved']
    fair={m:set() for m in MODES}
    mpr={m:set() for m in MODES}
    leaked=[]
    for q in queries():
        key=(q['task'],q['id'],q['style'])
        if q['task']=='QR' and q['shared']:
            for m in MODES:
                if q['gold'] in data[key][m][:10]:
                    fair[m].add(q['id']+'_'+q['style'])
        if q['task']=='MPR' and q['style']=='joint':
            if any(d in q['text'] for g in q['gold'] for d in g['docs']):
                leaked.append(q['id'])
            for m in MODES:
                if pm.score_one(data[key][m],q['gold'])['covered'][50]:
                    mpr[m].add(q['id'])
    def describe(d):
        f,i,r=[d[m] for m in MODES]
        return {'successes':{m:len(d[m]) for m in MODES},
           'formal_only_vs_informal':len(f-i),'informal_only_vs_formal':len(i-f),
           'both':len(f&i),'union':len(f|i),
           'gained_rrf_vs_formal':sorted(r-f),'lost_rrf_vs_formal':sorted(f-r)}
    result={'qr_fair_at10':describe(fair),'mpr_joint_at50':describe(mpr),
            'mpr_joint_contains_doc':leaked,
            'mpr_joint_without_doc_mentions':{m:len(d-set(leaked)) for m,d in mpr.items()},
            'mpr_joint_without_doc_mentions_n':69-len(leaked)}
    (OUT/'diagnostics.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    print(json.dumps(result,indent=2))
if __name__=='__main__':analyze()
