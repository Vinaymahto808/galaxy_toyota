"""test/venv: real turn (yaw), tilt and nod of every library take by face landmarks -> turn_<take>.npz ; depth of her calm face from the landmarks -> depth.npy (x,y,z in card px)"""
import sys,os; here=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,here+'/../../test'); import facelib as F,numpy as np,mediapipe as mp,cv2,subprocess
CL='D:/galaxy_toyota_bot/face/assets_red/prepared/clips_neha_lp/hg_hd_%s.webm'
def fr(n):   # 400x480 around the face, half the clip's own size is enough for angles
    q=subprocess.Popen([F.FF,'-v','error','-threads','2','-c:v','libvpx-vp9','-i',CL%n,'-vf','scale=640:892,crop=400:480:120:20','-f','rawvideo','-pix_fmt','bgra','-'],stdout=subprocess.PIPE); k=400*480*4
    while True:
        b=q.stdout.read(k)
        if len(b)<k: return
        f=np.frombuffer(b,np.uint8).reshape(480,400,4); o=f[...,:3].copy(); o[f[...,3]<40]=(170,175,170); yield o
def ang(f):
    r=F.lm().detect(mp.Image(image_format=mp.ImageFormat.SRGB,data=cv2.cvtColor(f,cv2.COLOR_BGR2RGB)))
    if not r.face_landmarks: return None,None
    M=r.facial_transformation_matrixes[0][:3,:3]; M=M/np.cbrt(np.linalg.det(M)); P=np.array([[p.x*400+120,p.y*480+20,p.z*400] for p in r.face_landmarks[0]]); e=P[263]-P[33]
    return (np.degrees(np.arctan2(M[0,2],M[2,2])),np.degrees(np.arctan2(e[1],e[0])),np.degrees(np.arcsin(np.clip(-M[1,2],-1,1)))),P
if not os.path.exists(here+'/depth.npy'): f=next(fr('idle')); a,P=ang(f); np.save(here+'/depth.npy',P); print('calm',np.round(a,1),'z nose/ears/chin',P[4,2].round(),P[234,2].round(),P[454,2].round(),P[152,2].round())
for n in ['a5','a7','a9','a0','a14','a27','a3','a29','a11','a16','a2']:
    o=here+f'/turn_{n}.npy'
    if os.path.exists(o): continue
    R=[]
    for i,f in enumerate(fr(n)):
        if i%2==0: a,_=ang(f); R.append(a or (np.nan,)*3)
    R=np.array(R,float); np.save(o,R); print(n,len(R),'yaw p5/50/95',np.nanpercentile(R[:,0],[5,50,95]).round(1),'roll',np.nanpercentile(R[:,1],[5,50,95]).round(1),flush=True)
