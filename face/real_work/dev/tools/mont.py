"""mont.py run t0 [n step cols zoom] : strip of card crops every step s from t0 s after the first speaking frame"""
import sys,json,os,cv2,numpy as np
H=os.path.dirname(os.path.abspath(__file__)); r=sys.argv[1]; t0=float(sys.argv[2]); n=int(sys.argv[3]) if len(sys.argv)>3 else 24; st=float(sys.argv[4]) if len(sys.argv)>4 else .1; cols=int(sys.argv[5]) if len(sys.argv)>5 else 8; face=(sys.argv[6] if len(sys.argv)>6 else 'face')
d=json.load(open(f'{H}/runs/{r}/meta.json')); M=np.array(sorted(d['meta'],key=lambda a:a[1])); J=d['Q'][0]['J']; s=next(j[0] for j in J if j[1]); R=[]
ims=[int(M[np.argmin(np.abs(M[:,1]-(s+t0+k*st))),0]) for k in range(n)]
for k,i in enumerate(ims):
    im=cv2.imread(f'{H}/runs/{r}/{i:05d}.jpg'); z=im.shape[1]/ (900 if im.shape[1]%900==0 else im.shape[1]); x,y,w,h=[v*z for v in d['box']]
    c=im[int(y):int(y+h),int(x):int(x+w)] if face=='all' else im[int(max(0,y-.02*h)):int(y+.62*h),int(x+.14*w):int(x+.88*w)]; W=240 if cols>=8 else 1920//cols; c=cv2.resize(c,(W,int(W*c.shape[0]/c.shape[1])),interpolation=cv2.INTER_AREA if c.shape[1]>W else cv2.INTER_CUBIC)
    cv2.putText(c,f'{t0+k*st:.1f}',(4,14),0,.45,(0,0,255),1); R.append(c)
R+= [R[-1]*0]*(-len(R)%cols); cv2.imwrite(f'{H}/img/m_{r}.jpg',np.vstack([np.hstack(R[i:i+cols]) for i in range(0,len(R),cols)]))
