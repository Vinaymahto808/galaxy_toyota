import json, os, numpy as np
from rf import *
seed=int(os.environ.get('CFG_SEED','1')); nh=int(os.environ.get('CFG_NH','220')); lam=int(os.environ.get('CFG_LAM','40')); la=float(os.environ.get('CFG_LA','.06'))
out=os.environ.get('CFG_OUT','t/hg_lip_candidate_one.json')
rng=np.random.default_rng(seed); rd=lambda x:np.round(np.asarray(x,float),4).tolist()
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
pair=np.mean(pair,0); allm=np.mean(r,0); score=float(pair.mean())
# save candidate
mu,sd,w,c=go(NM); d=len(mu)
json.dump(dict(edges=rd(edges),ctx=CT,mu=rd(mu),sd=rd(sd),w1=rd(W),b1=rd(b),w2=rd(w[d:]),lin=rd(w[:d]*.5),b2=rd(c),gain=rd(g),mean=rd(np.mean(M,0)),H=rd(H)),open(out,'w'),separators=(',',':'))
meta=dict(seed=seed,nh=nh,lam=lam,la=la,score=score,pair=pair.tolist(),all=allm.tolist(),out=out)
open(out+'.meta.json','w').write(json.dumps(meta))
print('DONE', json.dumps(meta), flush=True)
