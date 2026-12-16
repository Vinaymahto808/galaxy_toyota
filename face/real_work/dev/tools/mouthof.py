# which of the 176 live mouths equals the lips of a filmed frame: clip -> cell per frame, and how far off (mean lip-zone difference, 0..255)
import cv2,numpy as np,json,sys,glob,os,base64,time
import psutil
psutil.Process().nice(psutil.IDLE_PRIORITY_CLASS); cv2.setNumThreads(1)
D='D:/galaxy_toyota_bot/face/'; CL=D+'assets_red/prepared/clips_neha_lp/'; DEV=D+'real_work/dev/'
L=json.load(open(DEV+'neha_lips.json')); B=L['box']; S=cv2.imread(D+'real_work/lips/neha_mouths_hd.webp',-1); n=len(L['closed']); cw=S.shape[1]//L['cols']; rows=-(-n//L['cols']); ch=S.shape[0]//rows
# work grid: 1 px = 1 card px inside the mouth box
gw,gh=int(B[2]),int(B[3]); C=[]
for j in range(n):
    r,c=divmod(j,L['cols']); z=cv2.resize(S[r*ch:(r+1)*ch,c*cw:(c+1)*cw],(gw,gh),interpolation=cv2.INTER_AREA).astype(np.float32); C.append(z)
C=np.array(C); A=C[...,3:]/255; RGB=C[...,:3]
yy,xx=np.mgrid[0:gh,0:gw]; X=xx+B[0]+.5; Y=yy+B[1]+.5
W=(np.exp(-((X-318)/52)**4-((Y-386)/40)**4)).astype(np.float32)          # the lips and a little round them
st=json.load(open(CL+'hg_steady.json')); st.update(json.load(open(CL+'hg_bodies.json'))); HD=json.load(open(DEV+'hg_heads.json'))['t']
def mat(name,f):
    if name in st: m=st[name]['m']; return m[max(0,min(len(m)-1,f))]
    a=np.frombuffer(base64.b64decode(HD[name]['h']),np.int16).reshape(-1,6)/40; g=max(0,min(len(a)-1,f/2)); i=int(g); j=min(len(a)-1,i+1); c=a[i]*(1-g+i)+a[j]*(g-i)
    p,q,r,d=1+c[2]/100,c[4]/100,c[3]/100,1+c[5]/100; return [p,q,r,d,c[0]+316-p*316-r*322,c[1]+322-q*316-d*322]
def look(im,name,f):
    m=mat(name,f); s=im.shape[1]/640; M=np.float32([[m[0]*s,m[2]*s,0],[m[1]*s,m[3]*s,0]]); M[0,2]=(m[0]*(B[0]+.5)+m[2]*(B[1]+.5)+m[4])*s-.5; M[1,2]=(m[1]*(B[0]+.5)+m[3]*(B[1]+.5)+m[5])*s-.5
    return cv2.warpAffine(im,M,(gw,gh),flags=cv2.INTER_LINEAR|cv2.WARP_INVERSE_MAP,borderMode=cv2.BORDER_REPLICATE).astype(np.float32)
sm=lambda a:cv2.resize(a,(gw//2,gh//2),interpolation=cv2.INTER_AREA)
Cs=np.array([sm(RGB[j]) for j in range(n)]); As=np.array([sm(A[j][...,0]) for j in range(n)])[...,None]; Ws=sm(W)[...,None]
WW=(As*Ws*np.ones(3,np.float32)).reshape(n,-1); CC=Cs.reshape(n,-1); K0=(WW*CC*CC).sum(1); K1=WW*CC; K2=WW
if __name__=='__main__':
    out={}; pics=[]
    for name in (sys.argv[1:] or list(HD)+list(st)):
        fn=glob.glob(CL+'hg_hd_'+name+'.webm')
        if not fn: print(name,'no file'); continue
        v=cv2.VideoCapture(fn[0]); cells=[]; err=[]; f=0; t=time.time()
        while 1:
            ok,im=v.read()
            if not ok: break
            p=sm(look(im,name,f)); q=p.reshape(-1); dd=K0-2*(K1@q)+K2@(q*q); j=int(dd.argmin()); d={j:np.sqrt(max(0,dd[j])/(Ws.sum()*3))}; cells.append(j); err.append(float(d[j])); f+=1
        e=np.array(err); g=np.array(L['shape']['gap'])[cells]
        out[name]={'c':cells,'e':[round(x,1) for x in err]}; print(f'{name:14s} {f:4d} pictures  match median {np.median(e):.1f} p95 {np.percentile(e,95):.1f} worst {e.max():.1f}  shut {np.mean(g<2)*100:.0f}%  cells {len(set(cells))} {time.time()-t:.0f}s',flush=True)
    old=json.load(open(DEV+'tools/mouthof.json')) if os.path.exists(DEV+'tools/mouthof.json') else {}; old.update(out); json.dump(old,open(DEV+'tools/mouthof.json','w'))
