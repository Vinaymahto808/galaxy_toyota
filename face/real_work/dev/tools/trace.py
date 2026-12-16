"""pose steps of the trace: every step whose speed leaves its neighbours, clip changes and slow frames"""
import json,sys,numpy as np
for r in sys.argv[1:]:
    for q in json.load(open(f'tools/runs/{r}/meta.json'))['Q']:
        T=q['tr']; 
        if not T: continue
        t0=T[0][0]; P=np.array([[a[5],a[6]] for a in T]); ts=np.array([a[0] for a in T]); d=np.hypot(*np.diff(P,axis=0).T); dt=np.diff(ts); v=d/np.maximum(dt,8)*1000
        print(r,q['q'][:20],len(T),'frames; speed p50/p95/max px/s',np.percentile(v,[50,95,100]).round(),'max step px',d.max().round(1),'frames with no track',sum(a[4]==0 for a in T),'not live',sum(a[3]==0 for a in T),'tick ms p95/max',np.percentile([a[10] for a in T],95),max(a[10] for a in T))
        for i in range(1,len(T)):
            if T[i][1]!=T[i-1][1]: 
                print(f'  {(T[i][0]-t0)/1000:.2f}s {T[i-1][1]}->{T[i][1]}'); [print('     ',T[k][1:]) for k in range(max(0,i-3),min(len(T),i+9))]
            if T[i][9]>80: print(f'  {(T[i][0]-t0)/1000:.2f}s slow frame {T[i][9]} ms, tick {T[i][10]}, {T[i][1]}')
