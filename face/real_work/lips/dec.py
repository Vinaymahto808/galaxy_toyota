"""net output -> which real mouth to show (exactly what lips.js step() does)"""
import numpy as np
P=dict(gain=1.05,sw=.2,ine=.12,hold=.02,cl=1.6,clt=.5,qe=-2.8,qt=.7)
def decode(z,clo,cells,closed,mean,gain,prm=P,hop=.02,sil=None):
    """z (hops,d), clo = logit 'lips shut', sil = loudness feature (None: never rest). -> cell per hop"""
    prev=0; out=[]; hold=9.; q=0.; D=cells; D2=((D[:,None]-D[None])**2).sum(2)
    for i in range(len(z)):
        t=mean+(z[i]-mean)*gain*prm['gain']; c=1/(1+np.exp(-clo[i])); hold+=hop; q=q+hop if sil is not None and sil[i]<prm['qe'] else 0.
        if hold>=prm['hold']-1e-6:
            cost=prm['ine']*D2[prev]
            if q>=prm['qt']-1e-9: cost=cost+D2[0]
            else: cost=cost+((D-t)**2).sum(1)+prm['cl']*4*np.where(closed>0,1-c,c if c>prm['clt'] else 0)
            cost[prev]-=prm['sw']; j=int(cost.argmin())
            if j!=prev: prev=j; hold=0.
        out.append(prev)
    return np.array(out)
