"""Neha's own HeyGen mouths -> atlas (2 rows: spread a/e, round o/u; columns: shut .. open), canonical card px box BX,BY,BW,BH.
Real frames of the greeting take (stabilised), flow-morphed between neighbours so the lips move continuously."""
import numpy as np,cv2
from stream import reader
BX,BY,BW,BH=196,296,248,212; SUB=4
ROWS=[[308,306,304,223,213,172,156,43],[308,102,98,96,90,205,73,270]]
def keys():
    T=np.load('t/tr_greet.npy'); need={k for r in ROWS for k in r}; K={}
    for i,f in enumerate(reader(r'..\assets_red\prepared\clips_neha_lp\hg_greet.webm',4,892,640)):
        if i in need: K[i]=cv2.warpAffine(f[...,:3],T[i],(640,892),flags=cv2.INTER_CUBIC|cv2.WARP_INVERSE_MAP)
    C=cv2.imread('t/canon.png')[...,:3]; tp=C[292:340,280:352]
    ring=np.zeros((892,640),np.uint8); cv2.ellipse(ring,(316,372),(88,62),0,0,360,1,-1); cv2.ellipse(ring,(316,380),(62,42),0,0,360,0,-1); ring[:335]=0; ring=ring>0
    for i in K:                                                   # seat the nose base, match the skin tone
        w=K[i]; r=cv2.matchTemplate(w[272:360,262:370],tp,cv2.TM_CCOEFF_NORMED); _,_,_,p=cv2.minMaxLoc(r); dx,dy=p[0]-18,p[1]-20
        w=cv2.warpAffine(w,np.float32([[1,0,-dx],[0,1,-dy]]),(640,892),flags=cv2.INTER_LINEAR).astype(np.float32); g=np.median(C[ring],0)/np.median(w[ring],0); print(i,(dx,dy),g.round(3)); K[i]=np.clip(w*g,0,255)
    return K
def mix(a,b,t,dis):
    ga,gb=[cv2.cvtColor(x.astype(np.uint8),cv2.COLOR_BGR2GRAY) for x in (a,b)]; f=dis.calc(ga,gb,None); r=dis.calc(gb,ga,None); y,x=np.mgrid[0:a.shape[0],0:a.shape[1]].astype(np.float32)
    A=cv2.remap(a,x-f[...,0]*t,y-f[...,1]*t,1,borderMode=1); B=cv2.remap(b,x-r[...,0]*(1-t),y-r[...,1]*(1-t),1,borderMode=1); s=t*t*(3-2*t); return A*(1-s)+B*s
def mask():
    y,x=np.mgrid[0:BH,0:BW].astype(np.float32); X=x+BX; Y=y+BY
    up=np.clip((Y-336)/15,0,1); hw=np.interp(Y,[320,350,385,420,445,470],[56,72,78,72,58,40]); sd=np.clip((hw-np.abs(X-316))/16,0,1); dn=np.clip((464-Y)/22,0,1)   # mouth + chin only: the jaw line and the neck stay the take's own
    m=up*dn*sd; return cv2.GaussianBlur(m*m*(3-2*m),(0,0),2)
if __name__=='__main__':
    K=keys(); dis=cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM); m=mask()[...,None]*255; R=[]
    c=lambda i:K[i][BY:BY+BH,BX:BX+BW]
    for r in ROWS:
        cells=[c(r[0])]
        for a,b in zip(r,r[1:]): cells+=[mix(c(a).copy(),c(b).copy(),k/SUB,dis) for k in range(1,SUB)]+[c(b)]
        R.append(np.hstack([np.dstack([x,m]) for x in cells]))
    A=np.vstack(R).clip(0,255).round().astype(np.uint8); print(A.shape,len(cells)); cv2.imwrite('t/mouths_hg.png',A); cv2.imwrite(r'..\assets_red\path_b\mouths\hg_mouths.webp',A,[cv2.IMWRITE_WEBP_QUALITY,90])
    cv2.imwrite('t/bank.jpg',np.vstack([cv2.resize(A[j*BH:(j+1)*BH,i*15*BW:(i*15+15)*BW,:3] if i==0 else A[j*BH:(j+1)*BH,14*BW:29*BW,:3],(1860,106)) for j in (0,1) for i in (0,1)]))
