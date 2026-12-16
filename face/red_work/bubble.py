"""Re-dress the launcher loops (200x200 crops of the portrait on their own backdrop)."""
import cv2,numpy as np,os
import stream as s
from stream import C,an,w0,xx,yy,h,WD,Y0
from red import A0,A1
MS={"bubble":[[2.126,.01,103.528],[-.01,2.126,80.042]],"bubble_v2":[[2.899,.001,29.959],[-.001,2.899,20.1]],"bubble_blink_idle_backup":[[2.399,-.001,80.086],[.001,2.399,59.838]],"bubble_still_backup":[[2.909,.002,29.35],[-.002,2.909,21.172]]}
PM=np.dstack([C*an[...,None],an]).astype(np.float32)[s.S].copy()
for n,M in MS.items():
    M=np.float32(M); M[1,2]-=Y0; sc=float(M[0,0]); B=None; out=[]
    frames=((f,cv2.warpAffine(f,M,(WD,h),flags=cv2.INTER_CUBIC,borderMode=cv2.BORDER_REPLICATE)) for f in s.reader(A0/f"prepared/{n}.mp4",3,200,200))
    q=s.writer(A1/f"prepared/{n}.mp4","24",200,200); i=0
    for (f,_),g in s.smooth3(frames,lambda t:s.flow(t[1])):
        if B is None: B=np.median((f[60:120,:8] if n!="bubble" else f[4:14,:14]).reshape(-1,3),0).astype(np.float32)
        g=cv2.resize(g,(WD,h)); mx,my=xx+g[...,0],yy+g[...,1]; k=np.dstack([cv2.remap(PM,mx,my,1,borderMode=cv2.BORDER_REPLICATE),cv2.remap(w0,mx,my,1,borderMode=cv2.BORDER_REPLICATE)])
        k=cv2.GaussianBlur(k,(0,0),sc*.36); wi=lambda x,b:cv2.warpAffine(x,M,(200,200),flags=cv2.INTER_LINEAR|cv2.WARP_INVERSE_MAP,borderMode=b)
        c=wi(k[...,:4].copy(),cv2.BORDER_REPLICATE); ww=wi(k[...,4].copy(),cv2.BORDER_REPLICATE)[...,None]
        o=np.clip(f*(1-ww)+(c[...,:3]+(1-c[...,3:])*B)*ww,0,255).round().astype(np.uint8); q.stdin.write(o.tobytes())
        if i%48==0: out.append(o)
        i+=1
    s.close(q); cv2.imwrite(f"t/new_{n}.png",np.hstack(out[:6])); print(n,i,flush=True)
a=[cv2.imread(f"t/new_{n}.png") for n in MS]; cv2.imwrite("t/nb.png",np.vstack(a[:2]))
