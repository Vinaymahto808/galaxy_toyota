import cv2,numpy as np
cap=cv2.VideoCapture(r'..\heygen_clips\welcome_test.mp4'); print(cap.get(5),cap.get(7)); base=cv2.imread(r'..\assets_red\path_b\mouths\base.webp')
g0=cv2.cvtColor(base,6); s=cv2.SIFT_create(4000); m=np.zeros_like(g0); m[90:330,200:450]=255; k0,d0=s.detectAndCompute(g0,m); bf=cv2.BFMatcher(); M=None; st=[]
i=0
while True:
    ok,im=cap.read()
    if not ok: break
    h,w=im.shape[:2]; sm=im
    k,d=s.detectAndCompute(cv2.cvtColor(sm,6)[200:1000],None)
    if d is None: i+=1; continue
    q=[a for a,b in bf.knnMatch(d0,d,k=2) if a.distance<.75*b.distance]
    A=None
    if len(q)>8:
        A,inl=cv2.estimateAffinePartial2D(np.float32([k0[a.queryIdx].pt for a in q]),np.float32([(k[a.trainIdx].pt[0],k[a.trainIdx].pt[1]+200) for a in q]),ransacReprojThreshold=4)
    if A is not None:
        wz=cv2.warpAffine(im,A,(640,852),flags=cv2.INTER_AREA|cv2.WARP_INVERSE_MAP); np_c=wz[185:260,225:417].copy(); dark=cv2.cvtColor(np_c,6)[20:55]; st.append((i,np_c,wz))
    i+=1
print(len(st)); np.save('t/hb_idx.npy',[x[0] for x in st]); np.save('t/hb.npy',np.array([x[2][150:300] for x in st]))
t=[]
for j,c,_ in st[::4]: c=c.copy(); cv2.putText(c,str(j),(2,12),0,.4,(0,0,255),1); t.append(c)
while len(t)%9: t.append(t[0]*0)
cv2.imwrite('t/hb.png',np.vstack([np.hstack(t[k:k+9]) for k in range(0,len(t),9)]))
