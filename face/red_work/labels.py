"""Per HeyGen talking frame: where her real mouth sits on the grid (opening 0..1, roundness 0..1), Viterbi-smoothed -> t/lab_<name>.npy"""
import json,sys
from bank2 import *
from lipfix import lip
G=np.load('t/grid2.npy').astype(np.float32); y0,y1,x0,x1=348-BY,452-BY,250-BX,382-BX; sz=(44,35)
def fe(c): l=cv2.cvtColor(cv2.resize(c,sz,interpolation=cv2.INTER_AREA).astype(np.uint8),cv2.COLOR_BGR2LAB).astype(np.float32); l-=np.median(l.reshape(-1,3),0); l[...,0]*=.6; return l.ravel()
F=np.array([[fe(G[k,j][y0:y1,x0:x1]) for j in range(29)] for k in range(4)]).reshape(116,-1); pos=np.array([[j/28,k/3] for k in range(4) for j in range(29)])
D2=((pos[:,None,0]-pos[None,:,0])**2*9+(pos[:,None,1]-pos[None,:,1])**2*2.5); R=json.load(open(r'..\assets_red\prepared\clips_neha_lp\hg_talk.json')); yr=None
def run(n,M):
    C=[]
    for i,f in enumerate(reader(rf'..\assets_red\prepared\clips_neha_lp\hg_{n}.webm',4,892,640)):
        m=M[min(i,len(M)-1)]; w=cv2.warpAffine(f[...,:3],np.float32([[m[0],m[2],m[4]],[m[1],m[3],m[5]]]),(640,892),flags=cv2.INTER_LINEAR|cv2.WARP_INVERSE_MAP).astype(np.float32); best=None
        for dy in (-6,-3,0,3,6):
            e=((F-fe(w[BY+y0+dy:BY+y1+dy,BX+x0:BX+x1]))**2).mean(1)+abs(dy)*1.5; best=e if best is None else np.minimum(best,e)
        C.append(best)
    C=np.array(C); lam=np.median(C.min(1))*1.2; V=C[0]; B=[]
    for c in C[1:]: t=V[:,None]+lam*D2; b=t.argmin(0); B.append(b); V=t[b,np.arange(116)]+c
    p=[int(V.argmin())]
    for b in B[::-1]: p.append(int(b[p[-1]]))
    L=pos[p[::-1]]; np.save(f't/lab_{n}.npy',L); print(n,len(L),'err',np.sqrt(np.median(C.min(1))).round(1),'open p10/50/90',np.percentile(L[:,0],[10,50,90]).round(2),'round mean',L[:,1].mean().round(2),flush=True)
if __name__=='__main__':
    T=np.load('t/tr_greet.npy'); run('greet',[[a[0,0],a[1,0],a[0,1],a[1,1],a[0,2],a[1,2]] for a in T])
    for n in R:
        if n.startswith('k_'): run(n,R[n]['m'])
