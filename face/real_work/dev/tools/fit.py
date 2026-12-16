# how high her face really is in the first 1.5 s of every filmed answer, against what the head data says -> the two factors of the pin
import sys,os,json,base64,glob; here=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,here+'/../../test')
import facelib as F,numpy as np
D='D:/galaxy_toyota_bot/face/assets_red/prepared/clips_neha_lp/'; J=json.load(open(here+'/../hg_heads.json'))['t']; LIB=json.load(open(D+'hg_lib.json'))
def ys(p,n):
    o=[]
    for i,(t,im) in enumerate(F.clipframes(p)):
        if i>=n: break
        m=F.measure(im); P=m['_P']/F.Z; o.append([P[F.STABLE].mean(0)[1],P[168][1],P[4][1]])
    return np.array(o)
idle=ys(D+'hg_hd_idle.webm',3).mean(0); X=[];Y=[];W=[]
for n in LIB:
    p=[q for q in (D+'hg_hd_%s.webm'%n,D+'hg_%s.webm'%n) if os.path.exists(q)]
    if not p or n not in J: print('no',n); continue
    f0=int(round(LIB[n][0][1]*25)); y=ys(p[0],f0+38)-idle; a=np.frombuffer(base64.b64decode(J[n]['h']),np.int16).reshape(-1,6)/40
    for f in range(f0,min(len(y),f0+38)): g=f/2; i=int(g); j=min(i+1,len(a)-1); c=a[i]*(1-g+i)+a[j]*(g-i); X.append(c); Y.append((y[f][1]+y[f][2])/2); W.append((n,f-f0,y[f][0]))
X=np.array(X);Y=np.array(Y); np.savez(here+'/fit.npz',X=X,Y=Y,W=np.array([w[2] for w in W]),n=[w[0] for w in W])
for nm,T in (('bindi+nose',Y),('all points',np.array([w[2] for w in W]))):
    for ks in ([1],[1,5],[1,3,4,5]):
        A=np.c_[X[:,ks],np.ones(len(T))]; s=np.linalg.lstsq(A,T,rcond=None)[0]; e=T-A@s; print(nm,ks,np.round(s,2),'left over rms %.1f max %.1f'%(e.std(),abs(e).max()))
    e=T-X[:,1]; print('  as used now: rms %.1f mean %.1f'%(e.std(),e.mean()))
