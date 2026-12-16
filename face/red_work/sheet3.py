import sys,cv2,numpy as np; from stream import reader
n,st=sys.argv[1],int(sys.argv[2]); R=[]
for i,f in enumerate(reader(rf'..\assets_red\prepared\clips_neha_lp\hg_hd_{n}.webm',4,1114,800)):
    if i%st==0: a=f[...,3:]/255.; R.append(cv2.resize((f[...,:3]*a+200*(1-a)).astype(np.uint8)[:800],(230,230),interpolation=3))
print(i+1,'frames'); R+= [R[-1]*0]*(-len(R)%8); cv2.imwrite(f't/S3_{n}.jpg',np.vstack([np.hstack(R[k:k+8]) for k in range(0,len(R),8)]))
