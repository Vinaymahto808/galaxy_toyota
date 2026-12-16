# test/venv python first.py <run> sw_e2 ... : how far the head goes up/down in the first 0.6 s of a live voice (clip px, against its place at the first word)
import sys,os; here=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,here+'/../../test'); R,seg=sys.argv[1],sys.argv[2:]; sys.argv=['x','runs/'+R]; os.chdir(here+'/../../test')
import analyse as A,facelib as F,numpy as np
for n in seg:
    r=A.Rec(n); L=[((x[0]-r.t0)/1000,x) for x in r.log if len(x)>14]; pv=1
    la=F.loud(r.pcm,r.sr)
    for t,x in L:
        if x[1] and not pv:
            i=np.flatnonzero(la[int(t*100):int(t*100)+150]>18); on=t+(i[0]/100 if len(i) else 0); P=[(u-on,F.measure(r.img(k))['_P'][F.STABLE].mean(0)/F.Z) for k,u in enumerate(r.T) if on-.02<=u<=on+1.2]; y=np.array([p[1] for _,p in P]); T=np.array([a for a,_ in P]); m=T<=.6
            if len(y): print('FIRST',n,'voice at %.2f'%on,x[2],'up-down 0-0.6 s: %+.1f .. %+.1f px'%((y[m]-y[0]).min(),(y[m]-y[0]).max()),'| 0.6-1.2 s: %+.1f .. %+.1f'%((y[~m]-y[0]).min(),(y[~m]-y[0]).max()),'clips',sorted({z[2] for u,z in L if on<=u<=on+.6}))
        pv=x[1]
