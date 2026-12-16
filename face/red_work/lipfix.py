"""Head pitch moves the mouth against the brows/nose plane: follow the take's own upper-lip edge (canonical y) frame by frame."""
import json,cv2,numpy as np
from stream import reader
P=r'..\assets_red\prepared\clips_neha_lp\hg_talk.json'; R=json.load(open('t/hg_talk_before_lip.json'))
def lip(w):
    a=cv2.cvtColor(w[334:404,296:337].astype(np.uint8),cv2.COLOR_BGR2LAB)[...,1].astype(float).mean(1); a=np.convolve(np.pad(a,2,'edge'),[.1,.2,.4,.2,.1],'valid'); th=a[:6].mean()*.5+a.max()*.5; i=np.argmax(a>th); return 334+i-(a[i]-th)/max(1e-3,a[i]-a[i-1]) if i else np.nan
y0=lip(cv2.imread('t/canon.png')); print('rest lip y',y0)
if __name__=="__main__":
  for n,r in R.items():
      if n=='idle': continue
      Y=[]
      for i,f in enumerate(reader(rf'..\assets_red\prepared\clips_neha_lp\hg_{n}.webm',4,892,640)):
          m=r['m'][min(i,len(r['m'])-1)]; Y.append(lip(cv2.warpAffine(f[...,:3],np.float32([[m[0],m[2],m[4]],[m[1],m[3],m[5]]]),(640,892),flags=cv2.INTER_LINEAR|cv2.WARP_INVERSE_MAP))-y0)
      d=np.array(Y); d=np.interp(np.arange(len(d)),np.where(~np.isnan(d))[0],d[~np.isnan(d)]); q=np.pad(d,4,'edge'); d=np.array([np.median(q[i:i+9]) for i in range(len(d))]); d=np.convolve(np.pad(d,3,'edge'),np.hanning(9)[1:-1]/np.hanning(9).sum(),'valid'); d=np.clip(d,-14,12)
      for m,e in zip(r['m'],d): m[4]=round(m[4]+m[2]*e,2); m[5]=round(m[5]+m[3]*e,2)
      print(n,'shift',d.min().round(1),np.median(d).round(1),d.max().round(1),flush=True)
if __name__=="__main__": json.dump(R,open(P,'w'),separators=(',',':'))
