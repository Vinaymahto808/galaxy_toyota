import json, os, numpy as np
from pathlib import Path
from rf import *

def run_one(seed=1, nh=220, lam=40, la=.06):
    rng=np.random.default_rng(seed)
    rd=lambda x:np.round(np.asarray(x,float),4).tolist()
    def go(tr):
        X=np.concatenate([feat(m) for m in tr]); Y=np.concatenate([tgt(m,la) for m in tr]); mu,sd=X.mean(0),X.std(0)+.1; w,m0,y0=ridge(F(X,mu,sd),Y,lam*3); return mu,sd,w,y0-m0@w
    W=rng.normal(size=(19*len(CT),nh))*1.2/np.sqrt(19*len(CT)); b=rng.uniform(-1,1,nh); F=lambda x,mu,sd:np.hstack([(x-mu)/sd*.5,np.tanh((x-mu)/sd@W+b)])
    r=[];S=[];M=[];pair=[]
    for n in NM:
        x=feat(n); mu,sd,w,c=go([m for m in NM if m!=n]); P=F(x,mu,sd)@w+c; y=tgt(n,la); sp=x[:,NB]>-2
        S.append(y[sp].std(0)/P[sp].std(0)); M.append(y[sp].mean(0))
    g=np.mean(S,0)*.92; mean=np.mean(M,0)
    for n in NM:
        x=feat(n); mu,sd,w,c=go([m for m in NM if m!=n]); P=F(x,mu,sd)@w+c; y=tgt(n,la); sp=x[:,NB]>-2
        P=np.clip(mean+(P-mean)*g,0,1); r.append([np.corrcoef(P[sp,i],y[sp,i])[0,1] for i in (0,1)])
        if n in PAIR_NAMES: pair.append(r[-1])
    pair=np.mean(pair,0); allm=np.mean(r,0)
    score=float(pair.mean())
    return score, pair, allm, g, mean, dict(seed=seed,nh=nh,lam=lam,la=la)

configs=[
    dict(seed=1,nh=220,lam=40,la=.06),
    dict(seed=2,nh=220,lam=40,la=.06),
    dict(seed=4,nh=260,lam=40,la=.06),
]
best=None; results=[]
for cfg in configs:
    score,pair,allm,g,mean,meta=run_one(**cfg)
    results.append((score,pair,allm,meta))
    print(f"cfg={meta} pair={np.round(pair,3)} all={np.round(allm,3)} score={score:.4f}", flush=True)
    if best is None or score>best[0]: best=(score,pair,allm,g,mean,meta)

print('BEST', best[5], 'pair', np.round(best[1],3), 'all', np.round(best[2],3), 'score', round(best[0],4), flush=True)
seed=best[5]['seed']; nh=best[5]['nh']; lam=best[5]['lam']; la=best[5]['la']
rng=np.random.default_rng(seed); rd=lambda x:np.round(np.asarray(x,float),4).tolist()
def go(tr):
    X=np.concatenate([feat(m) for m in tr]); Y=np.concatenate([tgt(m,la) for m in tr]); mu,sd=X.mean(0),X.std(0)+.1; w,m0,y0=ridge(F(X,mu,sd),Y,lam*3); return mu,sd,w,y0-m0@w
W=rng.normal(size=(19*len(CT),nh))*1.2/np.sqrt(19*len(CT)); b=rng.uniform(-1,1,nh); F=lambda x,mu,sd:np.hstack([(x-mu)/sd*.5,np.tanh((x-mu)/sd@W+b)])
S=[];M=[]
for n in NM:
    x=feat(n); mu,sd,w,c=go([m for m in NM if m!=n]); P=F(x,mu,sd)@w+c; y=tgt(n,la); sp=x[:,NB]>-2
    S.append(y[sp].std(0)/P[sp].std(0)); M.append(y[sp].mean(0))
g=np.mean(S,0)*.92; mean=np.mean(M,0)
mu,sd,w,c=go(NM); d=len(mu)
out='t/hg_lip_candidate_multi.json'
json.dump(dict(edges=rd(edges),ctx=CT,mu=rd(mu),sd=rd(sd),w1=rd(W),b1=rd(b),w2=rd(w[d:]),lin=rd(w[:d]*.5),b2=rd(c),gain=rd(g),mean=rd(np.mean(M,0)),H=rd(H)),open(out,'w'),separators=(',',':'))
print('saved', out, flush=True)
