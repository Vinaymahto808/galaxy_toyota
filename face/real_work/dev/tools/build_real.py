"""Her filmed head movement as numbers (no picture): -> ../hg_real.json
 basis : how a 16 px grid of the card moves per unit of each control (6 of the face's affine track, jaw by mouth opening, slow body sway), measured with
         optical flow on 12 filmed answers (flow.npz) by robust regression
 lib   : the filmed curves of those controls, 25/s, with the mouth opening of that moment (for matching to the live voice) and sentence starts"""
import numpy as np,json,base64
from scipy.ndimage import gaussian_filter,gaussian_filter1d
RW=r'D:\galaxy_toyota_bot\face\red_work\t'; CL=r'D:\galaxy_toyota_bot\face\assets_red\prepared\clips_neha_lp'
Z=np.load('flow.npz'); O,C,R,gx,gy,N=[Z[k] for k in ('O','C','R','gx','gy','N')]; c0=np.array([316,322,1.]); H,W=len(gy),len(gx); XX,YY=np.meshgrid(gx,gy)
def ctl(T): t=T@c0-c0[:2]; L=(T[:,:,:2]-np.eye(2))*100; return np.c_[t,L[:,0,0],L[:,0,1],L[:,1,0],L[:,1,1]]
X=np.c_[ctl(R[:,:6].reshape(-1,2,3)),R[:,6],R[:,7]-.3]; roll=np.degrees(np.arctan2(X[:,4]-X[:,3],200+X[:,2]+X[:,5])); ok=np.abs(roll)<7; print('frames',len(X),'used',ok.sum())
S=X[ok].std(0); Xs=X/S; B=np.zeros((8,H,W,2)); Y=O.reshape(len(O),-1,2); Cw=C.reshape(len(C),-1)+1e-3; Cw=Cw*ok[:,None]; w=Cw.copy()
for it in range(5):
    A=np.einsum('ni,nv,nj->vij',Xs,w,Xs)+np.eye(8)*len(X)*.01; b=np.einsum('ni,nv,nvc->vic',Xs,w,Y); P=np.linalg.solve(A,b); E=Y-np.einsum('ni,vic->nvc',Xs,P); w=Cw/(1+(np.linalg.norm(E,axis=2)/2.5)**2)
