"""test/venv python pts.py [clips]: eye corners, brows (face landmarks) and bindi (the dark red dot itself) of every take that has a track in hg_heads.json, head movement taken out, against the calm frame. -> img/pts.npz; pts2.py writes them into hg_heads.json"""
import sys,json,os; here=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,here); sys.path.insert(0,os.path.join(here,'../../test')); import facelib as F
from strip import *
import mediapipe as mp
RW=r'D:\galaxy_toyota_bot\face\red_work\t'; HJ=json.load(open(here+'/../hg_heads.json'))['t']; st=json.load(open(r'..\assets_red\prepared\clips_neha_lp\hg_steady.json')); X0,Y0=240,180
def track(n):
    if n in st: m=np.array(st[n]['m']); return np.stack([np.stack([m[:,0],m[:,2],m[:,4]],1),np.stack([m[:,1],m[:,3],m[:,5]],1)],1)
    return np.load(RW+rf"\tr_{'hd_' if n[0]=='a' else ''}{n}.npy")[:,:2,:3].astype(float)
def stream(n):
    p=subprocess.Popen([FF,'-v','error','-c:v','libvpx-vp9','-i',rf'..\assets_red\prepared\clips_neha_lp\hg_hd_{n}.webm','-vf','scale=640:892','-f','rawvideo','-pix_fmt','bgra','-'],stdout=subprocess.PIPE); N=640*892*4
    while True:
        q=p.stdout.read(N)
        if len(q)<N: break
        f=np.frombuffer(q,np.uint8).reshape(892,640,4); al=f[...,3:].astype(np.float32)/255; yield (f[...,:3]*al+np.array([170,175,170],np.float32)*(1-al)).astype(np.uint8)
    p.wait()
LM=[33,133,362,263,105,107,336,334,9,8]
def pts(f,T):
    c=np.ascontiguousarray(f[20:500,120:520,::-1]); r=F.lm().detect(mp.Image(image_format=mp.ImageFormat.SRGB,data=c))
    if not r.face_landmarks: return np.full((11,2),np.nan)
    P=np.array([[p.x*400+120,p.y*480+20] for p in r.face_landmarks[0]])[LM]; A=np.linalg.inv(T[:,:2]); P=(P-T[:,2])@A.T
    M=T.copy(); M[:,2]+=M[:,:2]@np.array([X0,float(Y0)]); g=cv2.warpAffine(f,M,(160,100),flags=cv2.INTER_CUBIC|cv2.WARP_INVERSE_MAP)[...,1].astype(np.float32); d=cv2.GaussianBlur(g,(0,0),6)-cv2.GaussianBlur(g,(0,0),1.6); x,y=P[5:7].mean(0)-[X0,Y0]
    x0,x1=int(x)-9,int(x)+10; y0,y1=max(0,int(y)-22),int(y)+14; w=d[y0:y1,x0:x1]; _,m,_,q=cv2.minMaxLoc(w); b=[q[0]+x0+X0,q[1]+y0+Y0] if m>12 else [np.nan]*2
    return np.vstack([P,b])
i0=pts(next(stream('idle')),track('idle')[0]); print('idle',i0.round(1).tolist()); out={'idle0':i0}
for n in sys.argv[1:] or [*HJ,'x_check','x_proud']:
    T=track(n); R=[pts(f,T[i]) for i,f in enumerate(stream(n)) if i%2==0 and i<len(T)]; R=np.array(R)-i0; out[n]=R; s=''
    if n in HJ:
        b=np.frombuffer(__import__('base64').b64decode(HJ[n]['b']),np.int8).reshape(-1,11,2)/6; m=min(len(b),(len(R)+1)//2); e=R[::2][:m]; e=np.stack([e[:,k] for k in (0,1,2,3,10)],1)-b[:m][:,[7,8,9,10,3]]; s=f"old-new |dy| median/p95 eyes {np.nanmedian(abs(e[:,:4,1])):.1f}/{np.nanpercentile(abs(e[:,:4,1]),95):.1f} bindi {np.nanmedian(abs(e[:,4,1])):.1f}/{np.nanpercentile(abs(e[:,4,1]),95):.1f} dx eyes {np.nanpercentile(abs(e[:,:4,0]),95):.1f} bindi {np.nanpercentile(abs(e[:,4,0]),95):.1f}"
    print(n,len(R),'missing',np.isnan(R).any((1,2)).mean().round(2),s,flush=True)
np.savez(here+'/img/pts.npz',**out)
