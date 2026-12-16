import cv2,numpy as np,json,glob,os
from pathlib import Path
A=Path(r'D:\galaxy_toyota_bot\face\assets_red'); M=A/'path_b/mouths'; C=A/'prepared/clips_neha_lp'
b=json.load(open(M/'blinks_lp.json')); print({k:v for k,v in b.items() if k!='clips'}); cl=b['clips']; print(len(cl)); print(list(cl.items())[:4])
base=cv2.imread(str(M/'base.webp')); rows=[]; inf=[]
for n,v in cl.items():
    bb=v if isinstance(v,list) else v.get('b') or v.get('blinks')
    f=C/f'm3_{n}.mp4'
    tr=json.load(open(C/f'm3_{n}.track.json')) if (C/f'm3_{n}.track.json').exists() else {}
    if not bb or not f.exists() or 'e' not in tr: continue
    cap=cv2.VideoCapture(str(f)); fps=cap.get(5)
    for k,x in enumerate(bb[:2]):
        fi=round(x[1]*fps); cap.set(1,fi); ok,im=cap.read()
        if not ok: continue
        e=tr['e'][min(fi,len(tr['e'])-1)]; m=np.array([[e[0],e[2],e[4]],[e[1],e[3],e[5]]],float)
        w=cv2.warpAffine(im,m,(640,852),flags=cv2.INTER_CUBIC|cv2.WARP_INVERSE_MAP,borderMode=1)
        d=np.abs(w[255:290,235:407].astype(float)-base[255:290,235:407]).mean()
        c=w[185:255,225:417].copy(); c=cv2.resize(c,None,fx=1.5,fy=1.5); cv2.putText(c,f'{n} {x[3] if len(x)>3 else ""} {d:.1f}',(2,12),0,.4,(0,0,255),1); rows.append(c)
while len(rows)%6: rows.append(rows[0]*0)
rows=rows[:60]; cv2.imwrite('t/bk.png',np.vstack([np.hstack(rows[i:i+6]) for i in range(0,len(rows),6)]))