B=np.moveaxis(P,1,0).reshape(8,H,W,2)/S[:,None,None,None]
import cv2; A0=cv2.imread('img/alpha.png',0); al=cv2.resize(A0,(641,893))[np.minimum(gy,892)][:,np.minimum(gx,640)]/255.
cf=C[ok].mean(0)*np.clip(al,.02,1); smc=lambda F,s:np.stack([gaussian_filter(F[...,k]*cf,s)/gaussian_filter(cf,s) for k in (0,1)],-1)
st=lambda a,b,x:(lambda t:t*t*(3-2*t))(np.clip((x-a)/(b-a),0,1))
edge=(st(0,40,XX)*st(640,600,XX)*st(892,790,YY)*st(0,24,YY))[...,None]; calm=(1-.5*st(480,600,YY))[...,None]
M=[smc(B[k],.75)*edge*calm for k in range(6)]
jaw=smc(B[6],.6)*(np.exp(-np.clip(np.abs(XX-318)-60,0,None)**2/(2*34**2))*st(372,400,YY)*st(580,470,YY))[...,None]; jaw[...,0]*=.6; M.append(jaw)
# slow own movement of chest, shoulders and hair that the head does not explain
res=(E*(Cw[...,None]>.3)).reshape(len(E),H,W,2); bm=(st(440,560,YY)*al)[...,None]; D=(res*bm)[ok]; names=N[ok][:,0]; D=np.clip(D,-10,10)
for n in set(names): i=names==n; D[i]=gaussian_filter1d(D[i],2.,axis=0)
F=D.reshape(len(D),-1); U,s,V=np.linalg.svd(F-F.mean(0),full_matrices=False); print('body modes share',(s[:4]**2/(s**2).sum()).round(2)); sc=(U[:,0]*s[0]); k=sc.std(); pc=smc(V[0].reshape(H,W,2)*k,1.)*edge*st(400,520,YY)[...,None]; M.append(pc); M=np.array(M)
# flow smoothing loses a third of the filmed nod (pitch slope 0.66 of the film, up-down 1.0): give the face's depth (what is left after the flat movement) back, x1.45 -> slope ~0.87 (pitch1/2.py)
fw=np.exp(-((XX-318)/95)**4-((YY-325)/115)**4); Aq=np.stack([np.ones_like(XX),XX-316,YY-322],-1).reshape(-1,3).astype(float)
for kk in range(6): q0=np.linalg.lstsq(Aq*fw.ravel()[:,None],M[kk].reshape(-1,2)*fw.ravel()[:,None],rcond=None)[0]; M[kk]+=.45*fw[...,None]*(M[kk]-(Aq@q0).reshape(H,W,2))
print('rms px of the body mode',np.sqrt((pc**2).sum(-1)).max().round(1))
lib=json.load(open(CL+r'\hg_lib.json',encoding='utf8')); G=[]; starts=[]
TAKES=['a5','a7','a9','a0','a14','a27','a3','a29','a11','a16','a2']
lim=lambda v,a,b:np.where(v>b*.7,b*.7+(b*.3)*np.tanh((v-b*.7)/(b*.3)),np.where(v<a*.7,a*.7+(a*.3)*np.tanh((v-a*.7)/(a*.3)),v))
CUTS=[]; tot=0; names_all=N[:,0]
for n in TAKES:
    T=np.load(RW+rf"\tr_{'hd_' if n[0]=='a' else ''}{n}.npy"); L=np.load(RW+rf'\lab_{n}.npy'); m=min(len(T),len(L)); c=gaussian_filter1d(ctl(T[:m]),.8,axis=0); r=np.degrees(np.arctan2(c[:,4]-c[:,3],200+c[:,2]+c[:,5])); print(n,m,'roll',r.min().round(1),r.max().round(1),'ty',c[:,1].min().round(),c[:,1].max().round(),'tx',c[:,0].min().round(),c[:,0].max().round(),'jumps',np.abs(np.diff(c[:,:2],axis=0)).max().round(1))
    i=(names_all==n)&ok; idx=N[i][:,1].astype(int); j=names==n; bc=np.interp(np.arange(m),idx,gaussian_filter1d(sc[j]/k,1.))
    c[:,0]=lim(c[:,0],-22,22); c[:,1]=lim(c[:,1],-36,20)
    bad=np.abs(r)>7; a=0; g=np.flatnonzero(np.diff(np.r_[1,bad,1].astype(int)))
    ss=[int(round(x[1]*25)) for x in lib[n]] if n in lib else [0,31,119,229]
    for a,b in zip(g[::2],g[1::2]):                                                  # usable stretches
        if b-a<50: continue
        G.append(np.c_[c,bc,L[:m,0]][a:b]); starts+=[int(tot+s-a) for s in ss if a<=s<b]; CUTS.append([int(tot),int(b-a)]); tot+=int(b-a)
G=np.concatenate(G); mx=np.abs(G).max(0); q=np.round(G/mx*32767).astype('<i2'); mb=np.abs(M).max((1,2,3)); qb=np.round(M/mb[:,None,None,None]*127).astype(np.int8)
# how far can it go before the picture folds
P=G[:,:6]; worst=[]; 
for c in (*P[::7],): 
    d=np.einsum('k,kyxc->yxc',c,M[:6]); worst.append(min((1+np.diff(d[...,1],axis=0)/16)[:, 8:34].min(),(1+np.diff(d[...,0],axis=1)/16).min()))
print('smallest local stretch over the library: min/p5/median',np.percentile(worst,[0,5,50]).round(2),'jaw at open=1',(1+np.diff(M[6][...,1],axis=0)/16).min().round(2),'jaw max px',M[6][...,1].max().round(1))
json.dump({'v':1,'gx':[0,16,W],'gy':[4,16,H],'ms':[round(float(x),5) for x in mb],'m':base64.b64encode(qb.tobytes()).decode(),'cs':[round(float(x),4) for x in mx],'n':len(G),'c':base64.b64encode(q.tobytes()).decode(),'cuts':CUTS,'starts':starts},open('../hg_real.json','w'),separators=(',',':'))
import os; print('hg_real.json',os.path.getsize('../hg_real.json')//1024,'KB',len(G),'frames',len(starts),'starts'); np.savez('real.npz',M=M,G=G,starts=starts)
# frames of every body loop in which her lids are down or half down: the renderer holds the last open eyes there and plays a filmed blink instead
L=np.load('lids.npz'); d=json.load(open('../hg_real.json')); d['lids']={}
for n in L:
    if n!='idle' and n[:2]!='x_': continue
    o=L[n]; th=min(.86*np.percentile(o,70),16.2); s=o<th; s=np.convolve(s,[1,1,1],'same')>0; e=np.flatnonzero(np.diff(np.r_[0,s,0].astype(int))); d['lids'][n]=[[int(a),int(b)] for a,b in zip(e[::2],e[1::2])]; print(n,round(th,1),d['lids'][n],round(s.mean(),2))
json.dump(d,open('../hg_real.json','w'),separators=(',',':'))
