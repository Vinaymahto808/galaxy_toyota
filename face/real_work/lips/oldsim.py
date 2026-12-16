"""Today's page pipeline in Python: split_hg.js hear() + lip() + col() + 5 columns a frame, at 60 fps, from the same audio."""
import json,subprocess,numpy as np
from pathlib import Path
HERE=Path(__file__).parent; FACE=Path(r'D:\galaxy_toyota_bot\face'); RW=FACE/'red_work'; CA=HERE/'cache'; AUD=FACE/'heygen_clips/aud'; SR=48000
M0={k:np.array(v) if isinstance(v,list) else v for k,v in json.load(open(FACE/'assets_red/prepared/clips_neha_lp/hg_lip.json')).items()}
HELD=['a5','a12','a21','a29']
def aud(n,sr=SR):
    a='greet4' if n=='greet' else n if n[0]=='a' else 'kp_'+{'q_talk1':'explain2','q_talk2':'place','q_talk3':'book','q_sorry':'sorry','q_happy':'happy'}.get(n,n[2:])
    p=CA/f'a_{a}.npy'
    if not p.exists(): np.save(p,np.frombuffer(subprocess.run(['ffmpeg','-v','error','-i',str(AUD/(a+'.mp3')),'-ac','1','-ar',str(SR),'-f','f32le','-'],capture_output=True,check=True).stdout,np.float32))
    return np.load(p)
N=1024; fr=np.arange(N//2+1)*SR/N; win=.5-.5*np.cos(2*np.pi*np.arange(N)/(N-1)); e=M0['edges']
FB=np.array([np.clip(np.minimum((fr-a)/(b-a),(c-fr)/(c-b)),0,None) for a,b,c in zip(e,e[1:],e[2:])]); FB/=FB.sum(1,keepdims=True)
def run(x,m=M0,fps=60,dur=None):
    """-> dict of per display frame arrays: net target o,w ; after spring ; grid column, row"""
    x=np.concatenate([np.zeros(N),x]); n=int((len(x)-N)/SR*fps); dt=1/fps; pk=-5.; h=[]; tt=[]; o=w=vo=vw=0.; c=0; quiet=0; R=[]
    H=m['H'][0]
    sp=lambda x,v,t,wn:((t+((x-t)+(v+wn*(x-t))*dt)*np.exp(-wn*dt)),(v-wn*(v+wn*(x-t))*dt)*np.exp(-wn*dt))
    for i in range(n):
        t=i/fps; k=int(t*SR); s=np.abs(np.fft.rfft(x[k:k+N]*win))**2/N; ee=np.log10(s.mean()+1e-9); pk=max(ee,pk-.004*(dt*1000/20),-4.5)
        f=np.concatenate([np.clip(np.log10(FB@s+1e-9)-pk,-5,1.5),[np.clip(ee-pk,-5,.5)]]); h.append(f); tt.append(t)
        X=[]
        for cc in m['ctx']:
            T=t-cc*.02; j=len(h)-1
            while j>0 and tt[j]>T+.008: j-=1
            X.append(h[j])
        v=(np.concatenate(X)-m['mu'])/m['sd']; p=m['b2']+v@m['lin']+np.tanh(m['b1']+v@m['w1'])@m['w2']
        quiet=quiet+dt*1000 if f[-1]<-2.6 else 0; shut=np.clip((quiet-280)/220,0,1)
        q=np.clip(m['mean']+(p-m['mean'])*m['gain'],0,1); to,tw=q[0]*(1-shut),q[1]*(1-.7*shut)
        o,vo=sp(o,vo,to,42); w,vw=sp(w,vw,tw,36); oo=np.clip(o,0,1)*.94; j=int(np.abs(H-oo).argmin()); c=int(round(c+np.clip(j-c,-5,5))); r=int(round(np.clip(w,0,1)*6)); R.append((to,tw,np.clip(o,0,1),np.clip(w,0,1),c,r,H[c],f[-1]))
    R=np.array(R); return dict(t=np.array(tt),net=R[:,:2],spr=R[:,2:4],cell=R[:,4:6].astype(int),shown=R[:,6],e=R[:,7])
def oldlab(n):
    H=M0['H']; l=np.load(RW/f't/lab_{n}.npy'); k=np.round(l[:,1]*3).astype(int); j=np.round(l[:,0]*28).astype(int); return np.stack([H[k,j],l[:,1]],1)
def cmp(p,y,t,lags=np.arange(-.2,.21,.01)):
    """p at times t (s), y at 25 fps -> corr at 0, best corr + lag (+ = p late), std ratio, speed ratio"""
    ty=(np.arange(len(y))+.5)/25; P=np.interp(ty,t,p); g=slice(5,len(y)-5); c=[np.corrcoef(np.interp(ty+l,t,p)[g],y[g])[0,1] for l in lags]; b=int(np.argmax(c))
    v=lambda a:np.percentile(np.abs(np.diff(a)),90)*25
    return np.array([np.corrcoef(P[g],y[g])[0,1],c[b],lags[b]*1000,P.std()/y.std(),np.percentile(P,95)/np.percentile(y,95),v(P)/v(y)])
if __name__=='__main__':
    r={'net':[],'spring':[],'shown':[]}; rw=[]
    for n in HELD+['a2','a7','a16']:
        d=run(aud(n)); y=oldlab(n); np.savez(CA/f'old_{n}.npz',**d)
        for k,p in (('net',d['net'][:,0]),('spring',d['spr'][:,0]),('shown',d['shown'])): r[k].append(cmp(p,y[:,0],d['t']))
        rw.append(cmp(d['spr'][:,1],y[:,1],d['t']))
    print('opening (old labels): corr@0, best corr, late ms, std ratio, p95 ratio, speed ratio')
    for k in r: print(k,np.mean(r[k],0).round(2))
    print('round',np.mean(rw,0).round(2))
