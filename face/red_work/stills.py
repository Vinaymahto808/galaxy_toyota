"""Re-dress every still of face/assets_red (a copy of face/assets)."""
import cv2,numpy as np,json,shutil
from PIL import Image
import red
from red import A0,A1,F,H,WD,CW,CH,OX,bg,base,rd
C,an,comp=red.still(); w=red.blendmask(1); w3=w[...,None]; u8=lambda x:np.clip(x,0,255).round().astype(np.uint8)
def webp(p,im,q=92,**k):
    mode=cv2.COLOR_BGRA2RGBA if im.shape[2]==4 else cv2.COLOR_BGR2RGB
    Image.fromarray(cv2.cvtColor(im,mode)).save(p,"WEBP",quality=q,method=6,**k)
P=A1/"prepared"; M=A1/"path_b/mouths"; V=A1/"path_b_v2/mouths"
cv2.imwrite(str(P/"face.png"),u8(np.dstack([C,an*255])))
for n,t in (("face.jpg",255.),("face_black.jpg",0.)): cv2.imwrite(str(P/n),u8(C*an[...,None]+t*(1-an[...,None])),[cv2.IMWRITE_JPEG_QUALITY,95])
for d in (M,V): cv2.imwrite(str(d/"base.png"),u8(comp)); webp(d/"base.webp",u8(comp),95)
for p in list(M.glob("*.png"))+[M/"smile.webp"]:
    i=rd(A0/"path_b/mouths"/p.name)
    if i.shape!=(H,WD,4): continue
    o=i.astype(np.float32); o[...,:3]=np.where(o[...,3:]>0,o[...,:3]*(1-w3)+comp*w3,comp)
    (webp(p,u8(o),95,exact=True) if p.suffix==".webp" else cv2.imwrite(str(p),u8(o)))
for p in V.glob("*.png"):
    i=rd(A0/"path_b_v2/mouths"/p.name)
    if p.name!="base.png" and i.shape==(H,WD,3): cv2.imwrite(str(p),u8(i*(1-w3)+comp*w3))
g=rd(A0/"path_b/mouths/grid_lp.jpg").astype(np.float32); x,y,bw,bh=180,251,276,245
m=w3[y:y+bh,x:x+bw]; c=comp[y:y+bh,x:x+bw]
for r in range(g.shape[0]//bh):
    for k in range(g.shape[1]//bw): s=(slice(r*bh,r*bh+bh),slice(k*bw,k*bw+bw)); g[s]=g[s]*(1-m)+c*m
cv2.imwrite(str(M/"grid_lp.jpg"),u8(g),[cv2.IMWRITE_JPEG_QUALITY,92])
# 2x portrait
col,a,w2,_,_,b2=red.new(2); o=rd(A0/"path_b_v2/mouths/base2x.webp").astype(np.float32); w2=w2[...,None]; a=a[...,None]
webp(V/"base2x.webp",u8(o*(1-w2)+(col*a+b2*(1-a))*w2),92)
# body plate (feather as halfbody/tools/make_plate.py)
im,col,a=red.plate(1); yy,xx=np.mgrid[0:H,0:WD].astype(np.float32)
rb=np.clip((yy-(H-14-48))/48,0,1); rs=np.maximum(np.clip((32-xx)/24,0,1),np.clip((xx-(WD-1-8-24))/24,0,1)); ramp=1-(1-rb)*(1-rs)
al=a.copy(); co=col.copy(); al[:H,OX:OX+WD]=an*ramp; co[:H,OX:OX+WD]=C
webp(M/"body_half.webp",u8(np.dstack([co,al*255])),90,alpha_quality=90)
U,Vv=np.meshgrid(np.arange(CW)-OX,np.arange(CH)); U=U/WD; Vv=np.minimum(Vv/H,1.0); T=lambda u,v:np.stack([np.ones_like(u),u,v,u*u,u*v,v*v],-1)
ys,xs=np.mgrid[0:H:6,0:WD:6]; X=T(xs.ravel()/WD,ys.ravel()/H)
B=np.stack([T(U,Vv)@np.linalg.lstsq(X,bg[ys.ravel(),xs.ravel(),i],rcond=None)[0] for i in range(3)],-1); B[:H,OX:OX+WD]=bg
fa=a.copy(); fc=col.copy(); fa[:H,OX:OX+WD]=an; fc[:H,OX:OX+WD]=C
full=fc*fa[...,None]+B*(1-fa[...,None])
cv2.imwrite(str(M/"body_half_bg.jpg"),cv2.resize(u8(full),(CW//2,(CH+1)//2),interpolation=cv2.INTER_AREA),[cv2.IMWRITE_JPEG_QUALITY,82])
t=np.array([200,229,248],np.float32); wp=co*al[...,None]+t*(1-al[...,None])
two=cv2.resize(u8(o*(1-w2)+(col[:0].sum()if 0 else 0)+(red.new(2)[0]*red.new(2)[1][...,None]+b2*(1-red.new(2)[1][...,None]))*w2),(640,852),interpolation=cv2.INTER_AREA)
cv2.imwrite("check_stills.jpg",np.hstack([cv2.resize(u8(full),(478,852)),cv2.resize(u8(wp),(478,852)),two,rd(M/"A.png")[...,:3]]))
# versions, so that browsers drop the black-shirt files cached for a year
import re
for p in A1.rglob("*.json"):
    if p.name.endswith(".track.json"): continue
    s=p.read_text(encoding="utf-8"); s2=re.sub(r'("version":\s*")([^"]+)"',lambda m:m[1]+m[2].replace("-red1","")+'-red1"',s)
    if s2!=s: p.write_text(s2,encoding="utf-8"); print("version",p.relative_to(A1))
f=P/"face.json"; j=json.loads(f.read_text(encoding="utf-8")); j["source"]="D:/galaxy_toyota_bot/face/portrait/neha_toyota_red_source_1087x1447.jpeg"; j["note"]=j["note"].split(" | red")[0]+" | red Toyota polo from the owner's photo 2026-12-12 (face/red_work)"; f.write_text(json.dumps(j,indent=1),encoding="utf-8")
