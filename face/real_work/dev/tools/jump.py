"""Jumps and flashes in a recording (frames sorted by time): change per 40 ms of the blurred card; flashes = one frame unlike both neighbours"""
import sys,json,numpy as np,cv2
for r in sys.argv[1:]:
    d=json.load(open(f'tools/runs/{r}/meta.json'));M=np.array(sorted(d['meta'],key=lambda a:a[1]));C=[]
    for i in M[:,0].astype(int):
        a=cv2.imread(f'tools/runs/{r}/{i:05d}.jpg',0);z=a.shape[1]/900;x,y,w,h=[v*z for v in d['box']];C.append(cv2.GaussianBlur(cv2.resize(a[int(y):int(y+.6*h),int(x):int(x+w)],(240,190),interpolation=3),(0,0),3).astype(np.float32))
    t=M[:,1];e=np.array([abs(p-q).mean() for p,q in zip(C,C[1:])]);two=np.array([abs(p-q).mean() for p,q in zip(C,C[2:])]);print(r,len(C),'change p50/p95/max',np.percentile(e,[50,95,100]).round(1))
    print(' flashes (s):',[(round(t[k+1]-t[0],2),round(min(e[k],e[k+1]),1)) for k in range(len(two)) if two[k]<.45*min(e[k],e[k+1]) and min(e[k],e[k+1])>1.5])
    J=[j for q in d['Q'] for j in q['J']];k=None
    for j in J:
        n=(j[2],j[3])
        if k and n!=k: c=np.searchsorted(t,j[0]);s=slice(max(0,c-3),c+6);print('  ',k,'->',n,f'{j[0]-t[0]:.1f}s change',e[s].round(1),'ms',(np.diff(t)[s]*1000).round().astype(int))
        k=n
