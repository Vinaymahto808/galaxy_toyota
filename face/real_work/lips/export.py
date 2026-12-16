"""net + cells + calibration -> neha_lips.json ; also check.json (reference numbers for check.mjs)"""
import base64,json,sys,pickle
from tune import *
def b64(a):   # 16 bit with one scale per tensor: half the file, no visible change
    a=np.asarray(a,np.float32).ravel(); k=float(np.abs(a).max())/32767 or 1.; return [round(k,12),base64.b64encode(np.round(a/k).astype(np.int16).tobytes()).decode()]
def export(tag,out):
    m=pickle.load(open(CA/f'm_{tag}.pkl','rb')); s=m['sd']; n=len(m['dil']); d=D.shape[1]
    j=dict(v=1,made='2026-12-15 real_work/lips',edges=[round(float(x),3) for x in EDG],width=int(s['o.bias'].shape[0] and s['f.0.weight'].shape[0]),dil=list(m['dil']),pad=2*sum(m['dil']),dim=d,cols=16,box=list(__import__('sprite').BOX),best=.12,
        conv=[dict(w=b64(s[f'f.{i}.weight']),b=b64(s[f'f.{i}.bias'])) for i in range(n)],head=dict(w=b64(s['o.weight'][...,0]),b=b64(s['o.bias'])),mm=b64(m['mm']),ss=b64(m['ss']),
        leads=[dict(lead=LEADS[k],at=k*d,clo=NL*d+k,mean=b64(CAL[k][0]),gain=b64(CAL[k][1])) for k in range(NL)],cells=b64(D),closed=[int(x) for x in closed],
        shape=dict(gap=[round(float(x),1) for x in Ph[:,0]],width=[round(float(x),1) for x in Ph[:,1]],chin=[round(float(x),1) for x in Ph[:,6]]),p=dict(gain=P['gain'],sw=P['sw'],ine=P['ine'],hold=P['hold'],cl=P['cl'],clt=P['clt'],qe=P['qe'],qt=P['qt']))
    json.dump(j,open(out,'w'),separators=(',',':')); print(out,Path(out).stat().st_size//1024,'KB')
from pathlib import Path
rq=lambda a:(lambda k:np.round(np.asarray(a,np.float32)/k)*round(k,12))(float(np.abs(np.asarray(a,np.float32)).max())/32767 or 1.)
def reference(tag):
    """the same take through the Python code path, for check.mjs"""
    m=pickle.load(open(CA/f'm_{tag}.pkl','rb')); net=CN(m['sd']['o.bias'].shape[0],w=m['sd']['f.0.weight'].shape[0],dil=m['dil']); net.load_state_dict({k:torch.tensor(rq(v),dtype=torch.float32) for k,v in m['sd'].items()}); net.eval(); x=aud('a12')[:SR*8]; f=norm(*logmel(x)); p=run((net,rq(m['mm']),rq(m['ss'])),f); z,c=split(p)[3]; q=decode(z,c,D,closed,*CAL[3],P,sil=f[:,NB]); x.astype(np.float32).tofile(HERE/'check_a12.f32')
    json.dump(dict(rate=SR,cells=q.tolist(),feat=f[::50].round(5).tolist(),z=(CAL[3][0]+(z-CAL[3][0])*CAL[3][1]*P['gain'])[::50].round(5).tolist(),p=(1/(1+np.exp(-c)))[::50].round(6).tolist()),open(HERE/'check_a12.json','w'))
HERE=Path(__file__).parent
if __name__=='__main__': export(sys.argv[1],HERE/'neha_lips.json'); reference(sys.argv[1])
