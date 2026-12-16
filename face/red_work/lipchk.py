import json,numpy as np,cv2
R=json.load(open('t/lipjs.json')); t=np.array([r[0] for r in R]); L=np.load('t/test_real.npy'); P=np.load('t/test_pred.npy'); L=L; ok=(t>1.6)&(t<10.2); print('frames/s',(ok.sum()/9.7).round(),sorted(set(r[5] for r in R)))
tp=(np.arange(len(P))+1)*.02
import lipnet

for j,nm in ((0,'open'),(1,'round')):
    a=np.array([r[1+j] for r in R])[ok]; raw=np.array([r[3+j] for r in R])[ok]; best=max((np.corrcoef(raw,np.interp(t[ok]-d,tp,P[:,j]))[0,1],d) for d in np.arange(-.2,.21,.02)); print(nm,'js vs python model corr,delay',np.round(best,2),'| shown vs real by lag',[(lag,np.corrcoef(a,np.interp(t[ok]-lag,(np.arange(len(L))+.5)/25,L[:,j]))[0,1].round(2)) for lag in (0,.04,.08,.12,.16,.2)],'p10/50/90',np.percentile(a,[10,50,90]).round(2),'real',np.percentile(L[:255,j],[10,50,90]).round(2))
g=np.arange(.5,10.2,.04); print('speed p90 shown',np.percentile(np.abs(np.diff(np.interp(g,t,[r[1] for r in R])))/.04,90).round(1),'real',np.percentile(np.abs(np.diff(L[:260,0]))/.04,90).round(1))
cv2.imwrite('t/LL.jpg',np.vstack([np.hstack([cv2.resize(cv2.imread(f't/l_{i}.png'),(230,230)) for i in range(k,k+8)]) for k in (0,8,16)]))
