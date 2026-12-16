import numpy as np,cv2
G=np.load('t/grid2.npy'); BX,BY=196,296
def ap(c):
    s=c[352-BY:452-BY,296-BX:337-BX]; lab=cv2.cvtColor(s,cv2.COLOR_BGR2LAB).astype(float).mean(1) if False else None
    b=s.astype(float).mean(1); lab=cv2.cvtColor(b[None].astype(np.uint8),cv2.COLOR_BGR2LAB)[0].astype(float); a=lab[:,1]; L=lab[:,0]; skin=np.median(a[:6]); lip=a.max(); isl=a>skin+.55*(lip-skin); y=np.where(isl)[0]; return (~isl[y[0]:y[-1]+1]).sum()+.0, y[-1]-y[0]
A=np.array([[ap(G[k,j]) for j in range(29)] for k in range(4)])
print('gap px'); print(A[...,0].astype(int)); print('lip height px'); print(A[...,1])
