import json,cv2,numpy as np,bisect,sys
cv2.setNumThreads(1)
for s in sys.argv[1:]:
    L=json.load(open(f'pix_{s}/log.json'));ix=L['idx'];ts=[i[0] for i in ix];b=open(f'pix_{s}/frames.bin','rb')
    def fr(k,c=0): b.seek(ix[k][1]); return cv2.imdecode(np.frombuffer(b.read(ix[k][2]),np.uint8),c)
    for i,a in enumerate(L['A']):
        if not a['v']: print(s,i,'no voice');continue
        k0=max(0,bisect.bisect(ts,a['t'])-1);T=fr(k0)[112:188,352:420];P=[]
        for k in range(k0,bisect.bisect(ts,a['v']+2500)):
            r=cv2.matchTemplate(fr(k)[60:260,290:480],T,cv2.TM_CCOEFF_NORMED);_,q,_,(x,y)=cv2.minMaxLoc(r);o=0.
            if 0<y<r.shape[0]-1: p,c,n=r[y-1,x],r[y,x],r[y+1,x];o=(p-n)/(2*(p-2*c+n)+1e-9)
            P.append((ts[k],y+o,x,q))
        P=np.array(P);v=a['v'];g=lambda t0,t1:(lambda z:(round(float(np.ptp(z)),1),len(z)) if len(z) else None)(P[(P[:,0]>=t0)&(P[:,0]<t1),1])
        print(s,f"Q{i+1} {a['clips']} | (px,frames) wait {g(a['t'],v)} voice 0-.6 {g(v,v+600)} .6-1.2 {g(v+600,v+1200)} 1.2-2.5 {g(v+1200,v+2500)} match {P[:,3].min():.2f}")
        cv2.imwrite(f'pop/px_{s}_{i}.png',np.hstack([fr(min(len(ix)-1,bisect.bisect(ts,v+m)))[:430,170:590] for m in (-100,150,400,800)]))
