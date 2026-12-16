"""same filmed moments, twice: the film itself and the calm frame under the warp -> t (run with musetalk python), then measured by pitch2.py (test venv)"""
from strip import *
Z=np.load(here+'/real.npz'); M,G=Z['M'],Z['G']; import json; C=json.load(open(here+'/../hg_real.json'))['cuts']; par=float(sys.argv[1]) if len(sys.argv)>1 else 1.
f0=clip('idle',0,1)[0]; hs=M.shape[1]
def depth(M,k):      # how far each point of the face leaves the flat (affine) movement, made k times stronger
    gx=np.arange(41)*16.; gy=4+16.*np.arange(hs); XX,YY=np.meshgrid(gx,gy); w=np.exp(-((XX-318)/95)**4-((YY-325)/115)**4); M=M.copy()
    A=np.stack([np.ones_like(XX),XX-316,YY-322],-1).reshape(-1,3); s=w.ravel()
    for m in range(6): p=np.linalg.lstsq(A*s[:,None],M[m].reshape(-1,2)*s[:,None],rcond=None)[0]; M[m]+=(k-1)*w[...,None]*(M[m]-(A@p).reshape(hs,41,2))
    return M
M=depth(M,par)
def warp(f,c):
    d=np.einsum('k,kyxc->yxc',c,M).astype(np.float32); yy,xx=np.mgrid[0:892,0:640].astype(np.float32); D=np.dstack([cv2.remap(d[...,k],xx/16,(yy-4)/16,1,borderMode=1) for k in (0,1)]); mx,my=xx.copy(),yy.copy()
    for _ in range(12): e=cv2.remap(D,mx,my,1,borderMode=1); mx=xx-e[...,0]; my=yy-e[...,1]
    return cv2.remap(f,mx,my,cv2.INTER_CUBIC,borderMode=1)
if __name__=='__main__':
    P=[]; 
    for n,(a,l) in (('a5',C[0]),('a7',C[1])):
        for i in range(0,l,12): c=np.zeros(8); c[:6]=G[a+i,:6]; c[7]=G[a+i,6]; P.append((clip(n,i,i+1)[0],warp(f0,c)))
    cv=lambda f:cv2.resize(f[20:500,120:520],(520,624),interpolation=cv2.INTER_CUBIC); np.save(here+'/pp.npy',np.array([[cv(a),cv(b)] for a,b in P]))
    cv2.imwrite(here+'/img/pp.jpg',np.hstack([np.vstack(list(p)) for p in P[4:60:8]]))
