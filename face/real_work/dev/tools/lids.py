"""Eye opening per frame (px of dark iris/lash height in the iris columns, head pose undone) for bodies and takes -> lids.npz; strip of crops"""
from strip import *
import json
D=r'..\assets_red\prepared\clips_neha_lp\hg_hd_%s.webm'; J=json.load(open(r'..\assets_red\prepared\clips_neha_lp\hg_steady.json')); J.update(json.load(open(r'..\assets_red\prepared\clips_neha_lp\hg_bodies.json')))
def track(n):
    if n in J: m=np.array(J[n]['m']); return np.stack([np.stack([m[:,0],m[:,2],m[:,4]],1),np.stack([m[:,1],m[:,3],m[:,5]],1)],1)
    return np.load(f"t/tr_{'hd_' if n[0]=='a' else ''}{n}.npy")
def frames(n):
    q=subprocess.Popen([FF,'-v','error','-c:v','libvpx-vp9','-i',D%n,'-vf','scale=640:892,crop=400:300:120:120','-f','rawvideo','-pix_fmt','bgr24','-'],stdout=subprocess.PIPE); k=400*300*3
    while True:
        b=q.stdout.read(k)
        if len(b)<k: return
        yield np.frombuffer(b,np.uint8).reshape(300,400,3)
def run(n):
    T=track(n); O=[];C=[]
    for i,f in enumerate(frames(n)):
        if i>=len(T): break
        M=T[i].copy(); M[:,2]+=M[:,:2]@np.array([200,220.])-np.array([120,120]); w=cv2.warpAffine(f,M,(240,90),flags=cv2.INTER_LINEAR|cv2.WARP_INVERSE_MAP)  # card 200..440 x 220..310
        g=cv2.cvtColor(w,cv2.COLOR_BGR2GRAY).astype(float); v=[]
        for cx in (63,177): b=g[28:68,cx-9:cx+10]; v.append((b<95).sum(0).mean())
        O.append(np.mean(v)); C.append(w)
    return np.array(O),C
if __name__=='__main__':
    R={}
    for n in sys.argv[1:]:
        o,C=run(n); R[n]=o; print(n,len(o),'open p10/50/90',np.percentile(o,[10,50,90]).round(1),'min',o.min().round(1),flush=True); cv2.imwrite(here+f'/img/eye_{n}.jpg',np.vstack([np.hstack([cv2.putText(C[i].copy(),f'{i}:{o[i]:.0f}',(4,86),0,.45,(255,255,255),1) for i in range(k,k+8)]) for k in range(0,min(len(C),160)-7,8)]))
    np.savez(here+'/lids.npz',**R)
