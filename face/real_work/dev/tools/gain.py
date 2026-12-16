import sys,os,json,base64; here=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,here+'/../../test'); os.chdir(here+'/../../test')
import facelib as F,numpy as np
J=json.load(open(here+'/../hg_heads.json'))['t']; sys.argv=['x','runs/dev_sw13']
import importlib, analyse as A
def ctl(n,f): a=np.frombuffer(base64.b64decode(J[n]['h']),np.int16).reshape(-1,6)/40; g=f/2; i=int(g); j=min(i+1,len(a)-1); return a[i]*(1-g+i)+a[j]*(g-i)
R=[]
for run,w5 in (('dev_sw13',.93),('dev_sw15',.465)):
    sys.argv=['x','runs/'+run]; importlib.reload(A)
    for n in ('sw_b','sw_c','sw_e1'):
        r=A.Rec(n); L=[((x[0]-r.t0)/1000,x) for x in r.log if len(x)>14]; tc=next(t for t,x in L if x[2][0]=='a'); c=next(x[2] for t,x in L if x[2][0]=='a'); ref=None
        ii=[k for k,u in enumerate(r.T) if tc-.12<u<tc+.0]; Y=lambda k:(lambda P:np.array([P[F.STABLE].mean(0)[1],(P[168][1]+P[4][1])/2])/F.Z)(F.measure(r.img(k))['_P']); ref=np.mean([Y(k) for k in ii[:3]],0)
        for k,u in enumerate(r.T):
            if tc+.3<u<tc+.75:
                x=min(L,key=lambda z:abs(z[0]-u))[1]; 
                if R==[]: print(x)
                f=x[8]*25 if isinstance(x[8],float) else None; R.append((run,n,c,w5,u-tc,x,*(Y(k)-ref)))
import pickle; pickle.dump(R,open(here+'/gain.pkl','wb')); print(len(R))
# clock of the take: f = f0 + 25*(u-tc)+o, o searched
LIB=json.load(open('D:/galaxy_toyota_bot/face/assets_red/prepared/clips_neha_lp/hg_lib.json'))
def fr(q,o): nm,vt=q[2],q[5][12] if False else None; return LIB[nm][0][1]*25+25*q[4]+o
for o in (0,1,2,3,4,5,6):
    M=[];T=[];N=[]
    for q in R:
        b=ctl(q[2],fr(q,o)); M.append([.93*-b[1],q[3]*-b[5]]); T.append(q[6]-(1.01*b[1]-.42*b[5]+.15)); N.append(q[7]-(1.25*b[1]-.58*b[5]-1.68))
    M=np.array(M)
    for nm,T in (('all',T),('bindi+nose',N)): T=np.array(T); s=np.linalg.lstsq(M,T,rcond=None)[0]; e=T-M@s; print(o,nm,'mesh gives',np.round(s,2),'per px asked; left rms %.1f'%e.std())
