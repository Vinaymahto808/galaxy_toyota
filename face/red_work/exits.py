"""hg_talk.json: exits = frames where no hand is in view and the head is near the waiting pose (the answer may end there)."""
import json,cv2,numpy as np
from stream import reader
P=r'..\assets_red\prepared\clips_neha_lp\hg_talk.json'; R=json.load(open(P)); C=cv2.imread('t/canon.png')[560:860,60:580]; c0=cv2.resize(C,(104,60),interpolation=cv2.INTER_AREA).astype(float)
for n,r in R.items():
    if n=='idle': continue
    H=np.array([np.abs(cv2.resize(f[560:860,60:580,:3],(104,60),interpolation=cv2.INTER_AREA).astype(float)-c0).max(2) for f in reader(rf'..\assets_red\prepared\clips_neha_lp\hg_{n}.webm',4,892,640)]); hand=(H>70).mean((1,2))
    m=np.array(r['m'])[:len(hand)]; p=np.stack([m[:,0]*316+m[:,2]*300+m[:,4],m[:,1]*316+m[:,3]*300+m[:,5]],1)-[316,300]; d=np.hypot(*p.T)
    b=np.median(hand[-6:]); ok=(hand<b+.03)&(d<16); r['ex']=[int(i) for i in np.where(ok)[0]]; e=[i for i in range(min(22,len(ok))) ]; s=[d[i]+300*max(0,hand[i]-b) for i in e]; r['in']=int(np.argmin(s))
    g=np.diff([0]+r['ex']+[len(d)]); print(n,len(d),'exits',len(r['ex']),'max gap s',g.max()/25,'in',r['in'],'d',round(d[r['in']],1),'hand share',(hand>b+.03).mean().round(2),flush=True)
json.dump(R,open(P,'w'),separators=(',',':'))
