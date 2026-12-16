"""hg_k_*.webm + hg_idle.webm -> clips_neha_lp/hg_talk.json: per frame the mouth affine (canonical -> frame), the frames close to the
neutral pose (exits), the in-point, a skin gain."""
import json,os,sys,time
from trk import *
OUT=r'D:\galaxy_toyota_bot\face\assets_red\prepared\clips_neha_lp\hg_talk.json'; N=['idle']+['k_'+x for x in 'explain1 explain2 price book sorry happy ask place'.split()]
def smooth(T): return (T+0)                                       # tracked per frame; filtered lightly below
R=json.load(open(OUT)) if os.path.exists(OUT) and 'all' not in sys.argv else {}
CS=cv2.resize(gray(C),(160,223)).astype(float); CB=C[...,:3].astype(float); sk=(slice(330,350),slice(240,392))
for n in N:
    if n in R: continue
    while not os.path.exists(D%n): time.sleep(5)
    t=time.time(); A=np.array([[1,0,0],[0,1,0]],float); T=[];E=[];Q=[]
    for f in reader(D%n,4,892,640):
        g=gray(f); A,r=step(g,A); T.append(A); Q.append(r); E.append(np.abs(cv2.resize(g,(160,223)).astype(float)-CS).mean())
    T=np.array(T); P=np.pad(T,((1,1),(0,0),(0,0)),'edge'); T=.2*P[:-2]+.6*P[1:-1]+.2*P[2:]; E=np.array(E); lo=np.percentile(E[-10:],50); ex=[int(i) for i in np.where(E<max(lo*1.35,E.min()*1.3))[0]]
    i0=int(np.argmin(E[:18])); c=T@np.array([316,400,1.])
    R[n]={'m':[[round(float(v),4) for v in (a[0,0],a[1,0],a[0,1],a[1,1],a[0,2],a[1,2])] for a in T],'in':i0,'ex':ex}
    json.dump(R,open(OUT,'w'),separators=(',',':')); print(n,len(T),round(time.time()-t),'s in',i0,'resid',np.median(Q).round(2),'mouth range',np.ptp(c,axis=0).round(),'E',E.min().round(1),np.median(E).round(1),E.max().round(1),'exits',len(ex),ex[:6],ex[-3:],flush=True)
