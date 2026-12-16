import cv2,numpy as np,subprocess
from stream import FF
R=[]
for n in 'q_talk1 q_talk2 q_talk3 q_sorry q_happy r_sorry r_happy'.split():
    p=rf'..\heygen_clips\final\n_{n}.webm'; b=subprocess.run([FF,'-v','error','-c:v','libvpx-vp9','-i',p,'-vf','fps=1,scale=150:-2,format=bgra','-f','rawvideo','-'],capture_output=True).stdout
    h=266; F=np.frombuffer(b,np.uint8); F=F[:len(F)//(150*h*4)*150*h*4].reshape(-1,h,150,4)[:12]; r=[f[:210,:,:3].copy() for f in F]
    while len(r)<12: r.append(r[0]*0)
    cv2.putText(r[0],n,(4,200),0,.5,(0,255,0),1); R.append(np.hstack(r))
cv2.imwrite('t/ov.jpg',np.vstack(R))
