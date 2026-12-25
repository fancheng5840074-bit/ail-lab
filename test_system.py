import unittest
from copy import deepcopy
from unittest.mock import patch
from ail import read, CARDS, IDS, task_for, execute, compile_ail, distinguish
import engine

class IntegrationTests(unittest.TestCase):
    def test_closed_registry(self):
        for field,value in [('solver','weight'),('requires',{}),('evidence','upper'),('ensures',{})]:
            doc=read('library.ail.json')
            doc['cards'][0][field]=value
            with self.assertRaises(ValueError):
                compile_ail(doc)
        doc=read('library.ail.json')
        doc['cards'].append(doc['cards'][0])
        with self.assertRaises(ValueError):
            compile_ail(doc)

    def test_wrong_objective_and_topk(self):
        task=read('examples/home.json')['task']
        p=engine.solve(task,'count')
        self.assertEqual(engine.value(task,p),10)
        self.assertFalse(engine.verify(task,p))
        self.assertEqual(execute(task,['count','weight'],1)['status'],'no_match')
        answer=execute(task,['count','weight'],2)
        self.assertEqual(answer['rank'],2)
        self.assertEqual(answer['proposal']['claim'],14)
        self.assertEqual(answer['proposal'],read('examples/home.proof.json'))
        task['gap']=10
        self.assertFalse(engine.verify(task,answer['proposal']))
        self.assertEqual(execute(task,IDS,6)['proposal']['claim'],10)

    def test_unsupported(self):
        for name in ('online','unknown'):
            with patch('engine.solve',side_effect=AssertionError()):
                self.assertEqual(execute(read('examples/'+name+'.json')['task'],IDS,6)['status'],'unsupported')

    def test_prevent_failed_witness_release(self):
        task=read('examples/factory.json')['task']
        q=engine.solve(task,task['objective'])
        q['certificate']['margins'][0]+=1
        with patch('engine.solve',return_value=q):
            ans=execute(task,IDS,6)
            self.assertEqual(ans,{'status':'certificate_failed'})

    def test_preference_tables(self):
        for methods in [('count','weight'),engine.SEQUENCE]:
            w=distinguish(methods)
            self.assertEqual(len(w['jobs']),3)
            for i,goal in enumerate(methods):
                row=w['scores_by_objective'][i]
                self.assertEqual(row.count(row[i]),1)
                self.assertEqual(row[i],engine.oracle(task_for(goal,w['jobs'])))
        with self.assertRaises(ValueError):
            distinguish(['rooms','count'])

    def test_fixed_regression_examples(self):
        for ex in read('results/mutant_examples.json').values():
            self.assertFalse(engine.verify(ex['task'],ex['proposal']))
            self.assertEqual(ex['oracle'],engine.oracle(ex['task']))

if __name__=='__main__':
    unittest.main()
