import cv2,sys,numpy as np
d,a,b,st=sys.argv[1],int(sys.argv[2]),int(sys.argv[3]),int(sys.argv[4]); r=[]
for i in range(a,b,st):
    f=cv2.imread(f'{d}/{i:04d}.jpg'); 
    if f is None: break
    c=f[430:800,190:560]; c=cv2.resize(c,(290,290),interpolation=cv2.INTER_AREA); cv2.putText(c,str(i),(6,20),0,.6,(255,0,0),2); r.append(c)
while len(r)%6: r.append(r[0]*0)
cv2.imwrite('sheet.jpg',np.vstack([np.hstack(r[i:i+6]) for i in range(0,len(r),6)]))
