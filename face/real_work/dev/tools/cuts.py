# python cuts.py <out>: sheets of the card, one picture about every 0.06 s
import sys,json,cv2,numpy as np,os
d=os.path.join(os.path.dirname(os.path.abspath(__file__)),'runs',sys.argv[1])
for n in ('greet','film','live'):
    if not os.path.exists(f'{d}/{n}.json'): continue
    J=json.load(open(f'{d}/{n}.json')); bx=J['bx']; L=[]; last=-1
    for f,t in J['M']:
        if t-last<.055 or t>1.95: continue
        last=t; im=cv2.imread(f'{d}/{f}'); k=im.shape[1]/J['w']; x,y,w,h=[int(v*k) for v in bx]; x0,y0=max(0,x),max(0,y); c=im[y0:min(im.shape[0],y+int(h*.6)),x0:x+w]; c=cv2.resize(c,(230,int(230*c.shape[0]/c.shape[1]))); cv2.putText(c,'%.2f'%t,(3,14),0,.45,(0,0,255),1); L.append(c)
    m=max(c.shape[0] for c in L); L=[cv2.copyMakeBorder(c,0,m-c.shape[0],0,0,0) for c in L]
    while len(L)%8: L.append(np.zeros_like(L[0]))
    cv2.imwrite(f'{d}/{n}_sheet.jpg',np.vstack([np.hstack(L[i:i+8]) for i in range(0,len(L),8)]),[1,88]); print(n,len(L),m)
