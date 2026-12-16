"""Blinks from her own filmed answers (lids only), laid on the calm face: ../hg_blink.webp, one row per blink, 11 cells of 280x80 (card box 208,236,224,64; alpha = soft lid mask)"""
from strip import *
from lids import track
BX,BY,BW,BH,Z=208,236,224,64,1.25; NC=11
def rd(n,a,b):
    p=rf't\libhd\hg_hd_{n}.webm'; p=p if os.path.exists(p) else rf'..\assets_red\prepared\clips_neha_lp\hg_hd_{n}.webm'
    q=subprocess.run([FF,'-v','error','-c:v','libvpx-vp9','-i',p,'-vf',f'trim=start_frame={a}:end_frame={b},scale=800:1115:flags=lanczos','-f','rawvideo','-pix_fmt','bgr24','-'],capture_output=True).stdout
    return np.frombuffer(q,np.uint8).reshape(-1,1115,800,3)
Q=np.array([[Z,0,Z*.5-.5],[0,Z,Z*.5-.5],[0,0,1]]); Qi=np.linalg.inv(Q); h3=lambda A:np.vstack([A,[0,0,1]])
ref=rd('idle',0,1)[0].astype(np.float32); X0,Y0,CW,CH=int(BX*Z),int(BY*Z),int(BW*Z),int(BH*Z); gray=lambda a:cv2.cvtColor(np.clip(a,0,255).astype(np.uint8),cv2.COLOR_BGR2GRAY)
yy,xx=np.mgrid[0:CH,0:CW].astype(np.float32); x=xx/Z+BX; y=yy/Z+BY
def eye(cx,s): # flat ellipse round one eye, its outer end a little higher
    v=(y-268+.06*s*(x-cx)); r=np.hypot((x-cx)/47,np.where(v<0,v/27,v/22)); return np.clip((1-r)/.28,0,1)
m=np.maximum(eye(261,1),eye(379,-1)); m=m*m*(3-2*m)
SEQ=[('a5',71,0),('a7',123,0),('a9',116,0)]; rows=[]
for n,s,_ in SEQ:
    T=track(n); o=s-2; F=rd(n,o,s+14); k=[s+j-o for j in (0,1,2,3,4,5,6,7,9,11,13)]
    def canon(i,A=np.eye(3)): return cv2.warpAffine(F[i],(Q@h3(T[o+i])@Qi@A)[:2],(800,1115),flags=cv2.INTER_CUBIC|cv2.WARP_INVERSE_MAP).astype(np.float32)
    # seat the open eye on the calm one (small shift/scale left by the turn of the head)
    g0=gray(ref)[Y0-10:Y0+CH+10,X0:X0+CW]; w0=canon(0); g1=gray(w0)[Y0-10:Y0+CH+10,X0:X0+CW]; W=np.eye(2,3,dtype=np.float32)
    try: cc,W=cv2.findTransformECC(g0,g1,W,cv2.MOTION_AFFINE,(3,200,1e-6),None,5)
    except cv2.error as e: cc=-1
    t=np.array([[1,0,X0],[0,1,Y0-10],[0,0,1.]]); A=t@h3(W)@np.linalg.inv(t); print(n,'ecc',round(cc,3),W.round(3).tolist())
    w0=canon(0,A); ring=((m>.02)&(m<.5)); cells=[]
    c=lambda a:a[Y0:Y0+CH,X0:X0+CW]
    for i in k:
        q=c(canon(i,A)); gain=np.ones((CH,CW,3),np.float32)
        for half in (slice(0,CW//2),slice(CW//2,CW)):
            r=ring[:,half]; gain[:,half]=np.median(c(ref)[:,half][r],0)/np.median(q[:,half][r],0)
        gain=cv2.GaussianBlur(gain,(0,0),25); cells.append(np.dstack([np.clip(q*gain,0,255),m*255]))
    rows.append(np.hstack(cells))
A=np.vstack(rows).round().astype(np.uint8); cv2.imwrite(here+'/../hg_blink.webp',A,[cv2.IMWRITE_WEBP_QUALITY,90]); print(A.shape,os.path.getsize(here+'/../hg_blink.webp')//1024,'KB')
P=[]
for r in range(len(rows)):
    R=[]
    for k in range(NC):
        b=ref[Y0-40:Y0+CH+30,X0-20:X0+CW+20].copy(); cell=A[r*CH:(r+1)*CH,k*CW:(k+1)*CW].astype(np.float32); a=cell[...,3:]/255; b[40:40+CH,20:20+CW]=b[40:40+CH,20:20+CW]*(1-a)+cell[...,:3]*a; R.append(b)
    P+= [np.hstack(R[:6]),np.hstack(R[5:])]
cv2.imwrite(here+'/img/blink.jpg',np.vstack(P))
