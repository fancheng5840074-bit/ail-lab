"""Text-only rankers. No use of task headers or hidden numerical data in ranking."""
from collections import Counter
import math, random
import numpy as np
import torch
from torch import nn
from torch.nn import functional as F
from ail import IDS, KEYS, ROOT, read

SEEDS = (17,29,43,59,83)
EPOCHS = 60
CAP = 96
D = 48
PREFIXES = ("","","","计划员询问，","能不能帮忙，","本轮请按以下要求，","请根据给定表格，")
PHRASES = read('train_phrases.json')
TRAIN = [(sentence,i) for i,m in enumerate(IDS) for sentence in PHRASES[m]]
VOCAB = {c:i+2 for i,c in enumerate(sorted(set(''.join(KEYS+list(PREFIXES)+[s for s,_ in TRAIN]))))}
def ids(texts):
    rows = [[VOCAB.get(c,1) for c in s[:CAP]] or [1] for s in texts]
    length = max(map(len,rows))
    return torch.tensor([r+[0]*(length-len(r)) for r in rows],dtype=torch.long)

class Encoder(nn.Module):
    """Shared encoder with one self-attention block or its tokenwise ablation."""
    def __init__(self, attention=True):
        super().__init__()
        self.embed = nn.Embedding(len(VOCAB)+2,D,padding_idx=0)
        self.ff = nn.Sequential(nn.Linear(D,2*D),nn.GELU(),nn.Dropout(.1),nn.Linear(2*D,D))
        self.norm = nn.LayerNorm(D)
        self.final = nn.LayerNorm(D)
        self.proj = nn.Linear(D,D,bias=False)
        self.drop = nn.Dropout(.1)
        self.attn = nn.MultiheadAttention(D,4,dropout=.1,batch_first=True) if attention else None
        if attention:
            self.prenorm = nn.LayerNorm(D)
        pos = torch.arange(CAP).float().unsqueeze(1)*torch.exp(-math.log(10000)*torch.arange(0,D,2)/D)
        self.register_buffer('position',torch.stack([torch.sin(pos),torch.cos(pos)],-1).reshape(CAP,D))
    def forward(self,x):
        mask=x.eq(0)
        z=self.embed(x)+.2*self.position[:x.size(1)]
        if self.attn is not None:
            h=self.prenorm(z)
            a=self.attn(h,h,h,key_padding_mask=mask,need_weights=False)[0]
            z=z+self.drop(a)
        z=self.final(z+self.drop(self.ff(self.norm(z))))
        z=z.masked_fill(mask[:,:,None],0).sum(dim=1) / (~mask).sum(dim=1,keepdim=True)
        return F.normalize(self.proj(z),dim=-1)
    def score(self,texts):
        self.eval()
        with torch.no_grad():
            return (self(ids(texts)) @ self(ids(KEYS)).T).numpy()

def train(seed,attention):
    torch.manual_seed(seed)
    rng=random.Random(seed)
    model=Encoder(attention)
    opt=torch.optim.AdamW(model.parameters(),lr=.003,weight_decay=.01)
    y=torch.tensor([i for _,i in TRAIN])
    cards=ids(KEYS)
    history=[]
    for epoch in range(EPOCHS):
        model.train()
        x=ids([rng.choice(PREFIXES)+s for s,_ in TRAIN])
        logits=12*(model(x)@model(cards).T)
        loss=F.cross_entropy(logits,y)
        opt.zero_grad()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(),1.)
        opt.step()
        if epoch==0 or (epoch+1)%10==0:
            history.append([epoch+1,round(loss.item(),6),int((logits.argmax(1)==y).sum())])
    return model,history

def save_all():
    from ail import dump
    torch.set_num_threads(2)
    torch.use_deterministic_algorithms(True)
    stats=[]
    (ROOT/'weights').mkdir(exist_ok=True)
    for seed in SEEDS:
        for attention in (False,True):
            name='attention' if attention else 'no_attention'
            model,h=train(seed,attention)
            rec=dict(method=name,seed=seed,parameters=sum(p.numel() for p in model.parameters()),
                     epoch_loss_correct=h)
            stats.append(rec)
            print(name,seed,rec['parameters'],h[-1],flush=True)
            torch.save({'vocab':VOCAB,'keys':KEYS,'params':model.state_dict()},
                       ROOT/f'weights/{name}_{seed}.pt')
    dump('results/training.json',stats)

def load_model(seed=SEEDS[0],attention=True):
    name='attention' if attention else 'no_attention'
    obj=torch.load(ROOT/f'weights/{name}_{seed}.pt',map_location='cpu',weights_only=True)
    if obj['vocab']!=VOCAB or obj['keys']!=KEYS:
        raise ValueError("Retrain after changing the card text or vocabulary")
    model=Encoder(attention)
    model.load_state_dict(obj['params'])
    return model.eval()

def grams(t):
    return Counter(t[i:i+j] for j in (1,2,3) for i in range(len(t)-j+1))

def tfidf_scores(texts,mode):
    # Vocabulary, document frequencies and any supervised weights use training data only.
    docs=KEYS if mode=='cards' else [s for s,_ in TRAIN]
    df=Counter()
    for s in docs:
        df.update(grams(s).keys())
    index={g:(i,math.log((1+len(docs))/(v+1))+1) for i,(g,v) in enumerate(sorted(df.items()))}
    def features(sentences):
        x=np.zeros((len(sentences),len(index)))
        for i,s in enumerate(sentences):
            for g,count in grams(s).items():
                if g in index:
                    j,idf=index[g]
                    x[i,j]=count*idf
        return x/np.maximum(np.linalg.norm(x,axis=1,keepdims=True),1e-12)
    x=features(docs)
    q=features(texts)
    if mode=='cards':
        return q@x.T
    labels=np.eye(len(IDS))[[i for _,i in TRAIN]]
    if mode=='centroid':
        avg=labels.T@x
        return q@(avg/np.linalg.norm(avg,axis=1,keepdims=True)).T
    if mode=='ridge':
        return (q@x.T)@np.linalg.solve(x@x.T+.1*np.eye(len(x)),labels)
    raise ValueError(mode)

def ranked(scores):
    return [[IDS[i] for i in row] for row in np.argsort(-scores,axis=1,kind='stable')]

if __name__=='__main__':
    save_all()
