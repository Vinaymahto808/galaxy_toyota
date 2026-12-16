# the coordinator's recordings: every picture hole > 120 ms, the clip then, the page's own ticks, and how far her face moved across it
import sys,json,cv2,numpy as np
for p in sys.argv[1:]:
    L=json.load(open(p+'/log.json')); ix=L['idx']; ts=np.array([i[0] for i in ix]); b=open(p+'/frames.bin','rb'); print('==',p.split('/')[-1],list(L.keys()),len(ix),'pictures')
    def fr(k): b.seek(ix[k][1]); return cv2.imdecode(np.frombuffer(b.read(ix[k][2]),np.uint8),0)
    F=L.get('F'); d=np.diff(ts); H=np.flatnonzero((d>120)&(d<900)); print('holes 120-900 ms:',len(H),'| other gaps median %.0f'%np.median(d))
    for k in H[:40]:
        x=fr(k).astype(int); y=fr(k+1).astype(int); z=fr(k-1).astype(int) if k else x; s=''
        if F:
            q=[f for f in F if ts[k]-20<=f[0]<=ts[k+1]+20]; tt=[f[0] for f in q]; s='page ticks %d worst %.0f ms clip %s row %s'%(len(q),max(np.diff(tt),default=0),q[0][1] if q else '',str(q[len(q)//2])[:90] if q else '')
        print('  %.2f s hole %3.0f ms | picture change over it %.2f, one normal step before it %.2f | %s'%((ts[k]-ts[0])/1000,d[k],abs(y-x).mean(),abs(x-z).mean(),s))
