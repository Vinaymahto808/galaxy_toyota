import numpy as np,cv2,sys
from stream import reader
n=sys.argv[1]; T=np.load(f't/tr_{n}.npy'); S=[cv2.imread('t/canon.png')[90:480,150:490]]; st=max(1,len(T)//23)
for i,f in enumerate(reader(rf'..\assets_red\prepared\clips_neha_lp\hg_{n}.webm',4,892,640)):
    if i%st==3%st:
        w=cv2.warpAffine(f[...,:3],T[i],(640,892),flags=cv2.INTER_LINEAR|cv2.WARP_INVERSE_MAP)[90:480,150:490].copy(); cv2.putText(w,str(i),(8,380),0,.9,(0,255,0),2); S.append(w)
S=S[:24]; S=[cv2.resize(s,(218,250)) for s in S]+[np.zeros((250,218,3),np.uint8)]*(24-len(S[:24]))
for s in S: cv2.line(s,(0,147),(218,147),(0,255,255),1)
cv2.imwrite('t/stab.jpg',np.vstack([np.hstack(S[k:k+8]) for k in (0,8,16)]))
