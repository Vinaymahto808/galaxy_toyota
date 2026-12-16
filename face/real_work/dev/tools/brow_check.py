from lids import frames
from strip import here
import json,base64,numpy as np,cv2
J=json.load(open(here+'/../hg_real.json')); P=J['bp']; R=[]
for n in ['x_friendly','x_explaining','x_curious','x_concerned','x_check']:
    B=np.frombuffer(base64.b64decode(J['brow'][n]),np.int8).reshape(-1,11,2)/8; F=[f.copy() for f in frames(n)]; c=[]
    for i in np.linspace(0,len(B)-1,6).astype(int):
        f=F[min(2*i,len(F)-1)]
        for k,(x,y) in enumerate(P): cv2.circle(f,(int(round(x+B[i,k,0]-120)),int(round(y+B[i,k,1]-120))),2,(0,255,0) if k<7 else (255,0,0),-1)
        c.append(f[60:200,60:330])
    R.append(np.hstack(c))
cv2.imwrite(here+'/img/brow.jpg',np.vstack(R))
