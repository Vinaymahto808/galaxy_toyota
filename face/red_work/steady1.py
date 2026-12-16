import sys; from trk import *
rows=[]
for n in ['listen1','listen2','r_happy','happy','r_sorry','sorry']:
    F=[f.copy() for f in reader(D%n,4,892,640)]; T,R=run(F); np.save(f't/tr_{n}.npy',T); c=T@np.array([316,400,1.]); v=np.abs(np.diff(c,axis=0)).max(0)
    print(n,len(F),'mouth travel',np.ptp(c,axis=0).round(1),'max px/frame',v.round(1),'resid95',np.percentile(R,95).round(2),flush=True)
    rows.append(np.hstack([cv2.resize(F[i][110:520,110:520,:3],(200,200),interpolation=3) for i in np.linspace(0,len(F)-1,10).astype(int)]))
cv2.imwrite('t/STEADY1.jpg',np.vstack(rows))
