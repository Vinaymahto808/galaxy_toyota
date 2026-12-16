# test/venv python why.py <run> <case> <t0> <t1>: head height (px) on the screen per picture, with the log row
import sys,os; here=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,here+'/../../test'); R,n,a,b=sys.argv[1],sys.argv[2],float(sys.argv[3]),float(sys.argv[4]); sys.argv=['x','runs/'+R]; os.chdir(here+'/../../test')
import analyse as A,facelib as F,numpy as np
r=A.Rec(n); L=[((x[0]-r.t0)/1000,x) for x in r.log if len(x)>14]; y0=None
for k,u in enumerate(r.T):
    if a<=u<=b:
        y=F.measure(r.img(k))['_P'][F.STABLE].mean(0)/F.Z; y0=y0 if y0 is not None else y[1]
        x=min(L,key=lambda z:abs(z[0]-u)); print('%.2f head %+.1f | log %.2f %s'%(u,y[1]-y0,x[0],str(x[1][1:])[:170]))
