"""side by side, same audio: filmed | today's live pipeline | new lips (both on the silent closed-mouth idle body)"""
import sys,json,subprocess,pickle,numpy as np,cv2
from tune import *
from sprite import BOX,COL
CL=FACE_=__import__('oldsim').FACE/'assets_red/prepared/clips_neha_lp'; W,H=800,1115
def rd(n,hh=1114):
    q=subprocess.Popen(['ffmpeg','-v','error','-threads','1','-c:v','libvpx-vp9','-i',str(CL/f'hg_hd_{n}.webm'),'-vf',f'scale={W}:{hh}','-f','rawvideo','-pix_fmt','bgra','-'],stdout=subprocess.PIPE); k=W*hh*4
    while True:
        b=q.stdout.read(k)
        if len(b)<k: q.wait(); return
        yield np.frombuffer(b,np.uint8).reshape(hh,W,4)
CR=(slice(60,700),slice(80,720))
def flat(f): a=f[...,3:]/255.; return (f[...,:3]*a+np.array([176,180,182])*(1-a)).astype(np.float32)
ST=json.load(open(CL/'hg_steady.json')); SI=ST['idle']
OLD=cv2.imread(str(FACE_.parents[1]/'path_b/mouths/hg_mouths_hd.webp'),-1).astype(np.float32); NEW=cv2.imread('neha_mouths_hd.webp',-1).astype(np.float32)
def put(bg,cell,box,m):
    h,w=cell.shape[:2]; S=np.array([[box[2]/w,0,box[0]+(.5*box[2]/w-.5*0)],[0,box[3]/h,box[1]+.5*box[3]/h],[0,0,1.]]); M=np.array([[m[0],m[2],m[4]],[m[1],m[3],m[5]],[0,0,1.]]); D=np.array([[1.25,0,-.5],[0,1.25,-.5],[0,0,1.]])@M@S
    D[0,2]-=CR[1].start; D[1,2]-=CR[0].start; p=cell.copy(); p[...,:3]*=p[...,3:]/255; q=cv2.warpAffine(p,D[:2],(640,640),flags=cv2.INTER_LINEAR); a=q[...,3:]/255; return bg*(1-a)+q[...,:3]
def make(n,prm=P,out=None,pred=None,fps=50,k=3,still=None):
    d=np.load(CA/f'old_{n}.npz'); R=pred or dict(np.load(CA/'p_eval.npz')); z,c=split(R[n])[k]; m,g=CAL[k]; q=decode(z,c,D,closed,m,g,prm,sil=feats(n)[:,NB]); lead=LEADS[k]; idle=[flat(f[CR]).astype(np.uint8) for f,_ in zip(rd('idle'),range(150))]; N=len(phys(n)); out=out or f'cmp_{n}.mp4'
    w=subprocess.Popen(['ffmpeg','-v','error','-y','-f','rawvideo','-pix_fmt','bgr24','-s','1440x480','-r',str(fps),'-i','-','-i',str(__import__('oldsim').AUD/f'{n}.mp3'),'-c:v','libx264','-crf','20','-preset','veryfast','-pix_fmt','yuv420p','-c:a','aac','-shortest',out],stdin=subprocess.PIPE); keep=[]
    for i,f in enumerate(rd(n)):
        if i>=N: break
        real=flat(f[CR])
        for s in range(fps//25):
            t=(i+s*25/fps)/25; b=int(t*25)%len(idle); s0=SI.get('s',0); b=max(b,s0); M=SI['m'][b]; j=min(len(d['t'])-1,int(t*60)); co,ro=d['cell'][j]; old=put(idle[b],OLD[ro*176:ro*176+176,co*210:co*210+210],(232,329.6,168,140.8),M)
            h=min(len(q)-1,max(0,int((t+lead)/.02)-1)); e=q[h]; new=put(idle[b],NEW[e//COL*210:e//COL*210+210,e%COL*235:e%COL*235+235],BOX,M)
            F=np.hstack([cv2.resize(x,(480,480),interpolation=cv2.INTER_AREA) for x in (real,old,new)]).clip(0,255).astype(np.uint8)
            for x,tx in ((8,'filmed'),(488,'live today'),(968,'new lips')): cv2.putText(F,tx,(x,20),0,.55,(40,40,40),1,cv2.LINE_AA)
            w.stdin.write(F.tobytes())
            if s==0: keep.append(F)
    w.stdin.close(); w.wait(); return keep
def sheet(keep,a,step,nn,fn,cw=(120,360,200,440)):
    x0,x1,y0,y1=cw; r=[np.hstack([cv2.resize(keep[a+i*step][y0:y1,480*c+x0:480*c+x1],(180,180),interpolation=cv2.INTER_AREA) for i in range(nn)]) for c in range(3)]; return np.vstack(r)
if __name__=='__main__':
    n=sys.argv[1]; K=make(n); pickle.dump(None,open(CA/'x','wb')); cv2.imwrite('cache/sheet.jpg',np.vstack([sheet(K,a,2,12,None) for a in (60,84,160)]))
