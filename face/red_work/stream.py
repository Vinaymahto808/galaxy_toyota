"""Streaming version of clips.py: three frames in memory, only the rows below Y0 are touched, webm + mp4 in one pass."""
import cv2,numpy as np,subprocess,os,threading
from pathlib import Path
import red
from red import FF,FFB,H,WD,bg,base
cv2.setNumThreads(2)
Y0=368; h=H-Y0; S=slice(Y0,H)
C,an,comp=red.still(); w0=red.blendmask(1)[S].copy(); Bg=bg[S].copy()
PM=np.dstack([C*an[...,None],an*255]).astype(np.float32)[S].copy()
gray=lambda x:cv2.cvtColor(np.clip(x,0,255).astype(np.uint8),cv2.COLOR_BGR2GRAY)
clahe=cv2.createCLAHE(4.0,(5,8)); g0=clahe.apply(gray(base[S]))
dis=cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM); dis.setVariationalRefinementIterations(5)
gx=cv2.Sobel(g0,cv2.CV_32F,1,0); gy=cv2.Sobel(g0,cv2.CV_32F,0,1); tex=cv2.GaussianBlur(gx*gx+gy*gy,(0,0),3)
tex=(tex/(tex+np.median(tex[132:]))*np.clip(red.Aold[S]*1.2-.2,0,1)+1e-3).astype(np.float32)
hs=lambda x:cv2.resize(x,(WD//2,h//2),interpolation=cv2.INTER_AREA)
tn=1/cv2.GaussianBlur(hs(tex),(0,0),4.5)[...,None]
yy,xx=np.mgrid[0:h,0:WD].astype(np.float32)
def flow(im):
    f=dis.calc(clahe.apply(gray(im)),g0,None); return cv2.GaussianBlur(hs(f*tex[...,None]),(0,0),4.5)*tn
def probe(p): return subprocess.run([FFB+r"\ffprobe.exe","-v","error","-select_streams","v","-show_entries","stream=r_frame_rate","-of","csv=p=0",str(p)],capture_output=True,text=True).stdout.strip().strip(",")
def reader(p,ch,hh=H,wd=WD):
    q=subprocess.Popen([FF,"-v","error"]+(["-c:v","libvpx-vp9"] if ch==4 else [])+["-i",str(p),"-f","rawvideo","-pix_fmt","bgra" if ch==4 else "bgr24","-"],stdout=subprocess.PIPE,bufsize=0)
    n=hh*wd*ch
    while True:
        b=bytearray()
        while len(b)<n:
            x=q.stdout.read(n-len(b))
            if not x: break
            b+=x
        if len(b)<n: q.wait(); return
        yield np.frombuffer(bytes(b),np.uint8).reshape(hh,wd,ch)
def writer(out,fps,wd=WD,hh=H):
    webm=str(out).endswith(".webm"); tmp=Path(out).with_name("tmp_"+Path(out).name)
    enc=(["-c:v","libvpx-vp9","-pix_fmt","yuva420p","-crf","36","-b:v","0","-row-mt","1","-threads","2","-deadline","good","-cpu-used","5","-g","240","-auto-alt-ref","0","-metadata:s:v:0","alpha_mode=1"] if webm
         else ["-c:v","libx264","-threads","2","-pix_fmt","yuv420p","-crf","23","-preset","medium","-g","240","-movflags","+faststart"])
    q=subprocess.Popen([FF,"-v","error","-y","-f","rawvideo","-pix_fmt","bgra" if webm else "bgr24","-s",f"{wd}x{hh}","-r",fps,"-i","-","-an",*enc,str(tmp)],stdin=subprocess.PIPE)
    q.tmp=tmp; q.out=Path(out); return q
def close(q):
    q.stdin.close()
    if q.wait(): raise RuntimeError("encode "+str(q.out))
    os.replace(q.tmp,q.out)
def dress(fr,f2):
    f=cv2.resize(f2,(WD,h),interpolation=cv2.INTER_LINEAR); mx,my=xx+f[...,0],yy+f[...,1]
    w=cv2.remap(w0,mx,my,1,borderMode=cv2.BORDER_REPLICATE)[...,None]; pm=cv2.remap(PM,mx,my,cv2.INTER_CUBIC,borderMode=cv2.BORDER_REPLICATE)
    a=np.clip(pm[...,3:]/255,0,1); pm=np.clip(pm[...,:3],0,255); im=fr[S][...,:3].astype(np.float32); o=fr.copy()
    if fr.shape[2]==4:
        ao=fr[S][...,3:].astype(np.float32)/255; P=im*ao*(1-w)+pm*w; A2=ao*(1-w)+a*w
        o[S]=np.dstack([np.clip(np.where(A2>.02,P/np.maximum(A2,.02),pm),0,255),A2*255]).round().astype(np.uint8)
    else: o[S]=np.clip(im*(1-w)+(pm+(1-a)*Bg)*w,0,255).round().astype(np.uint8)
    return o
def flat(f):
    a=f[...,3:].astype(np.float32)/255; return np.clip(f[...,:3]*a+bg*(1-a),0,255).round().astype(np.uint8)
def smooth3(frames,fl):
    """yield (frame, flow smoothed .25/.5/.25 in time)"""
    buf=[]
    for fr in frames:
        buf.append((fr,fl(fr)))
        if len(buf)==2: yield buf[0][0],.75*buf[0][1]+.25*buf[1][1]
        if len(buf)==3: yield buf[1][0],.25*buf[0][1]+.5*buf[1][1]+.25*buf[2][1]; buf.pop(0)
    if len(buf)==1: yield buf[0]
    else: yield buf[-1][0],.75*buf[-1][1]+.25*buf[-2][1]
def fl(fr):
    im=fr[S][...,:3].astype(np.float32)
    if fr.shape[2]==4: a=fr[S][...,3:].astype(np.float32)/255; im=im*a+Bg*(1-a)
    return flow(im)
def run(src,dst,mid=None):
    ch=4 if str(src).endswith(".webm") else 3; fps=probe(src); W=[writer(dst,fps)]+([writer(Path(dst).with_suffix(".mp4"),fps)] if ch==4 else []); n=0; mx=0
    for fr,f in smooth3(reader(src,ch),fl):
        o=dress(fr,f); W[0].stdin.write(o.tobytes()); mx=max(mx,float(np.abs(f).max()))
        if ch==4: p=flat(o); W[1].stdin.write(p.tobytes())
        else: p=o
        if mid and n==30: cv2.imwrite(str(mid),cv2.resize(p,(240,320),interpolation=cv2.INTER_AREA))
        n+=1
    for q in W: close(q)
    return n,mx
if __name__=="__main__":
    import sys,time; t=time.time(); print(run(sys.argv[1],sys.argv[2],"t/mid.jpg"),round(time.time()-t,1),"s")
