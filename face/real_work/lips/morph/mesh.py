"""lm.npy -> one triangle net over all 176 mouths: V (176,n,2) card px, triangles; regression latent -> V; teeth px per mouth. Writes mesh.npz"""
import numpy as np,cv2,json,base64
from scipy.spatial import Delaunay
R='D:/galaxy_toyota_bot/face/'; P=np.load('lm.npy').astype(np.float64); M=json.load(open(R+'assets_red/path_b/mouths/neha_lips.json'))
OUT=[61,185,40,39,37,0,267,269,270,409,291,375,321,405,314,17,84,181,91,146]; UP=[78,191,80,81,82,13,312,311,310,415,308]; LO=[95,88,178,87,14,317,402,318,324]
CH=[150,149,176,148,152,377,400,378,379]; MID=[164,167,393,165,391,92,322,186,410,57,287,43,273,106,335,182,406,83,313,18,194,418,201,421,200,199,175,208,428,171,396,32,262,211,431,212,432,202,422,204,424,170,395,140,369]
ID=OUT+UP+LO+CH+MID; bx,by,bw,bh=M['box']
V=P[:,ID]; inb=lambda p:(p[...,0]>bx+6)&(p[...,0]<bx+bw-6)&(p[...,1]>by+6)&(p[...,1]<by+bh-10)
keep=inb(V).all(0); keep[:len(OUT+UP+LO)]=True; print('dropped',[ID[i] for i in np.where(~keep)[0]]); V=V[:,keep]; ID=[a for a,k in zip(ID,keep) if k]
g=[(bx+bw*i/8,by+bh*j/7) for j in range(8) for i in range(9) if i in(0,8) or j in(0,7)]; V=np.concatenate([V,np.repeat(np.array(g)[None],176,0)],1); n=V.shape[1]
nl=len(OUT+UP+LO); ref=V[[3,16,22,29,31,38]].mean(0); T=Delaunay(ref).simplices
def area(v): a,b,c=v[T[:,0]],v[T[:,1]],v[T[:,2]]; return (b[:,0]-a[:,0])*(c[:,1]-a[:,1])-(b[:,1]-a[:,1])*(c[:,0]-a[:,0])
sg=np.sign(area(ref)); T[sg<0]=T[sg<0][:,[0,2,1]]
fold=np.array([(area(v)<-3).sum() for v in V]); print('verts',n,'tris',len(T),'cells with folds',(fold>0).sum(),fold.max())
dec=lambda kv:np.frombuffer(base64.b64decode(kv[1]),np.int16)*kv[0]
C=dec(M['cells']).reshape(176,-1); D=V.reshape(176,-1); mu=D.mean(0)
X=np.c_[C,np.ones(176)]; 
for lam in(0,.5,2):
    W=np.linalg.solve(X.T@X+lam*np.eye(24)*np.r_[np.ones(23),0],X.T@D); r=(X@W-D).reshape(176,n,2); H=X@np.linalg.solve(X.T@X+lam*np.eye(24),X.T); loo=r/(1-np.diag(H))[:,None,None]; q=np.array(V)
    print('lam',lam,'rms lips',np.sqrt((r[:,:nl]**2).mean()).round(2),'left-out',np.sqrt((loo[:,:nl]**2).mean()).round(2),'shape sd',V[:,:nl].std(0).mean().round(2))
S=cv2.imread(R+'assets_red/path_b/mouths/neha_mouths_hd.webp',-1); teeth=[]; 
for j in range(176):
    c=S[j//16*210:j//16*210+210,j%16*235:j%16*235+235,:3]; m=np.zeros((210,235),np.uint8); cv2.fillPoly(m,[np.round((P[j][UP+LO[::-1]]-[bx,by])*1.25).astype(int)],1); l=cv2.cvtColor(c,cv2.COLOR_BGR2LAB).astype(int); teeth.append(((m>0)&(l[...,0]>140)&(l[...,1]<148)).sum()/1.5625)
teeth=np.array(teeth); gap=np.array(M['shape']['gap']); mg=P[:,14,1]-P[:,13,1]; print('gap agree',np.corrcoef(gap,mg)[0,1].round(3),'mp gap closed',mg[np.array(M['closed'])==1].round(1)); o=np.argsort(-teeth); print('most teeth',[(int(i),int(teeth[i]),gap[i]) for i in o[:20]])
np.savez('mesh.npz',V=V,T=T,ID=np.array(ID),teeth=teeth,C=C)
