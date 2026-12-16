# upper row: as live now (old and new lips dissolved); lower row: the new way
from mouthof import *
J=json.load(open('cover_sim.json')); rows=[]; sm3=lambda x:np.clip((x-.3)/.28,0,1)**2*(3-2*np.clip((x-.3)/.28,0,1))
def rd(n):
    v=cv2.VideoCapture(CL+'hg_hd_'+n+'.webm'); F=[]
    while 1:
        ok,im=v.read()
        if not ok: return F
        F.append(im)
I=rd('idle'); crop=lambda a:cv2.resize(a[14:130,28:160],None,fx=1.15,fy=1.15)
C1=C[1]; 
for s in J:
    F=rd(s['n']); up=[];dn=[]
    for k,(f,xf,c,x,y,on,ms) in enumerate(s['S']):
        if k>1 and k%2 and not s['h']: continue
        p=look(F[f],s['n'],f); o=look(I[100],'idle',100)
        if s['h']: a=min(1,ms/90); t=p; old=p*(1-A[1]*a)+RGB[1]*A[1]*a
        else: q=sm3(xf); t=o*(1-q)+p*q; old=t
        M=np.float32([[1,0,x],[0,1,y]]); al=cv2.warpAffine(A[c][...,0],M,(gw,gh))[...,None]; z=cv2.warpAffine(RGB[c],M,(gw,gh),borderMode=cv2.BORDER_REPLICATE); new=t*(1-al)+z*al if on else t
        a,b=crop(old),crop(new); cv2.putText(b,f"{ms}ms {'cell '+str(c) if on else 'film'}",(2,10),0,.34,(0,0,255),1); cv2.putText(a,s['n'],(2,10),0,.34,(0,0,255),1); up.append(a); dn.append(b)
    rows+=[np.hstack(up[:16]),np.hstack(dn[:16])]
w=max(r.shape[1] for r in rows); cv2.imwrite(sys.argv[1],np.vstack([np.pad(r,((0,0),(0,w-r.shape[1]),(0,0))) for r in rows]),[1,88])
