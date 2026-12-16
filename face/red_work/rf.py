"""fast check: aperture target, random-feature ridge, leave-one-take-out, in-speech correlation"""
import numpy as np; from apert import A; import lipnet as L; from lipnet import *
H=np.maximum.accumulate(A[...,1],1); H=(H-35)/30; np.save('t/H.npy',H)
SRC={'k_explain2':'q_talk1','k_place':'q_talk2','k_book':'q_talk3','k_sorry':'q_sorry','k_happy':'q_happy'}
def lab(n):
    l=np.load(f't/lab_{n}.npy'); k=np.round(l[:,1]*3).astype(int); j=np.round(l[:,0]*28).astype(int); return np.stack([H[k,j],l[:,1]],1)
LB={}
for n in NM:
    a=lab(n)
    if n in SRC: b=lab(SRC[n]); m=min(len(a),len(b)); print(n,'renders agree',[np.corrcoef(a[:m,i],b[:m,i])[0,1].round(2) for i in (0,1)]); a=(a[:m]+b[:m])/2
    w=np.array([.2,.6,.2]); LB[n]=np.stack([np.convolve(np.pad(a[:,i],1,'edge'),w,'valid') for i in (0,1)],1)
AU={}
def feat(n):
    if n not in AU: F,_=L.data(n,0); AU[n]=F
    return AU[n]
def tgt(n,la): F=feat(n); t=(np.arange(len(F))+1)*.02; return np.stack([np.interp(t-la,(np.arange(len(LB[n]))+.5)/25,LB[n][:,k]) for k in (0,1)],1)
def ridge(X,Y,lam): m=X.mean(0); return np.linalg.solve((X-m).T@(X-m)+lam*np.eye(X.shape[1]),(X-m).T@(Y-Y.mean(0))),m,Y.mean(0)
if __name__=='__main__':
    rng=np.random.default_rng(0)
    for la in (.04,.08):
        for nh,lam in ((0,300),(400,60),(400,300)):
            r=[];S=[]
            for k,n in enumerate(NM):
                tr=[m for m in NM if m!=n]; X=np.concatenate([feat(m) for m in tr]); Y=np.concatenate([tgt(m,la) for m in tr]); mu,sd=X.mean(0),X.std(0)+.1; W=rng.normal(size=(X.shape[1],max(nh,1)))*.6/np.sqrt(X.shape[1]); b=rng.uniform(-1,1,max(nh,1)); f=lambda x:((x-mu)/sd if nh==0 else np.hstack([(x-mu)/sd*.5,np.tanh((x-mu)/sd@W*2+b)]))
                w,m0,y0=ridge(f(X),Y,lam*3); P=(f(feat(n))-m0)@w+y0; y=tgt(n,la); sp=feat(n)[:,NB]>-2; r.append([np.corrcoef(P[sp,i],y[sp,i])[0,1] for i in (0,1)]); S.append(y[sp].std(0)/P[sp].std(0))
            print('la',la,'hidden',nh,'lam',lam,'in-speech corr',np.mean(r,0).round(2),'std ratio',np.mean(S,0).round(2),flush=True)
