"""From this directory: python -X utf8 reproduce.py [--train]. Fails on drift."""
from pathlib import Path
from math import isclose
import argparse,csv,json,subprocess,sys
from ail import ROOT,read

def step(*args):
    print("Running",*args,flush=True)
    subprocess.run([sys.executable,'-X','utf8',*args],cwd=ROOT,check=True)

def validate():
    a=read('results/summary.json')
    b=read('results/supplement.json')
    d=read('results/audit.json')
    values=[
        a['retrieval']['n']==48 and a['retrieval']['direct']==48,
        a['retrieval']['accept_if_overwritten']==12 and a['retrieval']['reject_with_flag']==12,
        sum(a['numeric']['oracle_matches'].values())==1200,
        sum(t['attempts'] for t in a['numeric']['mutations'].values())==5952,
        not any(t['accepted'] for t in a['numeric']['mutations'].values()),
        b['contrasts']['original']['interval']['strict']==5,
        b['contrasts']['original']['sequence']['strict']==91,
        d['all_pairwise_disjoint']=={'interval':3,'sequence':85},
        d['adaptive']=={'n':1152,'superficial':1152,'verified':0},
        d['transplanted']=={'n':1200,'same_evidence':843,'valid_after_rebinding':877},
        d['nonzero_gap']==14 and len(d['changed_when_gap_zero'])==5,
    ]
    for section,total,counts in [
        (a['retrieval'],48,{'cards':(22,45),'centroid':(39,47),'ridge':(39,47),
                           'attention':(92/5,179/5),'no_attention':(103/5,174/5)}),
        (b['replication'],72,{'cards':(42,69),'centroid':(60,71),'ridge':(59,69),
                           'attention':(143/5,287/5),'no_attention':(149/5,285/5),
                           'memory_1':(56,69),'memory_3':(55,69)})]:
        for name,(top1,top3) in counts.items():
            values.extend([isclose(section['metrics'][name]['top1']['mean']*total,top1),
                           isclose(section['metrics'][name]['top3']['mean']*total,top3)])
    if not all(values):
        raise RuntimeError('Metrics differ from the archived pilot. Review results and software versions.')
    print('Pilot regression checks passed:',len(values),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--train', action='store_true')
    p.add_argument('--check-only',action='store_true')
    args=p.parse_args()
    if not args.check_only:
        if args.train: step('retrieval.py')
        for script in ('evaluate.py','supplement.py','audit.py'): step(script)
    step('-m','unittest','-v')
    validate()
