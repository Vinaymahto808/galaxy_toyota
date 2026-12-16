import numpy as np,cv2; from strip import *
Z=np.load(here+'/real.npz'); M,G=Z['M'],Z['G']; f=clip('x_friendly',30,31)[0]; gx=np.arange(41)*16; gy=np.r_[0,np.arange(5,56)[:0],4+16*np.arange(M.shape[1])][1:]
def warp(c):
    d=np.einsum('k,kyxc->yxc',c,M).astype(np.float32); D=cv2.resize(d,(641,M.shape[1]*16),interpolation=cv2.INTER_LINEAR)
    yy,xx=np.mgrid[0:892,0:640].astype(np.float32); D=np.dstack([cv2.remap(d[...,k],xx/16,(yy-4)/16,1,borderMode=1) for k in (0,1)]); mx,my=xx.copy(),yy.copy()
    for _ in range(12): e=cv2.remap(D,mx,my,1,borderMode=1); mx=xx-e[...,0]; my=yy-e[...,1]
    return cv2.remap(f,mx,my,cv2.INTER_CUBIC,borderMode=1)
r=np.degrees(np.arctan2(G[:,4]-G[:,3],200+G[:,2]+G[:,5])); P=G[:,:7]; idx=[np.argmin(P[:,1]),np.argmax(P[:,1]),np.argmin(r),np.argmax(r),np.argmin(P[:,0]),np.argmax(P[:,0])]
R=[f]+[warp(np.r_[G[i,:6]*.85,0,G[i,6]*.85]) for i in idx]+[warp(np.r_[np.zeros(6),j,0]) for j in (.5,)]
cv2.imwrite(here+'/img/extreme.jpg',np.vstack([np.hstack([x[0:640,60:580] for x in R[:4]]),np.hstack([x[0:640,60:580] for x in R[4:]])]))
