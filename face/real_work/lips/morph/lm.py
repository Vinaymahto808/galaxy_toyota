"""landmarks of every mouth picture: laid on her calm face, read with MediaPipe -> lm.npy (176, 478, 2) card px"""
import cv2,json,numpy as np,subprocess,mediapipe as mp
from mediapipe.tasks import python as mt; from mediapipe.tasks.python import vision as V
R='D:/galaxy_toyota_bot/face/'; P=R+'assets_red/prepared/clips_neha_lp/'
c=cv2.VideoCapture(P+'hg_hd_idle.webm'); ok,f=c.read(); h,w=f.shape[:2]; print(w,h)
for nm in('hg_steady.json','hg_bodies.json'):
    try: T=json.load(open(P+nm)); print(nm,list(T)[:14])
    except Exception as e: print(nm,e)
T=json.load(open(P+'hg_steady.json')) if __import__('os').path.exists(P+'hg_steady.json') else json.load(open(R+'assets_red/prepared/clips_neha_lp/hg_bodies.json'))
m=T['idle']['m'][0] if 'idle' in T else None; print(m)
Z=3; X0,Y0,WW,HH=140,110,360,420
s=w/640.; M=np.array([[m[0],m[2],m[4]],[m[1],m[3],m[5]],[0,0,1.]]) if m else np.eye(3)   # card -> frame
A=np.diag([s,s,1.])@M@np.array([[1/Z,0,X0],[0,1/Z,Y0],[0,0,1.]]); base=cv2.warpAffine(f,A[:2],(WW*Z,HH*Z),flags=cv2.INTER_CUBIC|cv2.WARP_INVERSE_MAP)
S=cv2.imread(R+'assets_red/path_b/mouths/neha_mouths_hd.webp',-1).astype(np.float32); bx=(221.6,332,188,168); L=V.FaceLandmarker.create_from_options(V.FaceLandmarkerOptions(base_options=mt.BaseOptions(model_asset_buffer=open(R+'real_work/test/face_landmarker.task','rb').read()),num_faces=1))
out=[]; vis=[]
for j in range(176):
    q=S[j//16*210:j//16*210+210,j%16*235:j%16*235+235]; x,y=round((bx[0]-X0)*Z),round((bx[1]-Y0)*Z); t=cv2.resize(q,(round(188*Z),round(168*Z)),interpolation=cv2.INTER_CUBIC).clip(0,255); b=base.astype(np.float32).copy(); a=t[...,3:]/255; r=b[y:y+t.shape[0],x:x+t.shape[1]]; r[:]=r*(1-a)+t[...,:3]*a; b=b.clip(0,255).astype(np.uint8)
    res=L.detect(mp.Image(image_format=mp.ImageFormat.SRGB,data=cv2.cvtColor(b,cv2.COLOR_BGR2RGB)))
    if not res.face_landmarks: print('none',j); out.append(np.full((478,2),np.nan)); continue
    p=np.array([[k.x*WW*Z,k.y*HH*Z] for k in res.face_landmarks[0]]); out.append(p/Z+[X0,Y0])
    if j in(0,3,4,6,9,14,22,27,38,46,58,91):
        for i in [78,191,80,81,82,13,312,311,310,415,308,95,88,178,87,14,317,402,318,324]: cv2.circle(b,tuple(int(v) for v in p[i]),2,(0,255,0),-1)
        for i in [61,185,40,39,37,0,267,269,270,409,291,146,91,181,84,17,314,405,321,375]: cv2.circle(b,tuple(int(v) for v in p[i]),2,(255,0,0),-1)
        for i in [152,148,176,149,150,136,172,377,400,378,379,365,397]: cv2.circle(b,tuple(int(v) for v in p[i]),3,(0,0,0),-1)
        vis.append(b[600:1230,230:860])
np.save('lm.npy',np.array(out,np.float32)); cv2.imwrite('vis.jpg',cv2.resize(np.vstack([np.hstack(vis[i:i+4]) for i in range(0,12,4)]),None,fx=.7,fy=.7))
