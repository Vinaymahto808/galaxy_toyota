# how often her FACE really changes on screen during the filmed answers, in the mesh part (first 2 s) and in the plain-video part after it; and every stand-still > 90 ms
import sys,os; here=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,here+'/../../test'); R,seg=sys.argv[1],sys.argv[2:]; sys.argv=['x','runs/'+R]; os.chdir(here+'/../../test')
import analyse as A,numpy as np,cv2
for n in seg:
    r=A.Rec(n); L=[((x[0]-r.t0)/1000,x) for x in r.log if len(x)>14]; lt=np.array([a for a,_ in L]); T=np.array(r.T); run=[]; p=None
    g=np.diff(lt); print('==',R,n,'page stalls > 90 ms:',[('%.2f'%lt[k],L[k][1][2],round(g[k]*1000)) for k in np.flatnonzero(g>.09)])
    for t,x in L:
        if x[2]!=p: run.append([x[2],t,t]); p=x[2]
        run[-1][2]=t
    for c,a,b in run:
        if b-a<2.5: continue
        for nm,u,v in (('0-2 s',a,a+2),('after 2 s',a+2,b-.3)):
            K=[k for k in range(len(T)) if u<=T[k]<=v][:420]
            if len(K)<5: continue
            pv=None; ch=[]
            for k in K:
                im=cv2.cvtColor(r.img(k)[60:560,90:440],cv2.COLOR_BGR2GRAY)[::2,::2].astype(np.int16)
                if pv is not None and np.abs(im-pv).mean()>.35: ch.append(T[k])
                pv=im
            e=np.diff(ch); s=T[K[-1]]-T[K[0]]; print('  %-9s %-9s screencast %.0f/s, longest wait %3.0f ms | her face changes %.0f/s, longest stand-still %3.0f ms, over 90 ms: %d'%(c,nm,len(K)/s,1000*np.diff(T[K]).max(),len(ch)/s,1000*e.max(),(e>.09).sum()))
