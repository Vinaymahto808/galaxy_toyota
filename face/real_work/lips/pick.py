"""choose the real mouths: clusters of all her talking frames in shape space, the cleanest frontal frame of each -> cache/pick.npz"""
from cells import *
from net import phys,TALK
from sklearn.decomposition import PCA
from sklearn.cluster import KMeans
WP=np.array([1.5,1.3,.5,.5,.8,.8,1.2,.4,.5,.0],np.float32)                       # how much each measured size counts in "looks the same"
def code_basis():
    hm=[n for n in TALK if n not in HELD]; S=np.concatenate([np.load(CA/f's_{n}.npy').reshape(len(phys(n)),-1) for n in hm]); P=np.concatenate([phys(n) for n in hm]); mu,sd=P.mean(0),P.std(0); pc=PCA(14,random_state=0).fit(S[::2]); s0=pc.transform(S).std(0)[0]
    return dict(mu=mu,sd=sd,pc=pc,s0=s0)
def code(B,n): return np.hstack([(phys(n)-B['mu'])/B['sd']*WP,B['pc'].transform(np.load(CA/f's_{n}.npy').reshape(len(phys(n)),-1))/B['s0']*1.6]).astype(np.float32)[:,[i for i in range(24) if i!=9]]
if __name__=='__main__':
    import sys; K=int(sys.argv[1]); B=code_basis(); hm=[n for n in TALK if n not in HELD]; Zc=np.concatenate([code(B,n) for n in hm]); Q=np.concatenate([np.load(CA/f'q_{n}.npy') for n in hm]); ID=[(n,i) for n in hm for i in range(len(phys(n)))]; Pa=np.concatenate([phys(n) for n in hm])
    fin=np.isfinite(Zc).all(1); print('frames',len(Zc),'clean',(Q[:,0]<6).sum(),Zc.std(0).round(2)); ex=np.abs(Zc).max(1)<12
    good=(Q[:,0]<7.5)&(Q[:,1]<.04)&ex&fin; pen=np.maximum(0,Q[:,0]-2.5)*.16+np.abs(Q[:,3]-316)*.05+np.maximum(0,(40-Q[:,2])/40)*1.2
    # half the cells by density, half by coverage of the corners: cluster on a flattened density
    km=KMeans(60,n_init=2,random_state=0).fit(Zc[ex]); lab=km.predict(Zc); cnt=np.bincount(lab,minlength=60); w=1/np.sqrt(cnt[lab]); km=KMeans(K,n_init=3,random_state=0).fit(Zc[ex],sample_weight=w[ex]); pk=[]
    for c in km.cluster_centers_:
        d=np.sqrt(((Zc-c)**2).sum(1))+pen; d[~good]=1e9
        if pk: d[pk]=1e9
        pk.append(int(d.argmin()))
    pk=np.array(pk); dist=np.sqrt(((Zc[pk]-km.cluster_centers_)**2).sum(1)); print('cells',len(pk),'dist to centre',np.percentile(dist,[50,90,100]).round(2),'gap range',Pa[pk,0].min(),Pa[pk,0].max(),'width',Pa[pk,1].min(),Pa[pk,1].max(),'closed',int(Pa[pk,9].sum()))
    # how close the bank can come to unseen film (oracle)
    for n in HELD: z=code(B,n); d=np.sqrt(((z[:,None]-Zc[pk][None])**2).sum(2)); j=d.argmin(1); y=phys(n); print(n,'oracle: dist',np.median(d.min(1)).round(2),'corr gap/width/teeth/chin',[round(float(np.corrcoef(Pa[pk][j,i],y[:,i])[0,1]),3) for i in (0,1,5,6)])
    np.savez(CA/'pick.npz',take=[ID[i][0] for i in pk],frame=[ID[i][1] for i in pk],code=Zc[pk],phys=Pa[pk])
    chin=np.array([np.median(cv2.cvtColor(tone(get(*ID[i]))[150:185,125:175].astype(np.uint8),cv2.COLOR_BGR2LAB).reshape(-1,3),0) for i in pk]); print('chin Lab spread',chin.std(0).round(1))
    o=np.argsort(Pa[pk,0]*1+Pa[pk,1]*.01); im=[cv2.resize(comp(tone(get(*ID[i])))[48:240,50:250],(150,144),interpolation=cv2.INTER_AREA) for i in pk[o]]; im+=[im[-1]*0]*(-len(im)%16); cv2.imwrite('cache/v1.jpg',np.vstack([np.hstack(im[r:r+16]) for r in range(0,len(im),16)]))
