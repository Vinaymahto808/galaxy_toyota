import cv2,json,numpy as np
M=json.load(open('old_lips.json'));g=np.array(M['shape']['gap']);w=np.array(M['shape']['width']);S=cv2.imread('D:/galaxy_toyota_bot/face/assets_red/path_b/mouths/neha_mouths_hd.webp',-1)
o=[j for j in np.argsort(g) if 1.6<=g[j]<=33]; print(len(o))
for p in range(2):
    r=[]
    for j in o[p*70:p*70+70]:
        c=S[j//16*210:j//16*210+210,j%16*235:j%16*235+235].astype(float);a=c[...,3:]/255;c=(c[...,:3]*a+200*(1-a)).astype(np.uint8)[10:120,45:190]; c=cv2.resize(c,None,fx=1.25,fy=1.25);cv2.putText(c,f'{j} g{g[j]:.0f} w{w[j]:.0f}',(3,12),0,.42,(255,0,0),1);r.append(c)
    while len(r)%10:r.append(r[0]*0)
    cv2.imwrite(f'lib{p}.jpg',np.vstack([np.hstack(r[i:i+10]) for i in range(0,len(r),10)]))
