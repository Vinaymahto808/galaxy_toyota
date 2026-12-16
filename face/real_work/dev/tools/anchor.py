import sys,os; here=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,here+'/../../test'); R,n=sys.argv[1:3]; sys.argv=['x','runs/'+R]; os.chdir(here+'/../../test')
import analyse as A,facelib as F,numpy as np
r=A.Rec(n); p=None
for x in r.log:
    if len(x)<15: continue
    t=(x[0]-r.t0)/1000
    if x[1]!=p: print(n,'live flag ->',x[1],'at %.2f'%t,x[2]); p=x[1]
la=F.loud(r.pcm,r.sr); i=np.flatnonzero(la>18); g=i[np.r_[True,np.diff(i)>40]]; print('sound starts',[round(k/100,2) for k in g][:8])
