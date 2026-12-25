"""Independent small tests and checks of the official metric semantics."""
import math, unittest, json
from collections import Counter
import numpy as np
from retrieval_baseline import Index, terms, fusion, queries, pm, sm, OUT

class Tests(unittest.TestCase):
    def test_exact_bm25(self):
        items=['one one ','two three one','one three','three','one one','two three']
        ts=terms('one two one')
        idx=Index(set(ts))
        for s in items: idx.add(s)
        idx.finalize()
        lens=[len(s.split()) for s in items]
        for banned in [[],[4]]:
            target=[]
            for i,s in enumerate(items):
                score=0.
                for t in set(ts):
                    df=sum(t in d.split() for d in items)
                    tf=s.split().count(t)
                    idf=math.log((len(items)+1)/(df+.5))
                    score+=idf*tf*2.2/(tf+1.2*(.25+.75*lens[i]/np.mean(lens)))
                if i not in banned and score>0: target.append((i,score))
            self.assertEqual(idx.rank(ts,banned),[i for i,s in sorted(target,key=lambda v:-v[1])])
        self.assertEqual(idx.rank(['absent'],[]),[])
    def test_tie_cutoff(self):
        idx=Index({'abc'})
        for _ in range(125):idx.add('abc')
        idx.finalize()
        self.assertEqual(idx.rank(['abc'],[0]),list(range(1,101)))
        self.assertEqual(fusion([1,2],[2,1]),[1,2])
    def test_official_scores(self):
        groups=[{'kind':'original','docs':['x','y']},{'kind':'original','docs':['z']},
                {'kind':'alternative','docs':['p']}]
        s=pm.score_one(['a::x::4','p'],groups,[1,2])
        self.assertEqual(s['covered'],{1:0,2:1})
        self.assertAlmostEqual(s['recall_group'][2],2/3)
        self.assertAlmostEqual(sm.ndcg_at_k(['q','x'],'x',10),1/math.log2(3))
    def test_splits(self):
        r=queries()
        self.assertEqual(Counter(q['task'] for q in r),{'QR':946,'MPR':138})
        self.assertEqual(sum(q['style']=='q1c_natural' for q in r),199)
        self.assertTrue(all(any(g['kind']=='original' for g in q['gold']) for q in r if q['task']=='MPR'))
    def test_saved_scores(self):
        f=OUT/'ranks.jsonl'
        if not f.exists():self.skipTest('run retrieval_baseline.py first')
        keys=set()
        with f.open(encoding='utf8') as stream:
            for line in stream:
                r=json.loads(line)
                key=(r['task'],r['id'],r['style'],r['method'])
                self.assertNotIn(key,keys)
                keys.add(key)
                self.assertLessEqual(len(r['retrieved']),100)
        self.assertEqual(len(keys),3*1084)
if __name__=='__main__':
    unittest.main()
