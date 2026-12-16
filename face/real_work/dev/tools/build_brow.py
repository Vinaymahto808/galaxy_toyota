"""Where brows and bindi are in every second frame of every body loop (card px from the calm frame), so that two bodies can be brought together before they dissolve -> "brow" in ../hg_real.json"""
from strip import *
from lids import frames,track
import json,base64
PT=[(240,234),(272,228),(298,241),(320,240),(344,240),(372,227),(402,234),(234,272),(290,275),(350,275),(406,271)]
J=json.load(open(here+'/../hg_real.json')); dis=cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM); dis.setFinestScale(0); X0,Y0,WW,HH=200,186,240,118; ref=None; out={}
def crops(n):
    T=track(n)
    for i,f in enumerate(frames(n)):
        if i>=len(T): return
        if i%2: continue
        M=T[i].copy(); M[:,2]+=M[:,:2]@np.array([X0,Y0.__float__()])-np.array([120,120]); yield cv2.cvtColor(cv2.warpAffine(f,M,(WW,HH),flags=cv2.INTER_CUBIC|cv2.WARP_INVERSE_MAP),cv2.COLOR_BGR2GRAY)
for n in J['lids']:
    R=[]
    for g in crops(n):
        if ref is None: ref=g
        fl=dis.calc(ref,g,None); 
        r=[]
        for x,y in PT: a=fl[y-Y0-6:y-Y0+7,x-X0-8:x-X0+9].reshape(-1,2); r.append(np.median(a,0))
        # the bindi by its own picture: flow smooths a 6 px dot away
        t=ref[240-Y0-9:240-Y0+10,320-X0-9:320-X0+10]; c=cv2.matchTemplate(g[240-Y0-24:240-Y0+25,320-X0-17:320-X0+18],t,cv2.TM_CCOEFF_NORMED); _,v,_,p=cv2.minMaxLoc(c)
        if v>.6: r[3]=np.array([p[0]-8,p[1]-15],float)
        for k in range(7,11):                                                          # the corners of the eyes
            x,y=PT[k]; t=ref[y-Y0-9:y-Y0+10,x-X0-12:x-X0+13]; c=cv2.matchTemplate(g[y-Y0-25:y-Y0+26,x-X0-22:x-X0+23],t,cv2.TM_CCOEFF_NORMED); _,v,_,p=cv2.minMaxLoc(c)
            r[k]=np.array([p[0]-10,p[1]-16],float) if v>.55 else np.array([np.nan]*2)
        R.append(r)
    R=np.array(R,float); L=J['lids'][n]; i=np.arange(len(R))
    sh=np.array([any(a-1<=2*k<b+1 for a,b in L) for k in i]); R[sh,7:]=np.nan
    for k in range(7,11):
        for c in (0,1):
            g=np.isfinite(R[:,k,c]); R[:,k,c]=np.interp(i,i[g],R[g,k,c]) if g.any() else 0
    R=cv2.GaussianBlur(R.reshape(len(R),-1),(1,5),0.8).reshape(R.shape); out[n]=base64.b64encode(np.clip(np.round(R*8),-127,127).astype(np.int8).tobytes()).decode(); print(n,len(R),'bindi y',R[:,3,1].min().round(1),R[:,3,1].max().round(1),'brow y',R[:,[1,5],1].min().round(1),R[:,[1,5],1].max().round(1),'eyes y',R[:,7:,1].min().round(1),R[:,7:,1].max().round(1),'x',R[...,0].min().round(1),R[...,0].max().round(1))
J['brow']=out; J['bp']=PT; json.dump(J,open(here+'/../hg_real.json','w'),separators=(',',':')); print(os.path.getsize(here+'/../hg_real.json')//1024,'KB')
