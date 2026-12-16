"""shape code per frame: s_<take>.npy = seated, light-normalised 28x28 Lab thumbnail of the lips+chin zone"""
import numpy as np,cv2
from extract import CA,NAMES
import measure as M
def thumb(w):                                     # w: seated 300x250 crop; zone card 244..388 x 338..490
    z=cv2.GaussianBlur(w[48:238,60:240],(0,0),2); l=cv2.cvtColor(cv2.resize(z,(30,32),interpolation=cv2.INTER_AREA),cv2.COLOR_BGR2LAB).astype(np.float32); s=cv2.cvtColor(np.median(w[56:72,60:240].reshape(-1,3),0)[None,None].astype(np.uint8),cv2.COLOR_BGR2LAB)[0,0].astype(np.float32); l-=s; l[...,0]*=.6; return l
if __name__=='__main__':
    for n in NAMES:
        if (CA/f's_{n}.npy').exists(): continue
        C=np.load(CA/f'c_{n}.npy',mmap_mode='r'); m=np.load(CA/f'm_{n}.npy'); np.save(CA/f's_{n}.npy',np.array([thumb(M.shift(np.ascontiguousarray(C[i]),m[i,0],m[i,1])) for i in range(len(m))],np.float32)); print(n,flush=True)
