"""Head track of card-space HeyGen clips: per frame the affine canonical(idle frame 0) -> frame, fitted on brows/nose/cheeks
(never the mouth) with DIS flow. t/tr_<name>.npy (N,2,3) + residual."""
import sys,numpy as np,cv2,time
from stream import reader
cv2.setNumThreads(3); D=r'D:\galaxy_toyota_bot\face\assets_red\prepared\clips_neha_lp\hg_%s.webm'
def gray(f): a=f[...,3:]/255.; return cv2.cvtColor((f[...,:3]*a+200*(1-a)).astype(np.uint8),cv2.COLOR_BGR2GRAY)
def canon():
    import os
    if not os.path.exists('t/canon.png'): cv2.imwrite('t/canon.png',next(reader(D%'idle',4,892,640)))
    return cv2.imread('t/canon.png',-1)
C=canon(); G0=gray(C); X0,Y0,X1,Y1=150,130,490,360          # box of the upper face (card px)
M=np.zeros((892,640),np.uint8); cv2.ellipse(M,(320,262),(112,92),0,0,360,255,-1); M[322:]=0
for x in (262,380): cv2.ellipse(M,(x,235),(34,14),0,0,360,0,-1)  # no eyes (blinks)
ys,xs=np.mgrid[Y0:Y1:4,X0:X1:4]; k=M[ys,xs]>0; P=np.stack([xs[k],ys[k]],1).astype(np.float32); H=np.hstack([P,np.ones((len(P),1),np.float32)])
dis=cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM)
def step(g,A):
    for it in range(3):
        w=cv2.warpAffine(g,A,(640,892),flags=cv2.INTER_LINEAR|cv2.WARP_INVERSE_MAP); f=dis.calc(G0[Y0:Y1,X0:X1].copy(),w[Y0:Y1,X0:X1].copy(),None)
        Q=P+f[(P[:,1]-Y0).astype(int),(P[:,0]-X0).astype(int)]; wt=np.ones(len(P))
        for _ in range(4):
            S=np.sqrt(wt)[:,None]; B=np.linalg.lstsq(H*S,Q*S,rcond=None)[0].T; r=np.linalg.norm(H@B.T-Q,axis=1); wt=1/(1+(r/1.5)**2)
        A=(np.vstack([A,[0,0,1]])@np.vstack([B,[0,0,1]]))[:2]
    return A,float(np.median(r))
def run(frames):
    A=np.array([[1,0,0],[0,1,0]],float); T=[]; R=[]
    for f in frames:
        A,r=step(gray(f),A); T.append(A); R.append(r)
    return np.array(T),np.array(R)
if __name__=='__main__':
    for n in sys.argv[1:]:
        t=time.time(); T,R=run(reader(D%n,4,892,640)); np.save(f't/tr_{n}.npy',T); c=T@np.array([316,322,1.])
        print(n,len(T),round(time.time()-t),'s resid med/p95',np.median(R).round(2),np.percentile(R,95).round(2),'nose range',np.ptp(c,axis=0).round(),'scale',np.sqrt(np.linalg.det(T[:,:,:2])).min().round(3),np.sqrt(np.linalg.det(T[:,:,:2])).max().round(3),flush=True)
