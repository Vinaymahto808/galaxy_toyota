# as mouthof.py, with the place of the lips too: clip -> per frame [cell, dx, dy, error]   (filmed mouth = cell moved by dx,dy card px)
from mouthof import *
MG=24; Q=4; qw,qh=gw//Q,gh//Q
def big(im,name,f):
    m=mat(name,f); s=im.shape[1]/640; bx,by=B[0]-MG+Q/2,B[1]-MG+Q/2
    im=cv2.blur(im,(3,3)); M=np.float32([[m[0]*s*Q,m[2]*s*Q,(m[0]*bx+m[2]*by+m[4])*s-.5],[m[1]*s*Q,m[3]*s*Q,(m[1]*bx+m[3]*by+m[5])*s-.5]])
    return cv2.warpAffine(im,M,((gw+2*MG)//Q,(gh+2*MG)//Q),flags=cv2.INTER_LINEAR|cv2.WARP_INVERSE_MAP,borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
z=lambda a:cv2.resize(a[:qh*Q,:qw*Q],(qw,qh),interpolation=cv2.INTER_AREA)
c=np.array([z(RGB[j]) for j in range(n)]); a=np.array([z(A[j][...,0]) for j in range(n)])[...,None]; w=z(W)[...,None]
keep=np.where((w[...,0]>.02).reshape(-1))[0]; c=c.reshape(n,-1,3)[:,keep].reshape(n,-1); ww=(np.repeat(a*w,3,-1)).reshape(n,-1,3)[:,keep].reshape(n,-1); k0=(ww*c*c).sum(1); k1=2*ww*c; ws=w.sum()*3
def cost(p,dx,dy):   # 2 px steps by interpolation
    M=np.float32([[1,0,(MG+dx)/Q],[0,1,(MG+dy)/Q]]); q=cv2.warpAffine(p,M,(qw,qh),flags=cv2.INTER_LINEAR|cv2.WARP_INVERSE_MAP).reshape(-1,3)[keep].reshape(-1); return k0-k1@q+ww@(q*q)
out={}
for name in (sys.argv[1:] or list(HD)+list(st)):
    v=cv2.VideoCapture(CL+'hg_hd_'+name+'.webm'); R=[]; f=0; t=time.time()
    while 1:
        ok,im=v.read()
        if not ok: break
        p=big(im,name,f); T=[(cost(p,0,dy),0,dy) for dy in range(-20,21,4)]; b=min(T,key=lambda q:q[0].min()); T=[(cost(p,dx,b[2]+d)+30*abs(dx),dx,b[2]+d) for dx in (-6,-3,0,3,6) for d in (-2,0,2)]; b=min(T,key=lambda q:q[0].min())
        R.append([int(b[0].argmin()),b[1],b[2],round(float(np.sqrt(max(0,b[0].min())/ws)),1)]); f+=1
    out[name]=R; e=np.array(R)[:,3]; print(f'{name:14s} {f:4d}  match median {np.median(e):.1f} p95 {np.percentile(e,95):.1f} worst {e.max():.1f}  dy {np.percentile(np.array(R)[:,2],[5,50,95])} {time.time()-t:.0f}s',flush=True)
json.dump(out,open(DEV+'tools/'+('mouthof2.json' if len(sys.argv)<2 else 'mouthof2_t.json'),'w'))
