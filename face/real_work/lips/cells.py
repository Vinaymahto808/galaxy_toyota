import numpy as np,cv2
from extract import CA,NAMES,Z
import measure as M
from oldsim import HELD
# cell = the seated 300x250 crop (card 196,300,240,200) cut to card box BOX
def mask(full=True):
    yy,xx=np.mgrid[0:250,0:300].astype(np.float32); X=(xx+.5)/Z+196; Y=(yy+.5)/Z+300
    up=np.clip((Y-334)/15,0,1); hw=np.interp(Y,[330,350,385,430,450,475,500],[60,76,88,92,88,76,60]); sd=np.clip((hw-np.abs(X-316))/22,0,1); dn=np.clip((498-Y)/14,0,1)
    m=np.minimum(np.minimum(up,dn),1)*sd; return cv2.GaussianBlur(m*m*(3-2*m),(0,0),2.5)
MASK=mask()
BODY=np.ascontiguousarray(np.load(CA/'c_idle.npy',mmap_mode='r')[0]); SK=cv2.cvtColor(BODY,cv2.COLOR_BGR2LAB).astype(np.float32)
def skin(w,ref): l=cv2.cvtColor(w.clip(0,255).astype(np.uint8),cv2.COLOR_BGR2LAB).astype(np.float32); return (np.abs(l[...,0]-ref[0])<70)&(np.abs(l[...,1]-ref[1])<14)&(np.abs(l[...,2]-ref[2])<22)
REF=np.median(SK[60:80,60:240].reshape(-1,3),0)
def tone(w,body=BODY):
    """make the skin at the rim of the patch equal the body's, carried smoothly inward"""
    w=w.astype(np.float32); b=body.astype(np.float32); ok=(skin(w,REF)&skin(body,REF)&(MASK>.02)&(MASK<.75)); lip,_=M.lipmask(w.clip(0,255).astype(np.uint8)); ok&=cv2.dilate(lip,np.ones((15,15),np.uint8))==0; ok[int((428-300)*Z):int((482-300)*Z)]=False   # not where her chin line is: that moves
    sm=lambda a:cv2.resize(a,(75,62),interpolation=cv2.INTER_AREA); k=sm(ok.astype(np.float32)); d=sm(np.where(ok[...,None],b-w,0).astype(np.float32)); num=np.zeros_like(d); den=np.zeros_like(k)
    for s,a in ((2,1),(5,.15),(12.5,.02)): num+=a*cv2.GaussianBlur(d,(0,0),s); den+=a*cv2.GaussianBlur(k,(0,0),s)
    f=cv2.resize(num/(den[...,None]+.02),(300,250),interpolation=cv2.INTER_CUBIC)
    return np.clip(w+np.clip(f,-24,24),0,255)
def comp(w,body=BODY): m=MASK[...,None]; return (w*m+body*(1-m)).clip(0,255).astype(np.uint8)
def get(n,i): c=np.load(CA/f'c_{n}.npy',mmap_mode='r')[i]; m=np.load(CA/f'm_{n}.npy',mmap_mode='r')[i]; return M.shift(np.ascontiguousarray(c),m[0],m[1],cv2.INTER_CUBIC)
if __name__=='__main__':
    im=[]
    for i in (72,78,63,84,90,96,114,126,147,150,129,138): im.append(comp(tone(get('a0',i))))
    cv2.imwrite('cache/v1.jpg',np.vstack([np.hstack(im[r*6:r*6+6]) for r in range(2)]))
