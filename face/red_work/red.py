"""Re-dress Neha's whole face asset tree from the black shirt to the red Toyota polo (owner photo D:/carrier/face2.jpeg,
2026-12-12). Head pixels stay the old ones; everything below the chin line comes from the new photo, aligned to the card
portrait (align.py -> M.npy) and, in clips, moved with the old frame's own motion (dense flow). Writes face/assets_red."""
import cv2, numpy as np, json, subprocess, sys, os
from pathlib import Path
F=Path(r"D:\galaxy_toyota_bot\face"); A0=F/"assets"; A1=F/"assets_red"; W=F/"red_work"
H,WD=852,640; CW,CH,OX=800,1425,80
FFB=r"C:\Users\Galaxy\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-9.0.2-full_build\bin"
FF=FFB+r"\ffmpeg.exe"
rd=lambda p:cv2.imread(str(p),-1)
base=rd(A0/"path_b/mouths/base.png")[...,:3].astype(np.float32); bg=rd(A0/"path_b/mouths/bg_light.png")[...,:3].astype(np.float32)
fp=rd(A0/"prepared/face.png").astype(np.float32); Aold=fp[...,3]/255; Fold=fp[...,:3]

def blendmask(scale=1):
    """1 = take the new photo. The line runs just under the jaw (lower in the neck centre)."""
    xs=np.arange(WD*scale)/scale
    y0=430+32*np.exp(-((xs-322)/72.)**4)
    yy=np.arange(H*scale)[:,None]/scale
    t=np.clip((yy-y0[None])/18,0,1); return (t*t*(3-2*t)).astype(np.float32)

