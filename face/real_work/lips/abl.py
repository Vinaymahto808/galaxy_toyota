import net as NT,sys,time
from net import *
Yp={n:phys(n) for n in TALK}; hm=[n for n in TALK if n not in HELD]; al=np.concatenate([Yp[n] for n in hm]); mu,sd=al.mean(0),al.std(0); la=.12
Y=np.concatenate([at((Yp[n]-mu)/sd*np.r_[np.ones(9),0]+np.r_[np.zeros(9),1]*Yp[n],n,la) for n in hm])
def ev(tag,f,ff):
    r=[]
    for n in HELD:
        p=f(ff(n)); y=at(Yp[n],n,la); s=(np.arange(len(p))>25)&(feats(n)[:,NB]>-2.6); r.append([np.corrcoef(p[s,i],y[s,i])[0,1] for i in range(10)]+[p[s,0].std()*sd[0]/y[s,0].std()])
    print(tag,np.mean(r,0).round(2),round(time.time()-T),'s',flush=True)
X=np.concatenate([feats(n) for n in hm]); A0=NT.aug
for tag,kw,a in (('base ep18',dict(ep=18),1),('ep40',dict(ep=40),1),('noaug',dict(ep=18),0),('big',dict(ep=30,h=(256,96)),1),('big noreg',dict(ep=30,h=(256,96),lam=1e-3),1)):
    T=time.time(); NT.aug=A0 if a else (lambda x,g:x); m=fit(X,Y,1,**kw); ev(tag,lambda x:pred(m,x),feats)
# conv net over a longer context, whole sequences
T=time.time(); C=NB+1
class CN(torch.nn.Module):
    def __init__(s,w=64):
        super().__init__(); c=lambda a,b,d:torch.nn.Sequential(torch.nn.Conv1d(a,b,3,dilation=d),torch.nn.GELU(),torch.nn.Dropout(.2)); s.f=torch.nn.ModuleList([c(C,w,1),c(w,w,2),c(w,w,4),c(w,w,4)]); s.o=torch.nn.Conv1d(w,10,1)
    def forward(s,x):
        x=torch.nn.functional.pad(x,(22,0),mode='replicate'); x=s.f[0](x)
        for l in s.f[1:]: y=l(x); x=y+x[...,x.shape[-1]-y.shape[-1]:]
        return s.o(x)
fs={n:feats(n)[:,:C] for n in TALK}; fm=np.concatenate([fs[n] for n in hm]); mm,ss=fm.mean(0),fm.std(0)+.1; torch.manual_seed(0); net=CN(); o=torch.optim.AdamW(net.parameters(),2e-3,weight_decay=.05); g=torch.Generator().manual_seed(0); ys={n:at((Yp[n]-mu)/sd*np.r_[np.ones(9),0]+np.r_[np.zeros(9),1]*Yp[n],n,la) for n in hm}; t=torch.linspace(-1,1,NB); rng=np.random.default_rng(0); ST=2500; S=torch.optim.lr_scheduler.OneCycleLR(o,4e-3,total_steps=ST)
for st in range(ST):
    xb=[];yb=[]
    for _ in range(16): n=hm[rng.integers(len(hm))]; i=rng.integers(0,len(fs[n])-100); xb.append((fs[n][i:i+100]-mm)/ss); yb.append(ys[n][i:i+100])
    x=torch.tensor(np.array(xb),dtype=torch.float32); y=torch.tensor(np.array(yb)); x[...,:NB]+=torch.randn(16,1,1)*.3*t+torch.randn(16,1,NB)*.08; x+=torch.randn(x.shape)*.1
    q=net(x.transpose(1,2)).transpose(1,2)[:,22:]; y=y[:,22:]; l=torch.nn.functional.smooth_l1_loss(q[...,:9],y[...,:9],beta=.7)+.35*torch.nn.functional.binary_cross_entropy_with_logits(q[...,9:],y[...,9:]); o.zero_grad(); l.backward(); o.step(); S.step()
net.eval(); ev('tcn',lambda x:net(torch.tensor(((x-mm)/ss).T[None],dtype=torch.float32)).detach()[0].T.numpy(),lambda n:fs[n])
