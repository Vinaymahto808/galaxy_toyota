import lipnet as L, numpy as np, torch, json
from lipnet import *
def dq(n):                                                         # the calm renders share the audio of the k_ takes
    src={'q_talk1':'k_explain2','q_talk2':'k_place','q_talk3':'k_book','q_sorry':'k_sorry','q_happy':'k_happy'}
    import os
    if n in src:
        a=np.load(f't/lab_{n}.npy'); b=np.load(f't/lab_{src[n]}.npy'); k=min(len(a),len(b)); print(n,'two renders agree: open',np.corrcoef(a[:k,0],b[:k,0])[0,1].round(2),'round',np.corrcoef(a[:k,1],b[:k,1])[0,1].round(2)); return src[n],(a[:k]+b[:k])/2
    return n,None
LA=.04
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
D=[data2(n,LA) for n in NM]; r=[]; PS=[]; YS=[]
Y=np.concatenate([d[1] for d in D]); sp=np.concatenate([d[0][:,NB] for d in D])>-2.6; g=np.array([1.5,1.5])
torch.manual_seed(0); net,mu,sd=fit(D,110); a,b=net[1],net[4]; f=lambda x:np.round(np.asarray(x,float),4).tolist()
json.dump({'edges':f(edges),'ctx':CT,'mu':f(mu),'sd':f(sd),'w1':f(a.weight.detach().numpy().T),'b1':f(a.bias.detach().numpy()),'w2':f(b.weight.detach().numpy().T),'b2':f(b.bias.detach().numpy()),'gain':f(g),'mean':f(Y[sp].mean(0))},open(r'..\assets_red\prepared\clips_neha_lp\hg_lip.json','w'),separators=(',',':')); np.save('t/test_pred.npy',pred((net,mu,sd),D[3][0]))
