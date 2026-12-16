"""Expression bodies (2026-12-15, owner: "audio nahi, bas expression; chhote webm clips; har jawab cover"). Each is 2-4 s cut out of one of her HeyGen
takes, its own mouth covered by her closed one (the live lips lie on it, split_hg.js), played forward + backward so that it loops without a jump.
  python xb_build.py [name ...]   -> clips_neha_lp/hg_{hd,lo}_x_<name>.webm (no sound) + hg_bodies.json (head track)"""
import sys,json,subprocess,os; from trk import *; import hd_build as HB
from hd_build import frames,card,SRC,OUT,FF,writer; import stream
#        source take, window (frames) to look in, shortest / longest cut
B={'concerned':('k_sorry',118,212,60,95),'apologetic':('k_sorry',176,232,40,60),'reassuring':('a30',10,140,60,95),'explaining':('k_explain2',10,150,60,95),
   'friendly':('q_talk2',20,140,60,95),'enthusiastic':('a9',15,150,60,95),'proud':('a5',15,150,60,95),'happy':('q_happy',110,245,60,95),
   'curious':('x_curious',90,136,36,46),'serious':('x_serious',15,130,50,95),'check':('x_check',15,108,50,90)}
G=cv2.imread(str(OUT.parent.parent/'path_b/mouths/hg_mouths_hd.webp'),-1).astype(np.float32); Z=1.25; Zm=np.diag([Z,Z,1.]); Zi=np.diag([1/Z,1/Z,1.]); Q=np.array([[.8,0,232],[0,.8,329.6],[0,0,1]])
c0=G[176:352,0:210].copy(); c0[...,:3]*=c0[...,3:]/255
def shut(f,A):
    M=(Zm@np.vstack([A,[0,0,1]])@Q)[:2]; w=cv2.warpAffine(c0,M,(f.shape[1],f.shape[0]),flags=cv2.INTER_LINEAR); o=f.astype(np.float32); o[...,:3]=o[...,:3]*(1-w[...,3:]/255)+w[...,:3]; return o.clip(0,255).astype(np.uint8)
def smooth(T): P=np.pad(T,((1,1),(0,0),(0,0)),'edge'); return .2*P[:-2]+.6*P[1:-1]+.2*P[2:]
def pick(T,a,b,lo,hi):
    c=T@np.array([316,400,1.])-[316,400]; b=min(b,len(T)-1); v=np.r_[0,np.hypot(*np.diff(c,axis=0).T)]; v=np.convolve(v,[.25,.5,.25],'same'); d=np.hypot(*c.T); best=None
    for s in range(a,b-lo):
        for e in range(s+lo,min(b,s+hi)+1):
            k=d[s]*1.2+v[s]*4+v[e]*4+np.percentile(v[s:e],95)*3+d[s:e].max()*.4-(e-s)*.12
            if best is None or k<best[0]: best=(k,s,e,d[s],v[s:e].max(),d[s:e].max())
    return best
def main(names):
    J=OUT/'hg_bodies.json'; out=json.load(open(J)) if J.exists() else {}
    for n in names:
        src,a,b,lo,hi=B[n]
        if not (SRC/f'n_{src}.webm').exists() or not os.path.exists(f't/trx_{src}.npy'): print(n,'not ready'); continue
        T=smooth(np.load(f't/trx_{src}.npy')); k,s,e,ds,vm,dm=pick(T,a,b,lo,hi); order=list(range(s,e+1))+list(range(e-1,s,-1)); F=[]
        for i,f in enumerate(frames(SRC/f'n_{src}.webm')):
            if i>e: break
            if i>=s: F.append(cv2.imencode('.png',shut(card(f),T[i]),[cv2.IMWRITE_PNG_COMPRESSION,1])[1])
        hd=OUT/f'hg_hd_x_{n}.webm'; w=writer(hd,'41','25')
        for i in order: w.stdin.write(cv2.imdecode(F[i-s],-1).tobytes())
        stream.close(w)
        lo_=OUT/f'hg_lo_x_{n}.webm'; subprocess.run([FF,'-v','error','-y','-c:v','libvpx-vp9','-i',str(hd),'-an','-vf','scale=480:670:flags=lanczos','-c:v','libvpx-vp9','-pix_fmt','yuva420p','-crf','55','-b:v','0','-row-mt','1','-threads','4','-deadline','good','-cpu-used','3','-g','25','-auto-alt-ref','0','-cues_to_front','1','-metadata:s:v:0','alpha_mode=1',str(lo_)],check=True)
        out['x_'+n]={'s':0,'m':[[round(float(x),4) for x in (A[0,0],A[1,0],A[0,1],A[1,1],A[0,2],A[1,2])] for A in T[order]]}
        json.dump(out,open(J,'w'),separators=(',',':')); ix=np.linspace(0,len(F)-1,8).astype(int)
        cv2.imwrite(f't/xb_{n}.jpg',np.hstack([cv2.resize(cv2.imdecode(F[i],-1)[150:640,180:620,:3],(220,245),interpolation=3) for i in ix]))
        print(n,src,f'frames {s}-{e} = {(e-s)/25:.1f} s, loop {len(order)/25:.1f} s; start {ds:.0f} px off, fastest {vm:.1f} px/frame, widest {dm:.0f} px; HD {hd.stat().st_size//1024} KB, light {lo_.stat().st_size//1024} KB',flush=True)
if __name__=='__main__': main(sys.argv[1:] or list(B))
