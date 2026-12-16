"""Voice -> her own HeyGen lip motion. Features exactly as split_hg.js computes them live; leave-one-take-out check; -> hg_lip.json"""
import numpy as np,subprocess,json,sys,torch
from pathlib import Path
from stream import FF
torch.set_num_threads(2); torch.manual_seed(0); SR=48000; N=1024; HOP=960; NB=18; edges=700*(10**(np.linspace(2595*np.log10(1+90/700),2595*np.log10(1+7500/700),NB+2)/2595)-1)
FACE_DIR=Path(__file__).resolve().parents[1]
AUD_DIR=FACE_DIR/'heygen_clips'/'aud'
fr=np.arange(N//2+1)*SR/N; FB=np.array([np.clip(np.minimum((fr-a)/(b-a),(c-fr)/(c-b)),0,None) for a,b,c in zip(edges,edges[1:],edges[2:])]); FB/=FB.sum(1,keepdims=True)+1e-9; win=np.hanning(N)
def feats(x):
    x=np.concatenate([np.zeros(N),x]); E=[];pk=-5.; n=(len(x)-N)//HOP
    for i in range(n):
        s=np.abs(np.fft.rfft(x[(i+1)*HOP+N-N-0:(i+1)*HOP+N][:N]*win))**2/N; b=np.log10(FB@s+1e-9); e=np.log10(s.mean()+1e-9); pk=max(e,pk-.004); pk=max(pk,-4.5); E.append(np.concatenate([np.clip(b-pk,-5,1.5),[np.clip(e-pk,-5,.5)]]))
    return np.array(E,np.float32)                                  # row i: window ENDING at (i+1)*20 ms
CT=[0,1,2,3,4,6,8,11]                                              # hops back
PAIR_NAMES=sorted(p.stem[2:] for p in (FACE_DIR/'heygen_clips'/'final').glob('n_a*.webm')
                  if (AUD_DIR/(p.stem[2:]+'.mp3')).is_file()
                  and (FACE_DIR/'assets_red'/'prepared'/'clips_neha_lp'/('hg_hd_'+p.stem[2:]+'.webm')).is_file())
NM=['greet']+['k_'+x for x in 'explain1 explain2 price book sorry happy ask place'.split()]+PAIR_NAMES
def data(n,la):
    if n=='greet': a='greet4'
    elif n.startswith('a') and n[1:].isdigit(): a=n
    else: a='kp_'+n[2:]
    x=np.frombuffer(subprocess.run([FF,'-v','error','-i',str(AUD_DIR/(a+'.mp3')),'-ac','1','-ar',str(SR),'-f','f32le','-'],capture_output=True,check=True).stdout,np.float32)
    f=feats(x); L=np.load(f't/lab_{n}.npy'); t=(np.arange(len(f))+1)*.02; y=np.stack([np.interp(t-la,(np.arange(len(L))+.5)/25,L[:,k]) for k in (0,1)],1); F=np.hstack([f[np.maximum(0,np.arange(len(f))-c)] for c in CT]); return F,y.astype(np.float32)
def fit(tr,ep=220,h=24):
    X=np.concatenate([a for a,_ in tr]); Y=np.concatenate([b for _,b in tr]); mu,sd=X.mean(0),X.std(0)+.1; X=torch.tensor((X-mu)/sd); Y=torch.tensor(Y); net=torch.nn.Sequential(torch.nn.Dropout(.1),torch.nn.Linear(X.shape[1],h),torch.nn.Tanh(),torch.nn.Dropout(.25),torch.nn.Linear(h,2)); o=torch.optim.AdamW(net.parameters(),2e-3,weight_decay=.08)
    for e in range(ep):
        p=torch.randperm(len(X))
        for i in range(0,len(X),128):
            j=p[i:i+128]; q=net(X[j]+.15*torch.randn(len(j),X.shape[1])); l=((q-Y[j])**2*torch.tensor([1.,.6])).mean(); o.zero_grad(); l.backward(); o.step()
    net.eval(); return net,mu,sd
def pred(m,F): return m[0](torch.tensor((F-m[1])/m[2],dtype=torch.float32)).detach().numpy()
if __name__=='__main__':
    for la in (-.02,.04,.08,.12):
        D=[data(n,la) for n in NM]; r=[]
        for k in range(0,9,2):
            m=fit([d for i,d in enumerate(D) if i!=k],90); p=pred(m,D[k][0]); r.append([np.corrcoef(p[:,j],D[k][1][:,j])[0,1] for j in (0,1)]+[p[:,0].std()/D[k][1][:,0].std()])
        print('lips behind the analysed sound by',la,'s: corr open/round, range',np.mean(r,0).round(2),flush=True)
