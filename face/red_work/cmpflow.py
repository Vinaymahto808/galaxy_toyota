import stream as s,clips as c,numpy as np,cv2
fr=[f for i,f in enumerate(s.reader('../assets/prepared/clips_neha_lp/m3_listen_a.webm',4)) if i in (0,30,60,90)]
for f in fr:
    a=c.flows([f])[0]; b=cv2.resize(s.fl(f),(640,s.h)); raw=s.dis.calc(s.clahe.apply(s.gray(s.flat(f)[s.S])),s.g0,None)
    for (y,x) in ((470,322),(640,480),(600,120),(780,330)):
        print((y,x),'old',a[y,x].round(2),'new',b[y-s.Y0,x].round(2),'raw',np.median(raw[y-s.Y0-12:y-s.Y0+12,x-12:x+12].reshape(-1,2),0).round(2))
    print()