def plate(scale=1):
    """aligned new photo on the 800x1425 plate canvas -> straight colour, alpha"""
    M=np.load(W/"M.npy").copy(); M[0,2]+=OX; M=M*scale
    src=rd(F/"portrait/neha_toyota_red_source_1087x1447.jpeg")[...,:3]
    size=(CW*scale,CH*scale)
    im=cv2.warpAffine(src,M,size,flags=cv2.INTER_AREA if scale==1 else cv2.INTER_CUBIC,borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
    if scale==1:   # antialiased downscale
        M2=np.load(W/"M.npy").copy(); M2[0,2]+=OX
        b=cv2.warpAffine(src,M2*2,(CW*2,CH*2),flags=cv2.INTER_AREA,borderMode=cv2.BORDER_REPLICATE)
        im=cv2.resize(b,size,interpolation=cv2.INTER_AREA).astype(np.float32)
    h,w=im.shape[:2]; yy,xx=np.mgrid[0:h,0:w]; U=xx/w; V=yy/h
    P=lambda u,v:np.stack([np.ones_like(u),u,v,u*u,u*v,v*v],-1)
    def border_bg(m):   # only background that reaches the top / left / right edge of the photo (skin is bg-coloured too)
        n,l,st,_=cv2.connectedComponentsWithStats(m.astype(np.uint8),connectivity=4)
        e=np.unique(np.concatenate([l[0],l[:int(.75*h),0],l[:int(.75*h),-1]])); return np.isin(l,e[e>0])
    B=np.broadcast_to(np.median(im[:40*scale,:150*scale].reshape(-1,3),0),im.shape).astype(np.float32)
    for th in (34,20,16):
        known=border_bg((np.abs(im-B).max(2)<th)&(V<.75)); ke=cv2.erode(known.astype(np.uint8),np.ones((5,5)))>0
        ys,xs=np.where(ke); sel=np.random.default_rng(0).choice(len(ys),min(60000,len(ys)),replace=False); u=xs[sel]/w; v=ys[sel]/h
        co=[np.linalg.lstsq(P(u,v),im[ys[sel],xs[sel],c],rcond=None)[0] for c in range(3)]
        B=np.stack([P(U,np.minimum(V,.75))@k for k in co],-1).astype(np.float32)
    d=np.sqrt(((im-B)**2).sum(2)); a=np.clip((d-12)/36,0,1)
    seen=border_bg(d<30)                                   # background incl. soft hair fringe
    near=cv2.dilate(seen.astype(np.uint8),np.ones((2*5*scale+1,)*2))>0
    cx=xx/scale-OX; cyy=yy/scale; zone=((cx<225)|(cx>520))&(cyy<575); near|=zone; a=np.where(zone,np.clip((d-12)/90,0,1),a)   # gaps between the hair strands above the shoulders
    a=np.where(near,a,1.0)                                 # away from the real background everything is her
    n,l,st,_=cv2.connectedComponentsWithStats((a>.5).astype(np.uint8),connectivity=8)
    for i in range(1,n):
        if st[i,4]<400*scale*scale: a[(l==i)&(d<60)]=0
    col=np.clip(B+(im-B)/np.maximum(a,.25)[...,None],0,255)
    return im,col.astype(np.float32),a.astype(np.float32)

_c={}
def new(scale=1):
    """new card portrait 640x852 (xscale): straight colour, alpha, comp over bg_light"""
    if scale in _c: return _c[scale]
    im,col,a=plate(scale); s=scale; ox=OX*s
    col=col[:H*s,ox:ox+WD*s]; a=a[:H*s,ox:ox+WD*s]; w=blendmask(s)
    # tone: neck skin of the new photo -> the old one's
    if s==1:
        z=(slice(440,500),slice(270,370)); _c["tone"]=np.median((Fold-col)[z].reshape(-1,3),0)
    return_=None
    if s==1: fo,ao,b=Fold,Aold,bg
    else:
        fo=None; ao=cv2.resize(Aold,(WD*s,H*s),interpolation=cv2.INTER_CUBIC).clip(0,1); b=cv2.resize(bg,(WD*s,H*s),interpolation=cv2.INTER_LINEAR)
    _c[scale]=(col,a,w,fo,ao,b); return _c[scale]
def still():
    col,a,w,fo,ao,b=new(1); w3=w[...,None]; an=ao*(1-w)+a*w
    # premultiplied mix so no halo where one side is transparent
    pm=fo*ao[...,None]*(1-w3)+col*a[...,None]*w3
    C=np.where(an[...,None]>.02,pm/np.maximum(an,.02)[...,None],col); return np.clip(C,0,255),an,pm+(1-an)[...,None]*b
if __name__=="__main__":
    C,an,comp=still(); print("tone diff new->old neck BGR",_c["tone"])
    cv2.imwrite(str(W/"new_base.png"),comp.round().clip(0,255).astype(np.uint8)); cv2.imwrite(str(W/"new_face.png"),np.dstack([C,an*255]).round().clip(0,255).astype(np.uint8))
    g=np.full_like(comp,60); g[...,1]=120; k=C*an[...,None]+g*(1-an[...,None])
    cv2.imwrite(str(W/"check1.png"),np.hstack([base,comp,k]).astype(np.uint8))
    for p in [A0/"prepared/clips_neha_lp/hv2_m3_book_a"]:
        r=subprocess.run([FF,"-v","error","-c:v","libvpx-vp9","-i",str(p)+".webm","-frames:v","60","-f","rawvideo","-pix_fmt","bgra","-"],capture_output=True).stdout
        q=subprocess.run([FF,"-v","error","-i",str(p)+".mp4","-frames:v","60","-f","rawvideo","-pix_fmt","bgr24","-"],capture_output=True).stdout
        v=np.frombuffer(r,np.uint8).reshape(-1,H,WD,4).astype(np.float32); m=np.frombuffer(q,np.uint8).reshape(-1,H,WD,3).astype(np.float32)
        al=v[50,...,3:]/255; print("mp4 vs webm/bg_light straight",np.abs(v[50,...,:3]*al+(1-al)*bg-m[50]).mean(),"premult",np.abs(v[50,...,:3]+(1-al)*bg-m[50]).mean(), "f0 vs base",np.abs(m[0]-base).mean())
