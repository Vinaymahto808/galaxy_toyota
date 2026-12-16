import sys; from trk import *; from hg_build import frames,card,SRC
n=sys.argv[1]; F=[card(f) for f in frames(SRC/f'n_{n}.webm')]; np.save(f't/F_{n}.npy',np.array(F)[...,:]) if 0 else None
T,R=run(F); np.save(f't/tr_{n}.npy',T); c=T@np.array([316,400,1.]); ang=np.degrees(np.arctan2(T[:,1,0],T[:,0,0])); sy=np.hypot(T[:,0,1],T[:,1,1])
print(n,len(F),'mouth travel',np.ptp(c,axis=0).round(1),'max px/fr',np.abs(np.diff(c,axis=0)).max(0).round(1),'roll',ang.min().round(1),ang.max().round(1),'ysc',sy.min().round(3),sy.max().round(3),'resid95',np.percentile(R,95).round(2)); print('dy',(c[::6,1]-400).round().astype(int).tolist()); print('dx',(c[::6,0]-316).round().astype(int).tolist())
I=np.linspace(0,len(F)-1,24).astype(int); g=lambda f:(f[...,:3]*(f[...,3:]/255.)+200*(1-f[...,3:]/255.)).astype(np.uint8)
cv2.imwrite(f't/TB_{n}.jpg',np.vstack([np.hstack([cv2.resize(g(F[i]),(230,320),interpolation=3) for i in I[k:k+8]]) for k in (0,8,16)]))
