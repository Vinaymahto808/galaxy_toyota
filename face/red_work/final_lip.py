import json,os; from pathlib import Path; from rf import *
LA=.06; nh=220; lam=40; rng=np.random.default_rng(1); rd=lambda x:np.round(np.asarray(x,float),4).tolist()
def go(tr):
    X=np.concatenate([feat(m) for m in tr]); Y=np.concatenate([tgt(m,LA) for m in tr]); mu,sd=X.mean(0),X.std(0)+.1; w,m0,y0=ridge(F(X,mu,sd),Y,lam*3); return mu,sd,w,y0-m0@w
W=rng.normal(size=(19*len(CT),nh))*1.2/np.sqrt(19*len(CT)); b=rng.uniform(-1,1,nh); F=lambda x,mu,sd:np.hstack([(x-mu)/sd*.5,np.tanh((x-mu)/sd@W+b)])
old_path=Path(__file__).resolve().parents[1]/'assets_red'/'prepared'/'clips_neha_lp'/'hg_lip.json'
old=json.loads(old_path.read_text(encoding='utf-8'))
def old_pred(x):
    z=(x-np.asarray(old['mu']))/np.asarray(old['sd'])
    p=z*.5@np.asarray(old['lin'])+np.tanh(z@np.asarray(old['w1'])+np.asarray(old['b1']))@np.asarray(old['w2'])+np.asarray(old['b2'])
    mean=np.asarray(old['mean']); return np.clip(mean+(p-mean)*np.asarray(old['gain']),0,1)
r=[];S=[];M=[];old_pair=[];oof=[]
for n in NM:
    x=feat(n); mu,sd,w,c=go([m for m in NM if m!=n]); P=F(x,mu,sd)@w+c; y=tgt(n,LA); sp=x[:,NB]>-2; oof.append((P,y,sp)); old_p=old_pred(x); old_corr=[np.corrcoef(old_p[sp,i],y[sp,i])[0,1] for i in (0,1)]
    if n in PAIR_NAMES: old_pair.append(old_corr)
    S.append(y[sp].std(0)/P[sp].std(0)); M.append(y[sp].mean(0))
g=np.mean(S,0)*.92; mean=np.mean(M,0)
pair_candidate=[]
for n,(P,y,sp) in zip(NM,oof):
    P=np.clip(mean+(P-mean)*g,0,1); r.append([np.corrcoef(P[sp,i],y[sp,i])[0,1] for i in (0,1)])
    if n in PAIR_NAMES: pair_candidate.append(r[-1])
print('unseen paired takes: current in-speech',np.mean(old_pair,0).round(2),'candidate leave-one-take-out',np.mean(pair_candidate,0).round(2),'gain',g.round(2),'mean',mean.round(2))
mu,sd,w,c=go(NM); d=len(mu); out=os.environ.get('HG_LIP_OUTPUT','t/hg_lip_candidate.json'); json.dump(dict(edges=rd(edges),ctx=CT,mu=rd(mu),sd=rd(sd),w1=rd(W),b1=rd(b),w2=rd(w[d:]),lin=rd(w[:d]*.5),b2=rd(c),gain=rd(g),mean=rd(np.mean(M,0)),H=rd(H)),open(out,'w'),separators=(',',':'))
P=F(feat('k_price'),mu,sd)@w+c; np.save('t/test_pred_paired.npy',P); np.save('t/test_real_paired.npy',LB['k_price'])
