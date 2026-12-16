"""python long.py <run>: per question: voice delay, fps, freezes, head steps, mouth against voice, clip changes; turn and tilt of live answers"""
import json,sys,numpy as np,os
r=json.load(open(os.path.dirname(os.path.abspath(__file__))+f'/runs/{sys.argv[1]}/r.json')); Z=r['Z']; tr=r['tr']; M=r['marks']+[[Z[-1][0]+1,'END']]; O=r['O']
for (a,q),(b,_) in zip(M[:-1],M[1:]):
    z=[x for x in Z if a<=x[0]<b]; s=[x for x in z if x[2]]; 
    if not s: print('!!',q,'never spoke'); continue
    g=np.array([x[1] for x in s]); t=[x for x in tr if a<=x[0]-O<b]; v0=next((x[0] for x in z if x[2] and x[7]>.01),0); T=np.array([x[0]-O-a for x in t]); st=[]
    for i in range(1,len(t)):
        if t[i][9]<60: st.append((np.hypot(t[i][5]-t[i-1][5],t[i][6]-t[i-1][6]),round(T[i]/1000,2),t[i][1]))
    live=[x for x in s if x[4]==0 and x[5]>.9]; lo=np.array([[x[6],x[7]] for x in live]) if len(live)>50 else None
    bad=[round((x[0]-a)/1000,2) for x in s if x[4]==0 and x[7]>.03 and x[5]<.5]
    # loud voice but shut mouth for > 0.3 s
    sh=0;mx=0
    for x in live: sh=sh+x[1] if x[7]>.05 and x[6]<.06 else 0; mx=max(mx,sh)
    ly=np.array([[x[12],np.degrees(np.arctan2(x[18+0]*0,1))] for x in t if x[3]==1]) if t else np.zeros((0,2))
    cl=[]; [cl.append((round((x[0]-a)/1000,2),x[3])) for i,x in enumerate(z) if i==0 or z[i-1][3]!=x[3]]
    print(f"{q[:36]:36s} voice +{(v0-a)/1000:.2f}s fps {1000*len(g)/g.sum():.0f} worst {g.max()} over100ms {(g>100).sum()} | step max {max(st)[0] if st else 0:.1f} at {max(st)[1:] if st else ''} | turn {np.percentile(ly[:,0],[5,95]).round(1).tolist() if len(ly)>60 else '-'} | mouth r {np.corrcoef(lo.T)[0,1].round(2) if lo is not None else '-'} shut-while-loud {mx} ms, no mouth at {bad[:3]}({len(bad)}) | {cl}")
