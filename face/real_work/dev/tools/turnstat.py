"""test/venv python turnstat.py <run dir> [segs] : turn and tilt, filmed against live: range, each side, speed, turns in 10 s; strip left / centre / right"""
import sys,os; here=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,here+'/../../test'); import facelib as F,numpy as np,cv2,analyse as A,glob
def turns(t,y,th=1.2):   # leaves the middle by th and comes back under half of it
    n=0;on=0
    for v in y:
        if on==0 and abs(v)>th: on=np.sign(v); n+=1
        elif on and (abs(v)<th/2 or np.sign(v)!=on): on=0
    return n/(t[-1]-t[0])*10
def row(n,D,sel=None):
    t=D['t']; sel=np.ones(len(t),bool) if sel is None else sel; g=np.arange(t[0],t[-1],.04); f=lambda k:np.convolve(np.interp(g,t,D[k]),np.ones(3)/3,'same')[2:-2]; s=np.interp(g,t,sel.astype(float))[2:-2]>.5; y=f('yaw'); r=f('roll'); v=lambda q:np.percentile(np.abs((q[4:]-q[:-4])/.16)[s[2:-2]],90)
    y0=np.median(y[s]); r0=np.median(r[s]); p=lambda q:np.percentile(q[s],[5,95]); a,b=p(y)-y0; c,d=p(r)-r0; P=f('pitch'); print(f"{n:12s} {s.sum()/25:5.1f}s turn {b-a:4.1f} ({a:+.1f} .. {b:+.1f}) max {np.abs(y[s]-y0).max():.1f} speed p90 {v(y):4.1f}/s turns/10s {turns(g[2:-2][s],y[s]-y0):.1f} | tilt {d-c:4.1f} ({c:+.1f} .. {d:+.1f}) speed {v(r):4.1f} | nod {np.subtract(*p(P)[::-1]):.1f}",flush=True); return y0
for p in sorted(glob.glob(here+'/../../test/ref/a*.npz')): d=np.load(p); row('film '+os.path.basename(p)[:-4],d)
S=[]
for n in (sys.argv[2].split(',') if len(sys.argv)>2 else [x for x in A.meta['segs'] if x in('live1','live2','live3','same')]):
    r=A.Rec(n); L=r.log; sp=[(x[0]-r.t0)/1000 for x in L if x[1]]; a,b=sp[0]+.3,sp[-1]; k=[i for i,t in enumerate(r.T) if a<=t<=b]; D=F.track((r.T[i],r.img(i)) for i in k); y0=row('LIVE '+n,D); o=np.argsort(D['yaw']); pick=[o[3],np.argmin(np.abs(D['yaw']-y0)),o[-4]]; S.append(np.hstack([A.tile(r.img(r.at(D['t'][i])),f"{n} {D['yaw'][i]-y0:+.1f}",420) for i in pick]))
cv2.imwrite(str(A.O/'turns.jpg'),np.vstack(S),[1,92])
