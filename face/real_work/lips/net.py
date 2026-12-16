"""Voice -> her real mouth shape. Features at a fixed 20 ms hop (1024-sample window at 48 kHz), context CTX hops, small MLP.  la = how much sound ahead of the lips the net has heard (s)."""
import numpy as np,torch,sys
from oldsim import aud,CA,SR,HELD
from extract import NAMES
torch.set_num_threads(3)
N=1024; HOP=960; NB=24; CTX=16; mel=lambda f:2595*np.log10(1+f/700); imel=lambda m:700*(10**(m/2595)-1)
EDG=imel(np.linspace(mel(80),mel(7600),NB+2)); fr=np.arange(N//2+1)*SR/N; WIN=.5-.5*np.cos(2*np.pi*np.arange(N)/(N-1))
FB=np.array([np.clip(np.minimum((fr-a)/(b-a),(c-fr)/(c-b)),0,None) for a,b,c in zip(EDG,EDG[1:],EDG[2:])]); FB/=FB.sum(1,keepdims=True)
def logmel(x):
    x=np.concatenate([np.zeros(N-HOP),x]); n=(len(x)-N)//HOP+1; W=np.lib.stride_tricks.sliding_window_view(x,N)[::HOP][:n]*WIN; P=np.abs(np.fft.rfft(W))**2/N
    return np.log10(P@FB.T+1e-9),np.log10(P.mean(1)+1e-9)                          # row i: window ending at (i+1)*20 ms
def norm(b,e,pk=-4.5):
    o=np.empty((len(e),NB+1),np.float32)
    for i in range(len(e)): pk=max(e[i],pk-.004,-4.5); o[i,:NB]=np.clip(b[i]-pk,-5,1.5); o[i,NB]=np.clip(e[i]-pk,-5,.5)
    return o
def stack(f): return np.hstack([f[np.maximum(0,np.arange(len(f))-c)] for c in range(CTX)])
TALK=[n for n in NAMES if n!='idle']; TWIN={'q_talk1':'k_explain2','q_talk2':'k_place','q_talk3':'k_book','q_sorry':'k_sorry','q_happy':'k_happy'}
PH=['gap','width','outer','top','bottom','teeth','chin','corner','iw','closed']
def phys(n):
    m=np.load(CA/f'm_{n}.npy'); m=np.where(np.isnan(m),np.nanmedian(m,0),m); gap=m[:,7]-m[:,6]; return np.stack([gap,m[:,3]-m[:,2],m[:,5]-m[:,4],m[:,4],m[:,5],np.minimum(m[:,10]/1.5625,1200)/100,m[:,13],m[:,14],m[:,12],(gap<1.5)*1.],1).astype(np.float32)
class Net(torch.nn.Module):
    def __init__(s,ni,no,h=(96,64)):
        super().__init__(); s.f=torch.nn.Sequential(torch.nn.Dropout(.1),torch.nn.Linear(ni,h[0]),torch.nn.Tanh(),torch.nn.Dropout(.25),torch.nn.Linear(h[0],h[1]),torch.nn.Tanh(),torch.nn.Dropout(.15),torch.nn.Linear(h[1],no))
    def forward(s,x): return s.f(x)
def aug(x,g):
    B=len(x); f=x.view(B,CTX,NB+1).clone(); t=torch.linspace(-1,1,NB)
    f[...,:NB]+=(torch.randn(B,1,1,generator=g)*.25*t)+(torch.randn(B,1,1,generator=g)*.2*(t*t-.4))+torch.randn(B,1,NB,generator=g)*.07   # another voice / line / microphone tone
    k=torch.randint(-1,2,(B,),generator=g); s=f.clone(); s[k==1,:,1:NB]=f[k==1][:,:,:NB-1]; s[k==-1,:,:NB-1]=f[k==-1][:,:,1:NB]; f=s                # a little higher / lower voice
    return (f+torch.randn(f.shape,generator=g)*.08).view(B,-1)
def fit(X,Y,nc,ep=30,seed=0,h=(96,64),lam=3e-2):
    """Y: standardised regression dims, last nc columns = logits (0/1 targets)"""
    torch.manual_seed(seed); g=torch.Generator().manual_seed(seed); mu,sd=X.mean(0),X.std(0)+.1; T=lambda a:torch.tensor((a-mu)/sd,dtype=torch.float32); XX=torch.tensor(X); YY=torch.tensor(Y); tm,ts=torch.tensor(mu),torch.tensor(sd); net=Net(X.shape[1],Y.shape[1],h); o=torch.optim.AdamW(net.parameters(),1.5e-3,weight_decay=lam); S=torch.optim.lr_scheduler.OneCycleLR(o,4e-3,total_steps=ep*(len(X)//256+1)); nr=Y.shape[1]-nc
    for _ in range(ep):
        p=torch.randperm(len(X),generator=g)
        for i in range(0,len(X),256):
            j=p[i:i+256]; q=net((aug(XX[j],g)-tm)/ts); l=torch.nn.functional.smooth_l1_loss(q[:,:nr],YY[j,:nr],beta=.7)
            if nc: l=l+.35*torch.nn.functional.binary_cross_entropy_with_logits(q[:,nr:],YY[j,nr:])
            o.zero_grad(); l.backward(); o.step(); S.step()
    net.eval(); return net,mu,sd
def pred(m,X):
    with torch.no_grad(): return m[0](torch.tensor((X-m[1])/m[2],dtype=torch.float32)).numpy()
AU={}
def feats(n):
    if n not in AU: AU[n]=stack(norm(*logmel(aud(n))))
    return AU[n]
def at(y,n,la): t=(np.arange(len(feats(n)))+1)*.02-la; return np.stack([np.interp(t,(np.arange(len(y))+.5)/25,y[:,k]) for k in range(y.shape[1])],1).astype(np.float32)
