"""Split card (2026-12-12): transparent versions of her still and of the ready talk videos, so the showroom shows behind
her. Matte = the portrait's own matte moved with the frame's motion; colour un-mixed from the known cream backdrop."""
import cv2,numpy as np,json
from stream import reader,writer,close,probe
from red import A1,bg,H,WD
T=A1/"prepared/talk_videos"; M=A1/"path_b/mouths"
fp=cv2.imread(str(A1/"prepared/face.png"),-1); assert fp.shape==(H,WD,4)
base=cv2.imread(str(M/"base.webp"))[...,:3]
a0=fp[...,3].astype(np.float32)/255; e=np.abs(fp[...,:3]*a0[...,None]+bg*(1-a0[...,None])-base).mean(); print("still check",e); assert e<4
cv2.imwrite(str(M/"base_alpha.webp"),fp,[cv2.IMWRITE_WEBP_QUALITY,90])
dis=cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM); g0=cv2.cvtColor(base,6); yy,xx=np.mgrid[0:H,0:WD].astype(np.float32)
def cut(im):
    f=cv2.GaussianBlur(dis.calc(cv2.cvtColor(im,6),g0,None),(0,0),5)
    a=np.clip(cv2.remap(a0,xx+f[...,0],yy+f[...,1],1,borderMode=cv2.BORDER_REPLICATE),0,1)
    d=np.abs(im-bg).max(2); a=np.where((a<.9)&(d<9),a*d/9,a)[...,None]      # pure backdrop in the soft edge
    c=np.where(a>.02,(im-(1-a)*bg)/np.maximum(a,.06),im)
    return np.dstack([np.clip(c,0,255),a*255]).round().astype(np.uint8)
if __name__=="__main__":
    ix=json.loads((T/"index.json").read_text("utf8")); sh=[]
    for k,v in ix.items():
        o=T/v["f"].replace(".mp4",".webm"); w=writer(o,probe(T/v["f"])); n=0
        for fr in reader(T/v["f"],3):
            c=cut(fr); w.stdin.write(c.tobytes()); n+=1
            if n==25: al=c[...,3:]/255.; sh.append((c[...,:3]*al+np.array([120,160,90])*(1-al)).astype(np.uint8))
        close(w); v["a"]=o.name; print(k[:30],n,o.stat().st_size//1024,"KB",flush=True)
    (T/"index.json").write_text(json.dumps(ix,ensure_ascii=False,indent=1),"utf8"); cv2.imwrite(str(A1.parent/"red_work/t/ta.jpg"),np.hstack(sh))
