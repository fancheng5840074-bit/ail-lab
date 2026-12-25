"""Check local version links. --refetch only reads public pinned challenge files."""
import hashlib, json, argparse
from pathlib import Path
from urllib.request import urlopen
ROOT=Path(__file__).resolve().parent
def load(f):
    return json.loads((ROOT/f).read_bytes())

def check(refetch=False):
    observed=load('observed.json')
    ids=set()
    labels=[]
    for group in load('pairs.json')['groups']:
        p=group['palomar']; name=f"{p['id']}-v{p['version']}.json"
        data=load(name)
        src=data['source']; rec=observed[src['commit']]
        f=data['formalization']
        assert (data['id'],data['version'],data['status'])==(p['id'],p['version'],'registered')
        assert rec['repository_full_name']==src['repository'] and rec['ref']==src['commit']
        assert rec['path']==p['statement_path']==f['challenge_path']
        sha=rec['sha256']
        if refetch:
            url='https://raw.githubusercontent.com/'+src['repository']+'/'+src['commit']+'/'+rec['path']
            with urlopen(url,timeout=30) as stream:
                sha=hashlib.sha256(stream.read()).hexdigest()
        assert sha==data['verification']['challenge_sha256']
        for q in group['probes']:
            assert q['id'] not in ids
            ids.add(q['id'])
            if q['scope_label']=='reported_covered':
                assert q['declaration'] in f['theorem_names']
            else:
                assert q['scope_label']=='explicitly_outside' and q['declaration'] is None
            labels.append(q['scope_label'])
        print(group['group_id'],name,f['lean_toolchain'],len(f['theorem_names']),'registered declarations')
    assert len(ids)==6 and labels.count('reported_covered')==4
    print('Checked four version bindings and six labels. No Lean proof replay.')
if __name__=='__main__':
    if not __debug__: raise RuntimeError('Please enable Python assertions.')
    p=argparse.ArgumentParser()
    p.add_argument('--refetch',action='store_true')
    check(p.parse_args().refetch)
