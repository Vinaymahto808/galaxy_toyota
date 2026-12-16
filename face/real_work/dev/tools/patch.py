# test/venv python patch.py <run> <cases>: bindi-nose patch (px of the 736 card) up-down round every voice start; "pv" mode prints the parts
import sys,os; here=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,here+'/../../test'); R,seg=sys.argv[1],sys.argv[2:]; sys.argv=['x','runs/'+R]; os.chdir(here+'/../../test')
import analyse as A,facelib as F,numpy as np,cv2
S=736/892/F.Z; V='-v' in seg; seg=[s for s in seg if s!='-v']
for n in seg:
    r=A.Rec(n); L=[((x[0]-r.t0)/1000,x) for x in r.log if len(x)>14]; pv=1; la=F.loud(r.pcm,r.sr)
    for t,x in L:
        if x[1] and not pv:
            i=np.flatnonzero(la[int(t*100):int(t*100)+150]>18); on=t+(i[0]/100 if len(i) else 0)
            K=[k for k,u in enumerate(r.T) if on-.35<=u<=on+2.6]
            if K:
                g0=cv2.cvtColor(r.img(K[0]),cv2.COLOR_BGR2GRAY); p=F.measure(r.img(K[0]))['_P']; cx=int((p[168][0]+p[4][0])/2); y0,y1=int(p[168][1]-34),int(p[4][1]+12); w=48; T=g0[y0:y1,cx-w:cx+w]; P=[]
                for k in K:
                    g=cv2.cvtColor(r.img(k),cv2.COLOR_BGR2GRAY); m=cv2.matchTemplate(g[max(0,y0-60):y1+60,cx-w-50:cx+w+50],T,cv2.TM_CCOEFF_NORMED); _,q,_,(a,b)=cv2.minMaxLoc(m); o=0.
                    if 0<b<m.shape[0]-1: l,c,h=m[b-1,a],m[b,a],m[b+1,a]; o=(l-h)/(2*(l-2*c+h)+1e-9)
                    P.append((r.T[k]-on,(b+o)*S,q))
                P=np.array(P); f=lambda a,b:np.ptp(P[(P[:,0]>=a)&(P[:,0]<b),1]) if ((P[:,0]>=a)&(P[:,0]<b)).any() else -1
                t1=P[:,0]; h=max([abs(P[j,1]-P[i2,1]) for i2 in range(len(P)) for j in range(i2,len(P)) if t1[j]-t1[i2]<=.101] or [0])
                clips=[z[2] for u,z in L if on-.05<=u<=on+.6]; print('PATCH',n,'%.2f'%on,'>'.join(dict.fromkeys(clips)),'| before %.1f | 0-.6 %.1f | .6-1.2 %.1f | 1.2-2.5 %.1f | max/100ms %.1f | match %.2f'%(f(-.35,0),f(0,.6),f(.6,1.2),f(1.2,2.6),h,P[:,2].min()))
                if V:
                    for k in K[::4]:
                        if r.T[k]-on>1: break
                        p=F.measure(r.img(k))['_P']; print('   %.2f patch %.1f  bindi %.1f nose %.1f forehead %.1f ears %.1f'%(r.T[k]-on,P[K.index(k),1]-P[0,1],*[p[j].mean(0)[1]*S for j in ([168],[4],[10],[234,454])]))
        pv=x[1]
