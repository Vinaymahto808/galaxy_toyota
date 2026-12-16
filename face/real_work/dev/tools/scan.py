"""test/venv python scan.py ../../test/runs/<out> : EVERY recorded picture of the switch runs (switch.py finds changes by the video's opacity, which my canvas hides): biggest head move in one picture / 100 ms, and where; pale bindi = two faces; strips of the worst and of each question"""
import sys,json,os; here=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,os.path.join(here,'../../test')); import facelib as F,numpy as np,cv2,analyse as A
class S: dist=staticmethod(lambda P,Q: float(np.linalg.norm(P[F.STABLE]-Q[F.STABLE],axis=1).mean()/F.Z))
print('limits: one picture 10.6, 100 ms 20.3 (her fastest filmed)'); rows=[]
for n in [x for x in A.meta['segs'] if x.startswith('sw_')]:
    r=A.Rec(n); s=A.meta['segs'][n]; Q=[(q[0]-r.t0)/1000 for q in s['q'][0]]; L=[x for x in r.log if len(x)>14]; k=[i for i,t in enumerate(r.T) if any(-.3<=t-q<=(3.2 if q==Q[-1] else 2.2) for q in {Q[0],Q[-1]})]
    D=F.track((r.T[i],r.img(i)) for i in k); T=D['t']; P=D['_P']; st=np.array([S.dist(P[i],P[i+1]) for i in range(len(T)-1)]); gap=np.diff(T); w=[]
    for i in range(len(T)):
        j=i+1; b=0
        while j<len(T) and T[j]-T[i]<=.104: b=max(b,S.dist(P[i],P[j])); j+=1
        w.append(b)
    gap[gap>.5]=0; st[np.diff(T)>.5]=0; w=np.array(w); y=[]
    for i,p in enumerate(P):
        c=r.img(k[i])[...,1].astype(np.float32); X,Y=p[9]; c=c[max(0,int(Y)-30):int(Y)+18,max(0,int(X)-16):int(X)+16]; c=cv2.GaussianBlur(c,(0,0),1.2); y.append(np.median(c)-c.min())
    y=np.array(y); ym=np.array([np.median(y[max(0,i-60):i+60]) for i in range(len(y))]); two=np.flatnonzero(y<.75*ym); names=[(round((x[0]-r.t0)/1000-Q[-1],2),x[2]) for i,x in enumerate(L) if i==0 or x[2]!=L[i-1][2]]
    print(n,'AT THE CHANGES (one picture / 100 ms):',[(round(c,2),nm,float(st[m].max().round(1)),float(w[:-1][m].max().round(1))) for c,nm in names[1:] for m in [(T[:-1]-Q[-1]>c-.05)&(T[:-1]-Q[-1]<c+.5)] if m.any()])
    top=np.argsort(-st)[:5]; print(n,'pictures/s',s['rate'],'fps',s['fps'],'worst',s['worst'],'| one picture',st.max().round(1),'p99',np.percentile(st,99).round(1),'| 100 ms',w.max().round(1),'| pale bindi pictures',len(two),[round(T[i]-Q[-1],2) for i in two[:14]],'\n   worst at',[(round(T[i]-Q[-1],2),float(st[i].round(1)),round(gap[i]*1000)) for i in top],'\n   clips',names,flush=True)
    for t in [T[top[0]]]+Q[-1:]:
        rows.append(np.hstack([A.tile(r.img(r.at(t+d)),f"{n[3:]} {t-Q[-1]+d:+.2f}",210) for d in ((-.07,-.02,.015,.035,.055,.075,.1,.13,.2) if t!=Q[-1] else (-.05,.05,.12,.2,.3,.4,.5,.65,.85))]))
cv2.imwrite(str(A.O/'scan.jpg'),np.vstack(rows),[1,88])
