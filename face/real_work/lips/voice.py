"""the same held-out takes spoken by 'another voice': resampled (pitch + formants) at the same length, narrow band, and noise"""
from jit import *
import subprocess,oldsim,net as NT
def alt(n,f): x=aud(n); q=subprocess.run(['ffmpeg','-v','error','-f','f32le','-ar','48000','-ac','1','-i','-','-af',f,'-ar','48000','-ac','1','-f','f32le','-'],input=x.tobytes(),capture_output=True,check=True); return np.frombuffer(q.stdout,np.float32)
import pickle
m=pickle.load(open(CA/'m_eval.pkl','rb')); nt=CN(m['sd']['o.bias'].shape[0],w=96,dil=m['dil']); nt.load_state_dict({k:torch.tensor(v) for k,v in m['sd'].items()}); nt.eval()
for tag,f in (('same','anull'),('voice 10% higher','asetrate=52800,aresample=48000,atempo=0.90909'),('voice 15% lower','asetrate=40800,aresample=48000,atempo=1.17647'),('phone band','highpass=300,lowpass=3400'),('noise','volume=0.9')):
    o=[];w=[]
    for n in HELD:
        x=alt(n,f); x=x+(np.random.default_rng(0).normal(size=len(x)).astype(np.float32)*.006 if tag=='noise' else 0); fe=norm(*logmel(x)); z,c=split(run((nt,m['mm'],m['ss']),fe))[3]; o.append(met(Ph[decode(z,c,D,closed,*CAL[3],sil=fe[:,NB])],n,(np.arange(len(z))+1)*.02-.12))
        if n in HELD[:2]: d=oldsim.run(x); y=phys(n); ty=(np.arange(len(y))+.5)/25; w.append(np.corrcoef(np.interp(ty,d['t'],d['shown'])[12:],y[12:,0])[0,1])
    print(tag,np.nanmean(o,0).round(2),'today gap corr',np.mean(w).round(2),flush=True)
