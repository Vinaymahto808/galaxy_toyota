import lipnet as L, numpy as np, torch, json
from lipnet import *
def dq(n):                                                         # the calm renders share the audio of the k_ takes
    src={'q_talk1':'k_explain2','q_talk2':'k_place','q_talk3':'k_book','q_sorry':'k_sorry','q_happy':'k_happy'}
    import os
    if n in src:
        a=np.load(f't/lab_{n}.npy'); b=np.load(f't/lab_{src[n]}.npy'); k=min(len(a),len(b)); print(n,'two renders agree: open',np.corrcoef(a[:k,0],b[:k,0])[0,1].round(2),'round',np.corrcoef(a[:k,1],b[:k,1])[0,1].round(2)); return src[n],(a[:k]+b[:k])/2
    return n,None
over={}
for q in ('q_talk1','q_talk2','q_talk3','q_sorry','q_happy'):
    s,l=dq(q); over[s]=l
ld=np.load
def data2(n,la):
    if n in over:
        np.save('t/lab_tmpx.npy',over[n]); o=np.load; L.np.load=lambda p,*a,**k:(over[n] if str(p).endswith(f'lab_{n}.npy') else o(p,*a,**k))
        try: return L.data(n,la)
        finally: L.np.load=o
    return L.data(n,la)
D=[data2(n,.08) for n in NM]; r=[]; PS=[]; YS=[]
for k in range(9):
    P=0
    for s in (0,1): torch.manual_seed(s); P=P+pred(fit([d for i,d in enumerate(D) if i!=k],110),D[k][0])/2
    PS.append(P); YS.append(D[k][1]); r.append([np.corrcoef(P[:,j],D[k][1][:,j])[0,1] for j in (0,1)])
print('held-out corr',np.round(r,2).tolist(),'mean',np.mean(r,0).round(2)); P=np.concatenate(PS); Y=np.concatenate(YS); sp=np.concatenate([d[0][:,NB] for d in D])>-2.6
g=np.minimum(1.6,Y[sp].std(0)/P[sp].std(0))*.92; print('gain',g.round(2),'speech mean',Y[sp].mean(0).round(2))
torch.manual_seed(0); net,mu,sd=fit(D,110); a,b=net[1],net[4]; f=lambda x:np.round(np.asarray(x,float),4).tolist()
json.dump({'edges':f(edges),'ctx':CT,'mu':f(mu),'sd':f(sd),'w1':f(a.weight.detach().numpy().T),'b1':f(a.bias.detach().numpy()),'w2':f(b.weight.detach().numpy().T),'b2':f(b.bias.detach().numpy()),'gain':f(g),'mean':f(Y[sp].mean(0))},open(r'..\assets_red\prepared\clips_neha_lp\hg_lip.json','w'),separators=(',',':')); np.save('t/test_pred.npy',pred((net,mu,sd),D[2][0]))
