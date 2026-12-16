"""Causal dilated conv net, voice -> shape code. lead = seconds of sound heard beyond the lips' own moment."""
from net import *
from pick import code_basis,code
C=NB+1; nn=torch.nn; F_=torch.nn.functional
class CN(nn.Module):
    def __init__(s,no,w=80,dil=(1,2,4,4,8),p=.2):
        super().__init__(); s.dil=dil; s.f=nn.ModuleList([nn.Conv1d(C if i==0 else w,w,3,dilation=d) for i,d in enumerate(dil)]); s.o=nn.Conv1d(w,no,1); s.p=p; s.pad=2*sum(dil)
    def forward(s,x):                                      # x (B,C,T) already padded by s.pad in front
        x=F_.dropout(F_.relu(s.f[0](x)),s.p,s.training)
        for l in s.f[1:]: y=F_.dropout(F_.relu(l(x)),s.p,s.training); x=y+x[...,x.shape[-1]-y.shape[-1]:]
        return s.o(x)
fs=lambda n:feats(n)[:,:C]
def train(tr,Y,nc,steps=2500,seed=0,w=80,log=None,L=110,augm=1.):
    """Y[n]: (hops,dims) targets, last nc = 0/1"""
    X=np.concatenate([fs(n) for n in tr]); mm,ss=X.mean(0),X.std(0)+.1; torch.manual_seed(seed); rng=np.random.default_rng(seed); no=Y[tr[0]].shape[1]; nr=no-nc; net=CN(no,w); o=torch.optim.AdamW(net.parameters(),2e-3,weight_decay=.05); S=torch.optim.lr_scheduler.OneCycleLR(o,4e-3,total_steps=steps); t=torch.linspace(-1,1,NB); pb=np.array([len(fs(n)) for n in tr],float); pb/=pb.sum(); wt=torch.tensor(np.r_[WT,[]][:nr],dtype=torch.float32) if WT is not None else 1
    for st in range(steps):
        xb=[];yb=[]
        for _ in range(16): n=tr[rng.choice(len(tr),p=pb)]; f=fs(n); i=rng.integers(0,len(f)-L-2); xb.append(f[i:i+L]); yb.append(Y[n][i:i+L])
        x=np.array(xb); k=rng.integers(-1,2,16)
        for b in range(16):
            if k[b]==1: x[b,:,1:NB]=x[b,:,:NB-1].copy()
            if k[b]==-1: x[b,:,:NB-1]=x[b,:,1:NB].copy()
            if rng.random()<.4: fl=rng.uniform(-5,-1.8); x[b]=np.log10(10**x[b]+10**(fl+rng.uniform(-.4,.4)*np.linspace(-1,1,C,dtype=np.float32)))   # a hiss under the voice
        x=torch.tensor((x-mm)/ss,dtype=torch.float32); y=torch.tensor(np.array(yb)); x[...,:NB]+=augm*(torch.randn(16,1,1)*.3*t+torch.randn(16,1,1)*.2*(t*t-.4)+torch.randn(16,1,NB)*.08); x+=torch.randn(x.shape)*.1
        q=net(x.transpose(1,2)).transpose(1,2); y=y[:,net.pad:]; l=(F_.smooth_l1_loss(q[...,:nr],y[...,:nr],beta=.5,reduction='none')*wt).mean()
        l=l+.5*F_.l1_loss(q[:,2:,:nr]-q[:,:-2,:nr],y[:,2:,:nr]-y[:,:-2,:nr])                       # move as fast as she does
        if nc: l=l+.25*F_.binary_cross_entropy_with_logits(q[...,nr:],y[...,nr:])
        o.zero_grad(); l.backward(); nn.utils.clip_grad_norm_(net.parameters(),1.); o.step(); S.step()
    net.eval(); return net,mm.astype(np.float32),ss.astype(np.float32)
WT=None
def run(m,f):
    net,mm,ss=m; x=np.vstack([np.repeat(((f[:1]-mm)/ss),net.pad,0),(f-mm)/ss]).astype(np.float32)
    with torch.no_grad(): return net(torch.tensor(x.T[None]))[0].T.numpy()
def targets(B,n,la): return np.hstack([at(code(B,n),n,la),at(phys(n)[:,9:],n,la)])
IDX=[0,1,5,6]                                              # gap,width,teeth,chin inside the code (phys first)
def ev(m,B,la,names=HELD):
    r=[]
    for n in names:
        p=run(m,fs(n)); y=targets(B,n,la); s=(np.arange(len(p))>25)&(feats(n)[:,NB]>-2.6); r.append([np.corrcoef(p[s,i],y[s,i])[0,1] for i in IDX+[-1]]+[(p[s,i].std()/y[s,i].std()) for i in IDX])
    return np.mean(r,0).round(2)
if __name__=='__main__':
    import time,sys; B=code_basis(); hm=[n for n in TALK if n not in HELD]
    for la in (0,.04,.08,.12,.16,.2):
        t=time.time(); Y={n:targets(B,n,la) for n in hm}; m=train(hm,Y,1,1800); print('lead',la,'corr gap/width/teeth/chin/closed, range',ev(m,B,la),round(time.time()-t),'s',flush=True)
