"""clips.py <in.webm|in.mp4> <out> : put the red polo under the old head, moved with the old frame's own motion."""
import cv2, numpy as np, subprocess, sys
from pathlib import Path
import red
from red import FF,H,WD,bg,base
cv2.setNumThreads(2)
C,an,comp=red.still(); w0=red.blendmask(1)
gray=lambda x:cv2.cvtColor(np.clip(x,0,255).astype(np.uint8),cv2.COLOR_BGR2GRAY)
clahe=cv2.createCLAHE(4.0,(8,8)); g0=clahe.apply(gray(base))
dis=cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM); dis.setVariationalRefinementIterations(5)
yy,xx=np.mgrid[0:H,0:WD].astype(np.float32)
Y0=380                                        # flow is only needed from the jaw down
gx=cv2.Sobel(g0,cv2.CV_32F,1,0); gy=cv2.Sobel(g0,cv2.CV_32F,0,1); tex=cv2.GaussianBlur(gx*gx+gy*gy,(0,0),3); A=red.Aold
tex=tex/(tex+np.median(tex[500:]))*np.clip(A*1.2-.2,0.0,1)+1e-3
def smooth(f,s):
    n=cv2.GaussianBlur(f*tex[...,None],(0,0),s); return n/cv2.GaussianBlur(tex,(0,0),s)[...,None]
def decode(p):
    webm=str(p).endswith(".webm"); ch=4 if webm else 3
    r=subprocess.run([FF,"-v","error"]+(["-c:v","libvpx-vp9"] if webm else [])+["-i",str(p),"-f","rawvideo","-pix_fmt","bgra" if webm else "bgr24","-"],capture_output=True,check=True).stdout
    v=np.frombuffer(r,np.uint8).reshape(-1,H,WD,ch); fps=subprocess.run([red.FFB+r"\ffprobe.exe","-v","error","-select_streams","v","-show_entries","stream=r_frame_rate","-of","csv=p=0",str(p)],capture_output=True,text=True).stdout.strip().strip(",")
    return v,fps
def flows(v):
    out=[];prev=None
    for fr in v:
        im=fr[...,:3].astype(np.float32)
        if fr.shape[2]==4: a=fr[...,3:].astype(np.float32)/255; im=im*a+bg*(1-a)
        prev=dis.calc(clahe.apply(gray(im)),g0,None); f=prev.copy()
        out.append(smooth(f,9))
    o=np.stack(out); k=np.array([.25,.5,.25],np.float32); p=np.pad(o,((1,1),(0,0),(0,0),(0,0)),mode="edge")
    return p[:-2]*k[0]+p[1:-1]*k[1]+p[2:]*k[2]
PM=np.dstack([C*an[...,None],an*255]).astype(np.float32)
def dress(fr,f):
    mx,my=xx+f[...,0],yy+f[...,1]; w=cv2.remap(w0,mx,my,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)[...,None]
    pm=cv2.remap(PM,mx,my,cv2.INTER_CUBIC,borderMode=cv2.BORDER_REPLICATE); a=np.clip(pm[...,3:]/255,0,1); pm=np.clip(pm[...,:3],0,255)
    im=fr[...,:3].astype(np.float32)
    if fr.shape[2]==4:
        ao=fr[...,3:].astype(np.float32)/255; P=im*ao*(1-w)+pm*w; A2=ao*(1-w)+a*w
        return np.dstack([np.clip(np.where(A2>.02,P/np.maximum(A2,.02),pm),0,255),A2*255]).round().astype(np.uint8)
    return np.clip(im*(1-w)+(pm+(1-a)*bg)*w,0,255).round().astype(np.uint8)
def encode(fr,fps,out,src):
    webm=str(out).endswith(".webm"); out=Path(out); tmp=out.with_name("tmp_"+out.name)
    enc=(["-c:v","libvpx-vp9","-pix_fmt","yuva420p","-crf","36","-b:v","0","-row-mt","1","-deadline","good","-cpu-used","4","-g","240","-auto-alt-ref","0","-metadata:s:v:0","alpha_mode=1"] if webm
         else ["-c:v","libx264","-pix_fmt","yuv420p","-crf","23","-preset","medium","-g","240","-movflags","+faststart"])
    subprocess.run([FF,"-v","error","-y","-f","rawvideo","-pix_fmt","bgra" if webm else "bgr24","-s",f"{WD}x{H}","-r",fps,"-i","-"]+([] if webm else [])+["-an",*enc,str(tmp)],input=np.ascontiguousarray(fr).tobytes(),check=True)
    import os; os.replace(tmp,out)
def run(src,out,fl=None):
    v,fps=decode(src)
    if fl is None or len(fl)!=len(v): fl=flows(v)
    r=np.stack([dress(a,b) for a,b in zip(v,fl)]); encode(r,fps,out,src); return v,r,fl
if __name__=="__main__":
    import time; t=time.time(); v,r,fl=run(sys.argv[1],sys.argv[2]); print(Path(sys.argv[1]).name,len(v),"frames",round(time.time()-t,1),"s max flow",np.abs(fl[:,450:]).max().round(1))
    mag=np.abs(fl[:,420:470]).max((1,2,3)); i=sorted({0,len(v)//4,int(mag.argmax()),len(v)*3//4})
    k=np.array([225,240,245],np.float32)
    def sh(x):
        if x.shape[2]==3: return x
        a=x[...,3:]/255.; return (x[...,:3]*a+k*(1-a)).astype(np.uint8)
    cv2.imwrite(sys.argv[2]+".png",np.vstack([np.hstack([sh(v[j]) for j in i]),np.hstack([sh(r[j]) for j in i])]))
