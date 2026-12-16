"""Blink overlay (eyelids_lp.png, 8 closures) from her own natural blink in the HeyGen take (2026-12-12 owner: the painted
lids looked ghostly). Each eye is registered to the card portrait, skin tone matched, the old soft mask kept."""
import cv2,numpy as np,shutil
from pathlib import Path
M=Path(r'D:\galaxy_toyota_bot\face\assets_red\path_b\mouths'); bx,by,bw,bh=235,201,172,41
base=cv2.imread(str(M/'base.webp')); bk=M.parent.parent.parent/'red_work/eyelids_lp_before_heygen.png'
if not bk.exists(): shutil.copy(M/'eyelids_lp.png',bk)
old=cv2.imread(str(bk),-1); ix=list(np.load('t/hb_idx.npy')); Z=np.load('t/hb.npy',mmap_mode='r')
Y0=150; B=base[Y0:300].copy(); gb=cv2.cvtColor(B,6).astype(np.float32)
SEQ=[196,195,195,194,194,193,190,191]          # opening half of one blink, reversed = closing; level 1..8
crit=(cv2.TERM_CRITERIA_EPS|cv2.TERM_CRITERIA_COUNT,200,1e-6)
blur=lambda x,s:cv2.GaussianBlur(x,(0,0),s)
def ecc(src,dst,mask,mode,W):
    try: return cv2.findTransformECC(blur(dst,1.2),blur(src,1.2),W,mode,crit,mask,3)[1]
    except cv2.error as e: print('ecc',e.err[:40]); return W
gm=old[-bh:,:,3].max(); print('mask max',gm)
out=np.zeros((bh*8,bw,4),np.uint8)
R=Z[ix.index(188)].copy(); gr=cv2.cvtColor(R,6).astype(np.float32)
eyes=[(250,200,325,246),(318,200,400,246)]
for k,j in enumerate(SEQ):
    F=Z[ix.index(j)].copy(); gf=cv2.cvtColor(F,6).astype(np.float32); acc=np.zeros((150,640,3),np.float32); ws=np.zeros((150,640,1),np.float32)
    for (x0,y0,x1,y1) in eyes:
        m=np.zeros(gb.shape,np.uint8); m[y0-Y0:y1-Y0,x0:x1]=255
        W0=ecc(gr,gb,m,cv2.MOTION_AFFINE,np.eye(2,3,dtype=np.float32))            # open frame -> portrait, on the eye
        mb=np.zeros(gb.shape,np.uint8); mb[172-Y0:206-Y0,x0-8:x1+8]=255; mb[240-Y0:262-Y0,x0-8:x1+8]=255
        W1=ecc(gf,gr,mb,cv2.MOTION_EUCLIDEAN,np.eye(2,3,dtype=np.float32))         # blink frame -> open frame, on brow + cheek
        W=(np.vstack([W1,[0,0,1]])@np.vstack([W0,[0,0,1]]))[:2].astype(np.float32)
        w=cv2.warpAffine(F,W,(640,150),flags=cv2.INTER_LANCZOS4|cv2.WARP_INVERSE_MAP,borderMode=1).astype(np.float32)
        side=np.zeros((150,640),np.float32)
        if x0<300: side[:,:322]=1
        else: side[:,322:]=1
        side=blur(side,4)[...,None]; acc+=w*side; ws+=side
    w=acc/ws
    a=old[k*bh:(k+1)*bh,:,3].astype(np.float32)/255 if k>3 else old[4*bh:5*bh,:,3].astype(np.float32)/255
    # tone: skin ring around the eyes, slow colour ratio
    ref=B.astype(np.float32); ring=np.zeros((150,640),np.float32); ring[by-Y0-14:by-Y0+bh+14,bx-14:bx+bw+14]=1
    inn=np.zeros_like(ring); inn[by-Y0:by-Y0+bh,bx:bx+bw]=a; sk=ring*(inn<.15)*((cv2.cvtColor(w.clip(0,255).astype(np.uint8),6)>120)&(gb>120))
    num=blur(ref*sk[...,None],12); den=blur(w*sk[...,None],12); gain=np.clip((num+1)/(den+1),.75,1.3); w=w*gain
    crop=w[by-Y0:by-Y0+bh,bx:bx+bw].clip(0,255)
    out[k*bh:(k+1)*bh]=np.dstack([crop,a*255]).round().astype(np.uint8)
cv2.imwrite('t/lids_new.png',out)
def comp(s):
    o=base.astype(np.float32).copy(); al=s[...,3:]/255.; o[by:by+bh,bx:bx+bw]=o[by:by+bh,bx:bx+bw]*(1-al)+s[...,:3]*al; return cv2.resize(o[by-26:by+bh+22,bx-20:bx+bw+20].clip(0,255).astype(np.uint8),None,fx=2,fy=2,interpolation=cv2.INTER_CUBIC)
n=[comp(out[k*bh:(k+1)*bh]) for k in range(8)]; o=[comp(old[k*bh:(k+1)*bh]) for k in (3,5,7)]+[comp(old[:bh]*0)]
cv2.imwrite('t/lids_cmp.png',np.vstack([np.hstack(n[:4]),np.hstack(n[4:]),np.hstack(o)]))
import sys
if len(sys.argv)>1:   # write: a slightly wider mask, so no stray lash of the open eye shows at the corners
    o2=out.copy()
    for k in range(8):
        a=out[k*bh:(k+1)*bh,:,3]; d=cv2.GaussianBlur(cv2.dilate(a,np.ones((5,7),np.uint8)),(0,0),1.6)
        e=np.minimum(1,np.minimum.outer(np.minimum(np.arange(bh),bh-1-np.arange(bh)),np.minimum(np.arange(bw),bw-1-np.arange(bw)))/4.)
        o2[k*bh:(k+1)*bh,:,3]=(np.maximum(a,d)*e).astype(np.uint8)
    cv2.imwrite(str(M/'eyelids_lp.png'),o2); cv2.imwrite('t/lids_w.png',np.hstack([comp(o2[k*bh:(k+1)*bh]) for k in (2,5,7)]))
