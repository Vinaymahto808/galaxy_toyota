"""seam quality of every candidate frame: cache/q_<take>.npy = [rim error after tone match, non-skin in the rim, sharpness of the lips, mouth centre]"""
from cells import *
import time
if __name__=='__main__':
    b=BODY.astype(np.float32); rim=(MASK>.08)&(MASK<.92)
    for n in NAMES:
        if n in HELD or n=='idle' or (CA/f'q_{n}.npy').exists(): continue
        t=time.time(); C=np.load(CA/f'c_{n}.npy',mmap_mode='r'); m=np.load(CA/f'm_{n}.npy'); R=[]
        for i in range(len(m)):
            if m[i,15]<.62 or np.isnan(m[i]).any() or not np.abs((m[i,2]+m[i,3])/2-316)<7: R.append([99,1,0,0]); continue
            w=M.shift(np.ascontiguousarray(C[i]),m[i,0],m[i,1]); sk=skin(w,REF); ns=(~sk&rim&(np.mgrid[0:250,0:300][0]>60)).sum()/rim.sum(); z=tone(w) if ns<.12 else w.astype(np.float32); g=cv2.cvtColor(w[90:170,90:210],cv2.COLOR_BGR2GRAY)
            R.append([np.abs(cv2.GaussianBlur(z,(0,0),2)-cv2.GaussianBlur(b,(0,0),2)).mean(2)[rim].mean(),ns,cv2.Laplacian(g,cv2.CV_32F).std(),(m[i,2]+m[i,3])/2])
        R=np.array(R,np.float32); np.save(CA/f'q_{n}.npy',R); print(n,(R[:,0]<99).mean().round(2),np.percentile(R[R[:,0]<99,0],[10,50,90]).round(1),round(time.time()-t),'s',flush=True)
