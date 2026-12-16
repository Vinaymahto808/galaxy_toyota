from final import *
from dec import *
import pickle,itertools,sys
B=code_basis(); pk=np.load(CA/'pick.npz'); D=pk['code'].astype(np.float32); Ph=pk['phys']; closed=(Ph[:,9]>0)*1.; o=np.argsort(((D-code(B,'idle')[0])**2).sum(1)); print('rest cell',o[:3])
D0=o[0]; perm=np.r_[D0,np.delete(np.arange(len(D)),D0)]; D=D[perm];Ph=Ph[perm];closed=closed[perm]
def met(shown,n,t):
    """shown phys rows at times t vs filmed frames"""
    y=phys(n); ty=(np.arange(len(y))+.5)/25; i=np.clip(np.searchsorted(t,ty,side='right')-1,0,len(t)-1); S=shown[i]; g=slice(12,len(y)-6); S=S[g]; y=y[g]
    lags=np.arange(-6,7); c=[[np.corrcoef(np.interp(np.arange(len(y))+l/2,np.arange(len(y)),S[:,k]),y[:,k])[0,1] for l in lags] for k in (0,)]; b=lags[int(np.argmax(c[0]))]*20
    v=lambda a:np.abs(np.diff(a)); cl=y[:,9]>0; runs=[j for j in range(1,len(cl)) if cl[j] and not cl[j-1]]; hit=np.mean([(S[max(0,j-1):j+3,0]<2.5).any() for j in runs]) if runs else np.nan; sr=S[:,0]<2.5; srun=[j for j in range(1,len(sr)) if sr[j] and not sr[j-1]]; prec=np.mean([(y[max(0,j-2):j+3,0]<3).any() for j in srun]) if srun else np.nan
    rev=lambda a:np.mean(np.diff(np.sign(np.diff(a)))!=0)
    return [np.corrcoef(S[:,k],y[:,k])[0,1] for k in (0,1,5,6)]+[S[:,k].std()/y[:,k].std() for k in (0,1,5,6)]+[np.percentile(S[:,0],95)/np.percentile(y[:,0],95),np.mean(v(S[:,0]))/np.mean(v(y[:,0])),hit,prec,b]
NAM='gap width teeth chin | sd gap width teeth chin | p95gap speed closures precision lag_ms'
def cal(R,names):
    Z=[];T=[]
    for n in names:
        s=feats(n)[:,NB]>-2.6
        z=[split(R[n])[k][0][s] for k in range(NL)]; y=[at(code(B,n),n,la)[s] for la in LEADS]; Z.append(z);T.append(y)
    return [(np.concatenate([a[k] for a in T]).mean(0),np.clip(np.concatenate([a[k] for a in T]).std(0)/np.concatenate([a[k] for a in Z]).std(0),.8,1.7)) for k in range(NL)]
R=dict(np.load(CA/'p_eval.npz')); CAL=cal(R,HELD)
if __name__=='__main__':
    print('gain lead .12',CAL[2][1].round(2))
    def go(k,prm):
        r=[]
        for n in HELD:
            z,c=split(R[n])[k]; m,g=CAL[k]; q=decode(z,c,D,closed,m,g,prm,sil=feats(n)[:,NB]); t=(np.arange(len(z))+1)*.02-LEADS[k]*(1 if k else 0); r.append(met(Ph[q],n,t))
        return np.nanmean(r,0).round(2)
    print(NAM)
    old=[]
    for n in HELD:
        d=np.load(CA/f'old_{n}.npz'); ow=np.array([79,80,84,86,87,88,90]); gap=d['shown']*30; s=np.zeros((len(gap),10)); s[:,0]=gap; s[:,1]=80*(1-.25*d['cell'][:,1]/6); s[:,5]=np.where(gap>5,np.minimum(gap/17,1)*6,0)+np.random.rand(len(gap))*1e-6; s[:,6]=460+np.random.rand(len(gap))*1e-6; old.append(met(s,n,d['t']))
    print('OLD live',np.nanmean(old,0).round(2))
    for g,ine,sw,hold in ((1.,.3,.5,.04),(1.1,.3,.5,.04),(1.1,.15,.5,.04),(1.1,.1,.2,.04),(1.15,.2,1.,.04),(1.1,.05,0,.02)): print(g,ine,sw,hold,go(2,dict(P,gain=g,ine=ine,sw=sw,hold=hold)))
    for k in (0,1,3): print('lead',LEADS[k],go(k,dict(P,gain=1.1,ine=.15,sw=.5)))
