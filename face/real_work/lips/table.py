"""the final table: today's live pipeline vs the new one, held-out takes, both read off their own pictures with the same ruler"""
from tune import *
from oldsim import RW
import cv2,measure as MM; from cells import BODY
S=cv2.imread(str(RW.parent/'assets_red/path_b/mouths/hg_mouths_hd.webp'),-1).astype(np.float32); OP=np.zeros((7,29,10))
for r in range(7):
    for j in range(29):
        w=BODY.astype(np.float32).copy(); c=S[r*176:r*176+176,j*210:j*210+210]; a=c[...,3:]/255; y0,x0=37,45; w[y0:y0+176,x0:x0+210]=w[y0:y0+176,x0:x0+210]*(1-a)+c[...,:3]*a; q=np.array(MM.meas(w.clip(0,255).astype(np.uint8))); q[[0,1]]=q[[0,1]]/1.25+196; q[[2,3,4,5,11,12]]=q[[2,3,4,5,11,12]]/1.25+300; g=q[5]-q[4]
        OP[r,j]=[g,q[1]-q[0],q[3]-q[2],q[2],q[3],min(q[8]/1.5625,1200)/100,q[11],q[12],q[10]/1.25,g<1.5]
film=np.concatenate([phys(n) for n in HELD]); print('film p5/p95 gap',np.percentile(film[:,0],[5,95]).round(),'width',np.percentile(film[:,1],[5,95]).round(),'chin',np.percentile(film[:,6],[5,95]).round()); sh=[];
print(NAM); old=[];nw={k:[] for k in (0,1,2,3,4)}
for n in HELD:
    d=np.load(CA/f'old_{n}.npz'); s=OP[d['cell'][:,1],d['cell'][:,0]]; sh.append(s); old.append(met(s,n,d['t']))
    for k in nw: z,c=split(R[n])[k]; nw[k].append(met(Ph[decode(z,c,D,closed,*CAL[k],sil=feats(n)[:,NB])],n,(np.arange(len(z))+1)*.02-{0:0,1:0}.get(k,LEADS[k])))
s=np.concatenate(sh); print('today shown p5/p95 gap',np.percentile(s[:,0],[5,95]).round(),'width',np.percentile(s[:,1],[5,95]).round(),'chin',np.percentile(s[:,6],[5,95]).round())
print('TODAY',np.nanmean(old,0).round(2).tolist())
for k in nw: print('NEW sound delay',{0:"0 (head 0)",1:"0 (head .04)"}.get(k,LEADS[k]),np.nanmean(nw[k],0).round(2).tolist())
tw=[]
for a,b in TWIN.items(): s=phys(a); tw.append(met(s,b,(np.arange(len(s)))/25.))
print('CEILING second HeyGen render',np.nanmean(tw,0).round(2).tolist())
