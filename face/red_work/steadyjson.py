"""hg_steady.json: per frame mouth affine (card px) of the quiet takes; s = from this frame on the head rests (her live mouth may sit on it)."""
import json,numpy as np,os
P=r'..\assets_red\prepared\clips_neha_lp' + '\\'; O=json.load(open(P+'hg_talk.json')); out={'idle':{'m':O['idle']['m'],'s':0}}
for n,lo in (('listen1',0),('r_happy',88),('r_sorry',50),('think',0)):
    if not os.path.exists(f't/tr_{n}.npy'): continue
    T=np.load(f't/tr_{n}.npy'); Q=np.pad(T,((1,1),(0,0),(0,0)),'edge'); T=.2*Q[:-2]+.6*Q[1:-1]+.2*Q[2:]; c=T@np.array([316,400,1.]); d=np.hypot(*(c-[316,400]).T); v=np.r_[0,np.hypot(*np.diff(c,axis=0).T)]
    bad=np.where((d>12)|(v>1.2))[0]; s=max(lo,int(bad[-1])+1 if len(bad) else 0); print(n,'settled from',s,'of',len(T),'offsets every 4:',d[::4].round().astype(int).tolist())
    out[n]={'m':[[round(float(x),4) for x in (a[0,0],a[1,0],a[0,1],a[1,1],a[0,2],a[1,2])] for a in T],'s':s}
json.dump(out,open(P+'hg_steady.json','w'),separators=(',',':'))
