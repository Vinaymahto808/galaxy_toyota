import numpy as np,cv2,json
from scipy.ndimage import gaussian_filter
Z=np.load('flow.npz'); O,C,R,gx,gy=Z['O'],Z['C'],Z['R'],Z['gx'],Z['gy']
T=R[:,:6].reshape(-1,2,3); c0=np.array([316,322,1.]); t=T@c0-c0[:2]; L=T[:,:,:2]-np.eye(2)
X=np.c_[t,L[:,0,0]*100,L[:,0,1]*100,L[:,1,0]*100,L[:,1,1]*100,R[:,6],R[:,7]-.3]; NM=['tx','ty','xx','xy','yx','yy','open','round']
print('sd',X.std(0).round(2)); print(np.corrcoef(X.T).round(2))
ok=(np.abs(X[:,1])<60); X,O,C=X[ok],O[ok],C[ok]
n,H,W=len(X),len(gy),len(gx); B=np.zeros((8,H,W,2)); r2=np.zeros((H,W)); sd=np.zeros((H,W)); S=X.std(0)
Xs=X/S
for y in range(H):
    for x in range(W):
        Y=O[:,y,x]; w=C[:,y,x]+1e-3
        for _ in range(6):
            A=(Xs*w[:,None]).T@Xs+np.eye(8)*.01*n; b=np.linalg.solve(A,(Xs*w[:,None]).T@Y); r=np.linalg.norm(Y-Xs@b,axis=1); w=(C[:,y,x]+1e-3)/(1+(r/2.5)**2)
        B[:,y,x]=b/S[:,None]; sd[y,x]=np.sqrt((w*r**2).sum()/w.sum()); r2[y,x]=np.sqrt((w*(Y**2).sum(1)).sum()/w.sum())
np.savez('basis0.npz',B=B,S=S,gx=gx,gy=gy)
np.set_printoptions(linewidth=250,suppress=True)
print('rms motion'); print(r2[::2,::2].round(0)); print('rms left'); print(sd[::2,::2].round(0)); print('confidence'); print((C.mean(0)[::2,::2]*10).round(0))
print('ty->dy'); print(B[1,::2,::2,1].round(2)); print('tx->dx'); print(B[0,::2,::2,0].round(2)); print('open->dy'); print(B[6,::2,::2,1].round(1))
