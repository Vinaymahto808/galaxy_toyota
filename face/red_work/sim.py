import json,cv2,numpy as np,sys
from stream import reader
R=json.load(open(r'..\assets_red\prepared\clips_neha_lp\hg_talk.json')); A=cv2.imread('t/mouths_hg.png',-1); BX,BY,BW,BH=196,296,248,212; S=[]
for n,st in ((sys.argv[1],13),(sys.argv[2],13)):
    for i,f in enumerate(reader(rf'..\assets_red\prepared\clips_neha_lp\hg_{n}.webm',4,892,640)):
        if i%st!=10 or len(S)%20==0 and len(S)>=20 and n==sys.argv[1]: continue
        m=R[n]['m'][min(i,len(R[n]['m'])-1)]; M=np.float32([[m[0],m[2],m[4]],[m[1],m[3],m[5]]]); ci=[0,6,12,20,26,16,3][(i//st)%7]; ri=(i//st)%4==3
        c=A[ri*BH:(ri+1)*BH,ci*BW:(ci+1)*BW]; L=np.zeros((892,640,4),np.uint8); L[BY:BY+BH,BX:BX+BW]=c; w=cv2.warpAffine(L,M,(640,892)); a=w[...,3:]/255.
        im=f[...,:3].copy(); o=(w[...,:3]*a+im*(1-a)).astype(np.uint8); S.append(cv2.resize(np.hstack([im[60:560,130:530],o[60:560,130:530]]),(360,225)))
        if len(S)==(20 if n==sys.argv[1] else 40): break
while len(S)%5: S.append(S[0]*0)
cv2.imwrite('t/sim.jpg',np.vstack([np.hstack(S[k:k+5]) for k in range(0,len(S),5)]))
