"""HD set (2026-12-12, owner: 'smooth, HD'): the quiet HeyGen takes at 800x1115 (card px x 1.25, straight from the 1080p sources, crf 34)
as hg_hd_<name>.webm, and the mouth grid hg_mouths_hd.webp (7 roundness rows x 29 openings, 210x175 cells, card box 232,330,168,140),
every mouth evened out left/right, for split_hg.js: one steady closed-mouth body + her live mouth, nothing under it ever speaks."""
import sys,subprocess,numpy as np,cv2,os
import stream
from hg_build import A as AC,S as ST,SRC,OUT,FF
Z=1.25; W,H=800,1115; w_,h_=1080,1920
def up(M): Q=np.array([[Z,0,Z*.5-.5],[0,Z,Z*.5-.5],[0,0,1]]); return Q,(Q@np.vstack([M,[0,0,1]]))[:2]
Q,A3=up(AC)
x=(np.arange(W,dtype=np.float32)+.5)/Z-.5; side=np.clip((x-8)/22,0,1)*np.clip((612-x)/22,0,1); side=(side*side*(3-2*side))[None,:,None].astype(np.float32)
SP=cv2.resize(ST,(W,H),interpolation=cv2.INTER_CUBIC).clip(0,255); SP[...,:3]*=SP[...,3:]/255; SPs=SP*(1-side)
def frames(p):
    q=subprocess.Popen([FF,'-v','error','-c:v','libvpx-vp9','-i',str(p),'-vf',f'format=gbrap,premultiply=inplace=1,scale={w_}:{h_}:flags=area,format=bgra','-f','rawvideo','-'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL); n=w_*h_*4
    while True:
        b=q.stdout.read(n)
        if len(b)<n: q.wait(); return
        yield np.frombuffer(b,np.uint8).reshape(h_,w_,4)
def card(f):
    w=cv2.warpAffine(f,A3,(W,H),flags=cv2.INTER_AREA if 0 else cv2.INTER_LINEAR).astype(np.float32); o=w*side+SPs; a=o[...,3:]; c=np.where(a>1,o[...,:3]*255/np.maximum(a,1),0); return np.dstack([np.clip(c,0,255),a]).round().astype(np.uint8)
def writer(o,crf='34',g='120'):
    tmp=o.with_name('tmp_'+o.name); q=subprocess.Popen([FF,'-v','error','-y','-f','rawvideo','-pix_fmt','bgra','-s',f'{W}x{H}','-r','25','-i','-','-an','-vf','crop=800:1114:0:0','-c:v','libvpx-vp9','-pix_fmt','yuva420p','-crf',crf,'-b:v','0','-row-mt','1','-threads','3','-deadline','good','-cpu-used','5','-g',g,'-auto-alt-ref','0','-metadata:s:v:0','alpha_mode=1',str(tmp)],stdin=subprocess.PIPE); q.tmp=tmp; q.out=o; return q
def clips(N):
    for n in N:
        o=OUT/f'hg_hd_{n}.webm'
        if o.exists(): continue
        w=writer(o,'41' if n[0]=='a' else '34'); k=0; buf=[]
        for f in frames(SRC/f'n_{n}.webm'):
            c=card(f); w.stdin.write(c.tobytes()); k+=1
            if n=='idle': buf.append(cv2.imencode('.png',c,[cv2.IMWRITE_PNG_COMPRESSION,1])[1])
        for b in buf[-2:0:-1]: w.stdin.write(cv2.imdecode(b,-1).tobytes())
        stream.close(w); print(n,k,o.stat().st_size//1024,'KB',flush=True)
def grid():
    import bank
    T=np.load('t/tr_greet.npy'); need={k for r in bank.ROWS for k in r}; K={}; Qi=np.linalg.inv(Q)
    C=cv2.imread('t/canon.png')[...,:3]; tp=C[292:340,280:352]
    ring=np.zeros((892,640),np.uint8); cv2.ellipse(ring,(316,372),(88,62),0,0,360,1,-1); cv2.ellipse(ring,(316,380),(62,42),0,0,360,0,-1); ring[:335]=0; ring=ring>0
    for i,f in enumerate(frames(SRC/'n_greet.webm')):
        if i>max(need): break
        if i not in need: continue
        f=card(f)[...,:3]; lo=cv2.warpAffine(cv2.resize(f,(640,892),interpolation=cv2.INTER_AREA),T[i],(640,892),flags=cv2.INTER_CUBIC|cv2.WARP_INVERSE_MAP)
        r=cv2.matchTemplate(lo[272:360,262:370],tp,cv2.TM_CCOEFF_NORMED); p=cv2.minMaxLoc(r)[3]; d=np.array([[1,0,p[0]-18],[0,1,p[1]-20],[0,0,1.]])
        lo=cv2.warpAffine(lo,d[:2],(640,892),flags=cv2.INTER_LINEAR|cv2.WARP_INVERSE_MAP).astype(np.float32); g=np.median(C[ring],0)/np.median(lo[ring],0)
        M=(Q@np.vstack([T[i],[0,0,1]])@d@Qi)[:2]; K[i]=np.clip(cv2.warpAffine(f,M,(W,H),flags=cv2.INTER_CUBIC|cv2.WARP_INVERSE_MAP).astype(np.float32)*g,0,255)
    dis=cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM); gr=lambda a:cv2.cvtColor(a.astype(np.uint8),cv2.COLOR_BGR2GRAY)
    # margin box, symmetric about the face centre x=316 (card px): 224..408 x 320..480
    bx,by,bw,bh=int(224*Z),int(320*Z),int(184*Z),int(160*Z); yy,xx=np.mgrid[0:bh,0:bw].astype(np.float32)
    def even(c):                                                  # half way to the mirror image: shape symmetric, light and skin untouched
        a=gr(c); m=cv2.flip(a,1); f=dis.calc(a,m,None); f=cv2.GaussianBlur(f,(0,0),5)
        e=np.clip(1-np.hypot((xx/Z+224-316)/74,(yy/Z+320-394)/58),0,1); e=np.clip(e*3,0,1); e=e*e*(3-2*e); f=np.clip(f,-14,14)
        # symmetric part only: pull from where the mid shape is
        return cv2.remap(c,xx-f[...,0]*.5*e,yy-f[...,1]*.5*e,cv2.INTER_CUBIC,borderMode=1).clip(0,255)
    cut=lambda i:K[i][by:by+bh,bx:bx+bw].copy()
    cv2.imwrite('t/even.jpg',np.vstack([np.hstack([cut(i) for i in (172,156,43,73,270)]),np.hstack([even(cut(i)) for i in (172,156,43,73,270)])]))
    # one family of real mouths (spread row), morphed only between neighbours; roundness = the same picture narrowed (never two mouths on top of each other)
    q=[even(cut(i)) for i in bank.ROWS[0]]; base=[q[0]]
    for a,b in zip(q,q[1:]): base+=[bank.mix(a.copy(),b.copy(),k/4,dis) for k in (1,2,3)]+[b]
    NR=7; u=xx/Z+224-316; v=yy/Z+320-394
    def narrow(c,s):
        fall=np.clip((1-np.hypot(u/80,v/62))/.62,0,1); fall=fall*fall*(3-2*fall); return cv2.remap(c,(xx+(1/s-1)*u*Z*fall).astype(np.float32),yy,cv2.INTER_CUBIC,borderMode=1).clip(0,255)
    G=[[narrow(c,1-.25*k/(NR-1)) if k else c for c in base] for k in range(NR)]
    m=np.zeros((892,640),np.float32); m[bank.BY:bank.BY+bank.BH,bank.BX:bank.BX+bank.BW]=bank.mask(); m=cv2.resize(m,(W,H),interpolation=cv2.INTER_CUBIC).clip(0,1)
    X0,Y0,CW,CH=290,412,210,176; m=m[Y0:Y0+CH,X0:X0+CW]; print('mask edge',m[0].max(),m[-1].max(),m[:,0].max(),m[:,-1].max())
    A=np.vstack([np.hstack([np.dstack([c[Y0-by:Y0-by+CH,X0-bx:X0-bx+CW],m*255]) for c in r]) for r in G]).clip(0,255).round().astype(np.uint8)
    cv2.imwrite(r'..\assets_red\path_b\mouths\hg_mouths_hd.webp',A,[cv2.IMWRITE_WEBP_QUALITY,92]); print('grid',A.shape,flush=True)
if __name__=='__main__':
    if 'grid' in sys.argv: grid()
    else: clips(sys.argv[1:])
