import json,numpy as np,cv2
from lipfix import lip,y0; from stream import reader; import labels as Lb
R=json.load(open('t/talk_q.json')); P=r'..\assets_red\prepared\clips_neha_lp\hg_talk.json'; O=json.load(open(P)); out={'idle':O['idle']}
for n,r in R.items():
    Y=[]
    for i,f in enumerate(reader(rf'..\assets_red\prepared\clips_neha_lp\hg_{n}.webm',4,892,640)):
        m=r['m'][min(i,len(r['m'])-1)]; Y.append(lip(cv2.warpAffine(f[...,:3],np.float32([[m[0],m[2],m[4]],[m[1],m[3],m[5]]]),(640,892),flags=cv2.INTER_LINEAR|cv2.WARP_INVERSE_MAP))-y0)
    d=np.array(Y); g=~np.isnan(d); d=np.interp(np.arange(len(d)),np.where(g)[0],d[g]); q=np.pad(d,4,'edge'); d=np.array([np.median(q[i:i+9]) for i in range(len(d))]); w=np.hanning(11)[1:-1]; d=np.convolve(np.pad(d,4,'edge'),w/w.sum(),'valid'); d=np.clip(d,-14,12)
    mm=np.array(r['m']); pos=np.hypot(mm[:,0]*316+mm[:,2]*300+mm[:,4]-316,mm[:,1]*316+mm[:,3]*300+mm[:,5]-300)
    for m,e in zip(r['m'],d): m[4]=round(m[4]+m[2]*e,2); m[5]=round(m[5]+m[3]*e,2)
    a=88 if n=='greet' else 0; r['in']=a+int(np.argmin(pos[a:a+24])); r['ex']=[int(i) for i in np.where(pos<14)[0] if i>=a]; g=np.diff([r['in']]+r['ex']+[len(pos)])
    out[n]=r; print(n,'in',r['in'],round(pos[r['in']],1),'exits',len(r['ex']),'max gap',g.max()/25,'shift',d.min().round(),d.max().round(),flush=True)
for n in O:
    if n.startswith('k_'): out[n]=O[n]
json.dump(out,open(P,'w'),separators=(',',':'))
for n in R: Lb.run(n,out[n]['m'])
