from net import *
Yp={n:phys(n) for n in TALK}; hm=[n for n in TALK if n not in HELD]; al=np.concatenate([Yp[n] for n in hm]); mu,sd=al.mean(0),al.std(0)
for a,b in TWIN.items(): k=min(len(Yp[a]),len(Yp[b])); print('two HeyGen renders of one audio',b,[round(float(np.corrcoef(Yp[a][5:k-5,i],Yp[b][5:k-5,i])[0,1]),2) for i in range(10)])
print(PH)
for la in (0,.04,.08,.12,.16,.2,.28):
    X=np.concatenate([feats(n) for n in hm]); Y=np.concatenate([at((Yp[n]-mu)/sd*np.r_[np.ones(9),0]+np.r_[np.zeros(9),1]*Yp[n],n,la) for n in hm]); m=fit(X,Y,1,18); r=[]
    for n in HELD:
        p=pred(m,feats(n)); y=at(Yp[n],n,la); s=(np.arange(len(p))>25)&(feats(n)[:,NB]>-2.6); r.append([np.corrcoef(p[s,i],y[s,i])[0,1] for i in range(10)]+[p[s,0].std()*sd[0]/y[s,0].std()])
    print('look-ahead',la,np.mean(r,0).round(2),flush=True)
