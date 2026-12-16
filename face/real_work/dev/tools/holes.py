# picture gaps of a recording by what was on screen: pictures/s per clip and every hole > 90 ms with the page's own clock, video clock and the mesh
import sys,os; here=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,here+'/../../test'); R,seg=sys.argv[1],sys.argv[2:]; sys.argv=['x','runs/'+R]; os.chdir(here+'/../../test')
import analyse as A,numpy as np
for n in seg:
    r=A.Rec(n); L=[((x[0]-r.t0)/1000,x) for x in r.log if len(x)>14]; lt=np.array([a for a,_ in L]); T=np.array(r.T); d=np.diff(T); by={}
    for k,g in enumerate(d):
        x=L[min(len(L)-1,np.searchsorted(lt,T[k]))][1]; by.setdefault(x[2],[]).append(g)
    print('==',n,{c:'%.0f/s of %.1fs, median %.0f ms'%(len(v)/sum(v),sum(v),1000*np.median(v)) for c,v in by.items()})
    for k in np.flatnonzero(d>.09):
        i,j=np.searchsorted(lt,[T[k],T[k+1]]); j=min(j,len(L)-1); q=lt[i:j+1]; print('  hole %.0f ms at %.2f %s | page ticks in it %d worst %.0f ms | video clock moved %.0f ms'%(d[k]*1000,T[k],L[i][1][2],len(q),1000*max(np.diff(q),default=0),1000*((L[j][1][8] if isinstance(L[j][1][8],(int,float)) else 0)-(L[i][1][8] if isinstance(L[i][1][8],(int,float)) else 0))))
