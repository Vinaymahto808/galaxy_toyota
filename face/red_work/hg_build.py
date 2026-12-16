"""HeyGen reaction clips -> the card's own frame (2026-12-12). Canvas 640x892 = portrait x 0..640, y -40..852, VP9 + alpha.
Sides (the HeyGen frame ends at x 3 / 617) continue in her still. Also crown.webp: the hair above the portrait's cut top."""
import cv2,numpy as np,subprocess,json,sys,glob,os
from pathlib import Path
from stream import FF,writer,close
R=Path(r'D:\galaxy_toyota_bot\face'); SRC=R/'heygen_clips/final'; OUT=R/'assets_red/prepared/clips_neha_lp'; OUT.mkdir(exist_ok=True)
A=np.load('t/A_hg.npy'); A=A.copy(); A[1,2]+=40; W,H=640,892
still=cv2.imread(str(R/'assets_red/path_b/mouths/base_alpha.webp'),-1).astype(np.float32); S=np.zeros((H,W,4),np.float32); S[40:]=still
x=np.arange(W,dtype=np.float32); side=np.clip((x-8)/22,0,1)*np.clip((612-x)/22,0,1); side=(side*side*(3-2*side))[None,:,None]
k=1080/614; A2=A.copy(); A2[:,:2]*=k; A2[:,2]+=A[:,0]*(.5*k-.5)+A[:,1]*(.5*k-.5); w_,h_=614,1092
def frames(p):   # ffmpeg scales (premultiplied), so python only moves 614x1092 frames
    q=subprocess.Popen([FF,'-v','error','-c:v','libvpx-vp9','-i',str(p),'-vf',f'format=gbrap,premultiply=inplace=1,scale={w_}:{h_}:flags=area,format=bgra','-f','rawvideo','-'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL); n=w_*h_*4
    while True:
        b=q.stdout.read(n)
        if len(b)<n: q.wait(); return
        yield np.frombuffer(b,np.uint8).reshape(h_,w_,4)
SP=S.copy(); SP[...,:3]*=SP[...,3:]/255; SPs=SP*(1-side)
def card(f):
    w=cv2.warpAffine(f,A2,(W,H),flags=cv2.INTER_LINEAR).astype(np.float32)
    o=w*side+SPs; a=o[...,3:]; c=np.where(a>1,o[...,:3]*255/np.maximum(a,1),0); return np.dstack([np.clip(c,0,255),a]).round().astype(np.uint8)
if __name__=='__main__':
    if not (R/'assets_red/path_b/mouths/crown.webp').exists() or 'crown' in sys.argv:
        f=card(next(frames(SRC/'n_idle.webm'))); c=f[:76].astype(np.float32); y=np.arange(76,dtype=np.float32); r=np.clip((70-y)/26,0,1)[:,None]
        st=still[0:36]; hd=c[40:76]; m=(st[...,3]>250)&(hd[...,3]>250); g=(st[...,:3][m].mean(0)+1)/(hd[...,:3][m].mean(0)+1); print('crown tone',g); c[...,:3]=np.clip(c[...,:3]*g,0,255); c[...,3]*=r
        cv2.imwrite(str(R/'assets_red/path_b/mouths/crown.webp'),c.round().astype(np.uint8),[cv2.IMWRITE_WEBP_QUALITY,92])
    for p in sorted(SRC.glob('n_*.webm')):
        n=p.stem[2:]; o=OUT/('hg_'+n+'.webm')
        if o.exists(): continue
        w=writer(o,'25',W,H); k=0; buf=[]
        for f in frames(p):
            c=card(f); w.stdin.write(c.tobytes()); k+=1
            if n=='idle': buf.append(cv2.imencode('.png',c)[1])
        if n=='idle':                                       # forward + backward: a loop without a jump
            for b in buf[-2:0:-1]: w.stdin.write(cv2.imdecode(b,-1).tobytes())
        close(w); print(n,k,o.stat().st_size//1024,'KB',flush=True)
