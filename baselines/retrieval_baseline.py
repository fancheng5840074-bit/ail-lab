"""Full-snapshot lexical controls. CPU, offline. No model or remote execution."""
import hashlib,json,math,re,sys
from pathlib import Path
from collections import Counter,defaultdict
from array import array
import numpy as np
from upstream import premise_metrics as pm
from upstream import search_metrics as sm

HERE=Path(__file__).resolve().parent
OUT=HERE/'results'
OUTPUT_DEPTH=100
KS=[1,5,10,50,100]
STYLE=['q1a_lean','q1b_latex','q1c_natural','q2_slogan','q3_nickname','q4_special_case']
MODES=['formal','informal','rrf60']

def read(name):
    return json.loads((HERE/name).read_bytes())

def verify_sources():
    manifest=read('sources.json')
    for path,r in manifest['github'].items():
        data=(HERE/path).read_bytes()
        oid=hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()
        if oid!=r['github_blob']: raise ValueError('Unexpected upstream bytes: '+path)
    corpus=HERE/'data/mathlib.jsonl'
    if corpus.stat().st_size!=manifest['bytes']: raise ValueError('Incomplete corpus')
    with corpus.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=manifest['sha256']:
            raise ValueError('Corpus checksum mismatch')
    return corpus

def queries():
    qr=read('upstream/MathlibQR.json')
    shared=set(read('upstream/MathlibQR_shared171.json')['shared_declarations'])
    mpr=read('upstream/MathlibMPR.json')
    rows=[]
    for r in qr:
        for style in STYLE:
            q=(r.get(style) or '').strip()
            if q:
                rows.append(dict(task='QR',id=r['id'],style=style,text=q,shared=r['full_name'] in shared,
                                 gold=r['full_name'],exclude=None))
    assert len(set(r['id'] for r in rows))==200 and len(rows)==946
    assert len(shared)==171 and sum(d['shared'] for d in rows)==810
    for r in mpr:
        for style,text in [('joint',r['NL_main_result']+'\n'+r['formal_statement']),
                           ('natural',r['NL_main_result'])]:
            rows.append(dict(task='MPR',id=r['id'],style=style,text=text,
                             exclude=r['formal_main_result'],gold=r['premise_group']))
    assert len(mpr)==69
    return rows

# Includes Unicode identifier parts, standard operators and TeX command names.
CAMEL=re.compile(r'(?<=[a-z0-9])(?=[A-Z])')
TOKEN=re.compile(r'[^\W_]+|[≤≥∈∉↔→∀∃≠⊆∑∏∪∩⊔⊓∞]')
def terms(text):
    return TOKEN.findall(CAMEL.sub(' ',text).casefold())

class Index:
    """Keep postings only for terms used in the evaluation stream (no judgement access).
    Corpus lengths and IDF use all documents. Exact scores for this fixed query set.
    """
    def __init__(self,vocab):
        self.vocab=vocab
        self.lens=array('I')
        self.ids=defaultdict(lambda:array('I'))
        self.counts=defaultdict(lambda:array('I'))
    def add(self,text):
        ts=terms(text); i=len(self.lens)
        self.lens.append(len(ts))
        for t,n in Counter(ts).items():
            if t in self.vocab:
                self.ids[t].append(i)
                self.counts[t].append(n)
    def finalize(self):
        lens=np.asarray(self.lens,dtype=np.float64); n=len(lens)
        norm=1.2*(.25+.75*lens/lens.mean())
        self.pos={}; self.val={}
        for t,indices in self.ids.items():
            x=np.asarray(indices,dtype=np.int32)
            tf=np.asarray(self.counts[t],dtype=np.float64)
            idf=math.log1p((n-len(x)+.5)/(len(x)+.5))
            self.pos[t]=x
            self.val[t]=idf*(tf*2.2)/(tf+norm[x])
        self.ids.clear(); self.counts.clear()
    def rank(self,ts,ban):
        scores=np.zeros(len(self.lens),dtype=np.float64)
        for t in sorted(set(ts)):
            if t in self.pos:
                scores[self.pos[t]]+=self.val[t]
        if ban: scores[ban]=0
        candidates=np.flatnonzero(scores>0)
        if len(candidates)>OUTPUT_DEPTH:
            vals=scores[candidates]
            floor=np.partition(vals,-OUTPUT_DEPTH)[-OUTPUT_DEPTH]
            candidates=candidates[vals>=floor]
        return candidates[np.argsort(-scores[candidates],kind='stable')[:OUTPUT_DEPTH]].tolist()

def fusion(lhs,rhs):
    pool=defaultdict(float)
    for row in (lhs,rhs):
        for k,i in enumerate(row,1):
            pool[i]+=1.0/(60+k)
    return sorted(pool,key=lambda i:(-pool[i],i))[:OUTPUT_DEPTH]

def run():
    corpus=verify_sources()
    OUT.mkdir(exist_ok=True)
    qs=queries()
    vocab={t for q in qs for t in terms(q['text'])}
    print('Queries',len(qs),'unique tokens',len(vocab),flush=True)
    names=[]; locations=defaultdict(list)
    formal=Index(vocab); natural=Index(vocab)
    with corpus.open('rb') as f:
        for i,line in enumerate(f):
            r=json.loads(line)
            name='.'.join(map(str,r['name']))
            names.append(name);locations[name].append(i)
            formal.add(name+' '+(r['signature'] or ''))
            natural.add((r['informal_name'] or '')+' '+(r['informal_description'] or ''))
            if i%50000==0: print('Indexed',i,flush=True)
    for idx in (formal,natural): idx.finalize()
    all_qr={q['gold'] for q in qs if q['task']=='QR'}
    fair_qr={q['gold'] for q in qs if q.get('shared')}
    mpr=[q for q in qs if q['task']=='MPR' and q['style']=='joint']
    all_groups=[g for q in mpr for g in q['gold']]
    meta={'documents':len(names),'distinct_names':len(locations),
          'missing_qr_names':sorted(all_qr-set(names)),
          'missing_shared_names':sorted(fair_qr-set(names)),
          'mpr_removed_target_ids':[q['id'] for q in mpr if q['exclude'] in locations],
          'mpr_n_groups':len(all_groups),'mpr_groups_with_no_doc':sum(
              not any(t in locations for t in g['docs']) for g in all_groups),
          'numpy':np.__version__,'python':sys.version.split()[0]}
    print(meta,flush=True)
    (OUT/'snapshot.json').write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf8')
    with (OUT/'ranks.jsonl').open('w',encoding='utf8') as f:
        for j,q in enumerate(qs):
            ts=terms(q['text']); ban=locations.get(q['exclude'],[])
            left=formal.rank(ts,ban); right=natural.rank(ts,ban)
            for mode,rank in zip(MODES,(left,right,fusion(left,right))):
                item=dict(task=q['task'],id=q['id'],style=q['style'],method=mode,
                          retrieved=[names[k] for k in rank])
                f.write(json.dumps(item,ensure_ascii=False,separators=(',',':'))+'\n')
            if (j+1)%250==0:print('Ranked',j+1,flush=True)
    from score import evaluate
    evaluate(OUT/'ranks.jsonl',OUT)

if __name__=='__main__': run()
