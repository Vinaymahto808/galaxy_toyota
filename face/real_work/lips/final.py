"""one net, five heads: the mouth as it is LEAD seconds before the newest sample heard. python final.py eval|ship"""
from tcn import *
import sys,pickle,time
LEADS=[0.,.04,.08,.12,.16]; NL=len(LEADS)
def tg(B,n): return np.hstack([at(code(B,n),n,l) for l in LEADS]+[at(phys(n)[:,9:],n,l) for l in LEADS])
def split(p): d=(p.shape[1]-NL)//NL; return [(p[:,k*d:(k+1)*d],p[:,NL*d+k]) for k in range(NL)]
if __name__=='__main__':
    B=code_basis(); ship=sys.argv[1]=='ship'; tr=[n for n in TALK if ship or n not in HELD]; t=time.time(); Y={n:tg(B,n) for n in tr}; m=train(tr,Y,NL,int(sys.argv[2]) if len(sys.argv)>2 else 3500,w=96)
    R={n:run(m,fs(n)) for n in (HELD if not ship else TALK)}
    if not ship:
        for k,la in enumerate(LEADS):
            r=[]
            for n in HELD: p,c=split(R[n])[k]; y=at(code(B,n),n,la); yc=at(phys(n)[:,9:],n,la)[:,0]; s=(np.arange(len(p))>25)&(feats(n)[:,NB]>-2.6); r.append([np.corrcoef(p[s,i],y[s,i])[0,1] for i in IDX]+[np.corrcoef(c[s],yc[s])[0,1]]+[p[s,i].std()/y[s,i].std() for i in IDX])
            print('lead',la,np.mean(r,0).round(2),flush=True)
    pickle.dump(dict(sd={k:v.numpy() for k,v in m[0].state_dict().items()},dil=m[0].dil,mm=m[1],ss=m[2],mu=B['mu'],sd0=B['sd']),open(CA/('m_'+sys.argv[1]+'.pkl'),'wb')); np.savez(CA/('p_'+sys.argv[1]+'.npz'),**R); print('done',round(time.time()-t),'s')
