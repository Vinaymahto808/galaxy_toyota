# real pixels of the recording: her bindi-nose patch, up-down around the start of every answer (px on the 736 px card)
import json,cv2,numpy as np,bisect,sys
cv2.setNumThreads(1); B='D:/galaxy_toyota_bot/face/real_work/beforeafter/runs/'
for s in ('pehle','ab'):
    m=json.load(open(B+s+'/meta.json'));L=json.load(open(B+s+'/log.json'));ix=L['idx'];ts=[i[0] for i in ix];F=L['F'];b=open(B+s+'/frames.bin','rb')
    def fr(k): b.seek(ix[k][1]); return cv2.imdecode(np.frombuffer(b.read(ix[k][2]),np.uint8),0)
    k0=max(0,bisect.bisect(ts,m['asks'][0])-2); T=fr(k0)[112:188,352:420]
    for i,a in enumerate(m['asks']):
        e=m['asks'][i+1] if i+1<4 else a+9e3
        src0=next((f[1] for f in F if f[0]>=a-50),'')
        v=next((f[0] for f in F if a+80<f[0]<e and f[1] and f[2]>0 and f[1]!=src0),None)
        if v is None: print(s,i,'no voice');continue
        P=[]
        for k in range(bisect.bisect(ts,a-100),bisect.bisect(ts,v+2500)):
            r=cv2.matchTemplate(fr(k)[60:260,290:480],T,cv2.TM_CCOEFF_NORMED);_,q,_,(x,y)=cv2.minMaxLoc(r)
            o=0.
            if 0<y<r.shape[0]-1: p,c,n=r[y-1,x],r[y,x],r[y+1,x]; o=(p-n)/(2*(p-2*c+n)+1e-9)
            P.append((ts[k],y+o,x,q))
        P=np.array(P); g=lambda t0,t1:(lambda z:round(float(np.ptp(z)),1) if len(z) else None)(P[(P[:,0]>=t0)&(P[:,0]<t1),1])
        print(s,f'Q{i+1} voice after {(v-a)/1000:.2f}s | up-down: question->voice {g(a,v)}  voice 0-0.6s {g(v,v+600)}  0.6-1.2s {g(v+600,v+1200)}  1.2-2.5s {g(v+1200,v+2500)} | match min {P[:,3].min():.2f}')
