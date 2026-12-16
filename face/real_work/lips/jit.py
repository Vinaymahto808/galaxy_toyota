from tune import *
p=np.load(CA/'pick.npz'); dy=np.array([np.load(CA/f'm_{t}.npy')[i,1]/1.25 for t,i in zip(p['take'],p['frame'])])[perm]; print('cell head pitch (nose seat dy) sd',dy.std().round(1),'top sd',Ph[:,3].std().round(1),'film top sd',np.concatenate([phys(n)[:,3] for n in HELD]).std().round(1),'corr top~dy',np.corrcoef(dy,Ph[:,3])[0,1].round(2))
r=[]
for n in HELD:
    z,c=split(R[n])[3]; q=decode(z,c,D,closed,*CAL[3],sil=feats(n)[:,NB]); s=Ph[q][::2]; y=phys(n); sw=np.mean(np.diff(q)!=0)*50; v=lambda a:np.abs(np.diff(a)).mean(); flip=np.mean((q[4:]==q[:-4])&(q[2:-2]!=q[:-4])); r.append([sw,flip]+[v(s[:,k])/v(y[:,k]) for k in (0,1,3,4,6)])
print('switches/s, A-B-A share, per-frame travel vs film: gap width top bottom chin',np.mean(r,0).round(2))
def test(prm): 
    o=[met(Ph[decode(*split(R[n])[3],D,closed,*CAL[3],prm,sil=feats(n)[:,NB])],n,(np.arange(len(R[n]))+1)*.02-.12) for n in HELD]; return np.nanmean(o,0).round(2)
print(NAM); print('now',test(P))
for k in (dict(qt=.5),dict(qt=.7),dict(qt=9),dict(qt=.5,cl=.5),dict(qt=.5,cl=3),dict(qt=.5,hold=.02,ine=.1),dict(qt=.5,hold=.02,ine=.1,cl=.8,clt=.4)): print(k,test(dict(P,**k)))
print('no delay',np.nanmean([met(Ph[decode(*split(R[n])[0],D,closed,*CAL[0],P,sil=feats(n)[:,NB])],n,(np.arange(len(R[n]))+1)*.02) for n in HELD],0).round(2))
