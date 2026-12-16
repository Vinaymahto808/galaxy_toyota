# how steady are the quiet clips, and do wide-jaw mouths sit right on them?
import cv2,json,numpy as np
from stream import reader
import bank2
from bank import BX,BY,BW,BH
G=np.load('t/grid2.npy').astype(np.float32); print(G.shape)
T=json.load(open(r'..\assets_red\prepared\clips_neha_lp\hg_talk.json')); print({k:(len(v['m']),v['in']) for k,v in T.items()})
m=np.array(T['idle']['m']); c=np.c_[m[:,0]*316+m[:,2]*400+m[:,4],m[:,1]*316+m[:,3]*400+m[:,5]]; print('idle mouth travel',np.ptp(c,0))
F=[f.copy() for f in reader(r'..\assets_red\prepared\clips_neha_lp\hg_idle.webm',4,892,640)]; print('idle frames',len(F))
rows=[]
for name,mk in (('narrow',bank2.mask()),('wide',bank2.mask2())):
    for r in (0,2):
        out=[]
        for j,fi in zip((0,5,10,16,22,28),(5,30,55,80,100,120)):
            f=F[fi][...,:3].astype(np.float32); a=m[fi]; A=np.float32([[a[0],a[2],a[4]],[a[1],a[3],a[5]]])
            full=np.zeros((892,640,4),np.float32); full[BY:BY+BH,BX:BX+BW,:3]=G[r][j]; full[BY:BY+BH,BX:BX+BW,3]=mk
            w=cv2.warpAffine(full,A,(640,892)); al=w[...,3:]; out.append((f*(1-al)+w[...,:3]*al)[120:540,110:530])
        rows.append(np.hstack(out))
cv2.imwrite('t/STEADY0.jpg',cv2.resize(np.vstack(rows).clip(0,255).astype(np.uint8),None,fx=.7,fy=.7,interpolation=cv2.INTER_AREA))
