import stream as s,cv2,numpy as np
from red import A0,A1
R=[]
for q,ch in (('talk_videos/b9d8655db602d795.mp4',3),('clips_neha_rx2d/m3_nod_d.webm',4)):
    a=list(s.reader(A0/'prepared'/q,ch)); b=list(s.reader(A1/'prepared'/q,ch)); n=len(a); i=[n//7,n//3,n//2,2*n//3]
    g=lambda f:(s.flat(f) if ch==4 else f)[330:640,130:520]
    R+= [np.hstack([g(a[k]) for k in i]),np.hstack([g(b[k]) for k in i])]
    J=[cv2.absdiff(b[k+1][...,:3],b[k][...,:3])[640:].mean() for k in range(n-1)]; Jo=[cv2.absdiff(a[k+1][...,:3],a[k][...,:3])[640:].mean() for k in range(n-1)]
    print(q,'frame-to-frame body change new',np.mean(J).round(2),max(J).round(2),'old',np.mean(Jo).round(2),max(Jo).round(2))
cv2.imwrite('t/sheet.jpg',np.vstack(R))
