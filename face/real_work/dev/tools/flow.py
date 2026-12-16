"""How the whole picture moves when her head moves: optical flow idle frame 0 -> filmed frame on a 16 px grid, for many filmed frames. -> flow.npz"""
from strip import *
import time
cv2.setNumThreads(2); D=r'..\assets_red\prepared\clips_neha_lp\hg_hd_%s.webm'
gx,gy=np.arange(0,641,16),np.arange(4,893,16); XX,YY=np.meshgrid(gx,gy)
clahe=cv2.createCLAHE(3.,(6,8)); dis=cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM); dis.setFinestScale(1)
def gr(f): a=f[...,3:]/255.; return clahe.apply(cv2.cvtColor((f[...,:3]*a+235*(1-a)).astype(np.uint8),cv2.COLOR_BGR2GRAY))
def frames(n,st):
    q=subprocess.Popen([FF,'-v','error','-c:v','libvpx-vp9','-i',D%n,'-vf',f"select='not(mod(n\\,{st}))',scale=320:446",'-fps_mode','passthrough','-f','rawvideo','-pix_fmt','bgra','-'],stdout=subprocess.PIPE); k=320*446*4
    while True:
        b=q.stdout.read(k)
        if len(b)<k: return
        yield np.frombuffer(b,np.uint8).reshape(446,320,4)
if __name__=='__main__':
    G0=gr(next(frames('idle',1000))); yy,xx=np.mgrid[0:446,0:320].astype(np.float32); O=[];R=[];C=[];N=[]; st=4
    for n in sys.argv[1:]:
        T=np.load(f"t/tr_{'hd_' if n[0]=='a' else ''}{n}.npy"); L=np.load(f't/lab_{n}.npy'); t=time.time(); k=0
        for i,f in enumerate(frames(n,st)):
            j=i*st
            if j>=min(len(T),len(L)): break
            g=gr(f); fl=dis.calc(G0,g,None); bk=dis.calc(g,G0,None)
            e=np.hypot(*(np.moveaxis(fl+cv2.remap(bk,xx+fl[...,0],yy+fl[...,1],1),2,0)))         # there and back: how sure
            fb=cv2.blur(fl,(7,7)); cf=cv2.blur(np.exp(-(e/1.)**2).astype(np.float32),(7,7))
            ix,iy=np.minimum(gx//2,319),np.minimum(gy//2,445); O.append(2*fb[np.ix_(iy,ix)]); C.append(cf[np.ix_(iy,ix)]); R.append(np.r_[T[j].ravel(),L[j]]); N.append((n,j)); k+=1
        print(n,k,round(time.time()-t),'s',flush=True)
    np.savez(here+'/flow.npz',O=np.array(O,np.float32),C=np.array(C,np.float32),R=np.array(R),gx=gx,gy=gy,N=np.array(N))
