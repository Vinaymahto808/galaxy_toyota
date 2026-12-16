import numpy as np,cv2,sys
from stream import reader
n=sys.argv[1]; T=np.load(f't/tr_{n}.npy'); C=cv2.imread('t/canon.png'); tp=C[292:340,280:352]; R=[]
for i,f in enumerate(reader(rf'..\assets_red\prepared\clips_neha_lp\hg_{n}.webm',4,892,640)):
    w=cv2.warpAffine(f[...,:3],T[i],(640,892),flags=cv2.INTER_LINEAR|cv2.WARP_INVERSE_MAP)
    r=cv2.matchTemplate(w[272:360,262:370],tp,cv2.TM_CCOEFF_NORMED); _,v,_,p=cv2.minMaxLoc(r); R.append((i,p[0]-18,p[1]-20,round(v,2),w[300:500,200:440].copy()))
ok=[r for r in R if abs(r[2])<=4 and abs(r[1])<=3]; print(len(ok),'of',len(R))
ok=ok[::max(1,len(ok)//70)][:70]; S=[]
for i,dx,dy,v,c in ok: c=cv2.resize(c,(168,140)); cv2.putText(c,f'{i} {dy}',(3,136),0,.45,(0,255,0),1); S.append(c)
while len(S)%10: S.append(S[0]*0)
cv2.imwrite('t/pick.jpg',np.vstack([np.hstack(S[k:k+10]) for k in range(0,len(S),10)]))
