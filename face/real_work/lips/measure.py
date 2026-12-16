"""Mouth shape of every filmed frame, read off the pose-normalised picture by colour (lips / teeth / dark), no detector.
cache/m_<take>.npy rows: 0 dx,1 dy nose seat (crop px) 2 left 3 right 4 top 5 bottom of the lips 6 inner top 7 inner bottom (centre) 8 teeth share 9 dark share of the inner box
10 teeth px 11 dark px 12 inner width 13 chin y 14 corner y 15 nose match score.   All relative to the seated nose, in card px."""
import sys,numpy as np,cv2
from extract import CA,NAMES,Z
I0=np.load(CA/'c_idle.npy',mmap_mode='r')[0]; gray=lambda a:cv2.cvtColor(a,cv2.COLOR_BGR2GRAY).astype(np.float32)
NX,NY=100,18; TP=gray(I0)[NY:NY+42,NX:NX+100]                                   # nostrils
def seat(c):
    r=cv2.matchTemplate(gray(c)[0:90,70:230],TP,cv2.TM_CCOEFF_NORMED); _,s,_,p=cv2.minMaxLoc(r); x,y=p
    sub=lambda a,b,c:0 if a-2*b+c==0 else np.clip(.5*(a-c)/(a-2*b+c),-.5,.5)
    fx=sub(r[y,x-1],r[y,x],r[y,x+1]) if 0<x<r.shape[1]-1 else 0; fy=sub(r[y-1,x],r[y,x],r[y+1,x]) if 0<y<r.shape[0]-1 else 0
    return x+fx-(NX-70),y+fy-NY,s
def shift(c,dx,dy,flags=cv2.INTER_LINEAR): return cv2.warpAffine(c,np.float32([[1,0,dx],[0,1,dy]]),(300,250),flags=flags|cv2.WARP_INVERSE_MAP,borderMode=1)
K3=np.ones((3,3),np.uint8)
def lipmask(w):
    lab=cv2.cvtColor(w,cv2.COLOR_BGR2LAB).astype(np.float32); a=lab[...,1]; sk=np.median(a[60:80,60:240]);
    m=((a>sk+11)).astype(np.uint8); m[:56]=0; m[190:]=0; m[:,:50]=0; m[:,250:]=0; m=cv2.morphologyEx(m,cv2.MORPH_OPEN,K3); n,L,S,_=cv2.connectedComponentsWithStats(m)
    if n>1:
        k=1+np.argmax(S[1:,4]); keep=np.zeros_like(m)
        for j in range(1,n):
            x,y,ww,h,ar=S[j]
            if j==k or (ar>60 and abs(x+ww/2-150)<60): keep[L==j]=1
        m=keep
    return m,lab
def meas(w):
    m,lab=lipmask(w); ys,xs=np.where(m)
    if len(ys)<200: return None
    l,r=np.percentile(xs,.3),np.percentile(xs,99.7); t,b=ys.min(),ys.max(); L=lab[...,0]
    H=np.zeros_like(m); pts=cv2.convexHull(np.stack([xs,ys],1)); cv2.fillConvexPoly(H,pts,1); H=cv2.erode(H,K3)
    sk=np.median(lab[60:80,60:240,0]); ch=np.hypot(lab[...,1]-128,lab[...,2]-128); dark=(L<75)&(H>0); red=(lab[...,1]-128)
    teeth=(H>0)&(red<16)&(L>105)&(ch<26); inn=(dark|teeth).astype(np.uint8); inn[:,:int(l)+2]=0; cx=int(round((l+r)/2))
    inn2=cv2.morphologyEx(inn,cv2.MORPH_CLOSE,np.ones((9,3),np.uint8)); col=inn2[:,cx-8:cx+9].mean(1)>.45; yy=np.where(col)[0]
    if len(yy): it,ib=yy.min(),yy.max()+1
    else: it=ib=0
    wc=np.where(inn2.sum(0)>=2)[0]; iw=(np.percentile(wc,98)-np.percentile(wc,2)) if len(wc)>4 else 0
    cor=[np.mean(ys[np.abs(xs-v)<4]) if (np.abs(xs-v)<4).any() else np.nan for v in (l+2,r-2)]
    # chin: strongest skin -> shadow edge under the lips, centre columns
    p=cv2.GaussianBlur(L,(0,0),2)[:,cx-30:cx+31].mean(1); g=-np.gradient(p); s=b+22; ch_y=s+int(np.argmax(g[s:240])) if s<235 else 239
    return [l,r,t,b,it,ib,teeth.sum()/max(1,inn.sum()),dark.sum()/max(1,inn.sum()),teeth.sum(),dark.sum(),iw,ch_y,np.nanmean(cor)]
if __name__=='__main__':
    for n in (sys.argv[1:] or NAMES):
        if not sys.argv[1:] and (CA/f"m_{n}.npy").exists(): continue
        C=np.load(CA/f'c_{n}.npy',mmap_mode='r'); R=[]
        for c in C:
            if not c.any(): continue
            c=np.ascontiguousarray(c); dx,dy,s=seat(c); w=shift(c,dx,dy); q=meas(w) or [np.nan]*13; q=np.array(q,float); q[[0,1]]=q[[0,1]]/Z+196; q[[2,3,4,5,11,12]]=q[[2,3,4,5,11,12]]/Z+300; q[10]/=Z; R.append([dx,dy,*q,s])
        R=np.array(R,np.float32); np.save(CA/f'm_{n}.npy',R); g=R[:,7]-R[:,6]; print(n,len(R),'seat sd',R[:,0].std().round(1),R[:,1].std().round(1),'score',np.percentile(R[:,15],5).round(2),'width',np.percentile(R[:,3]-R[:,2],[5,50,95]).round(),'gap',np.percentile(g,[5,50,95]).round(1),'chin',np.percentile(R[:,13],[5,50,95]).round(),'nan',np.isnan(R).any(1).sum(),flush=True)
