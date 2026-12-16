# filmed lips | chosen cell laid on the same picture, a few frames
from mouthof import *
J=json.load(open(DEV+'tools/mouthof.json')); rows=[]
for name,fs in [(a.split(':')[0],[int(x) for x in a.split(':')[1].split(',')]) for a in sys.argv[2:]]:
    v=cv2.VideoCapture(CL+'hg_hd_'+name+'.webm'); F=[]
    while 1:
        ok,im=v.read()
        if not ok: break
        F.append(im)
    up=[];dn=[];hf=[]
    for f in fs:
        p=look(F[f],name,f); j=J[name]['c'][f]; q=C[j][...,:3]*A[j]+p*(1-A[j]); h=p*.5+q*.5; up.append(p);dn.append(q);hf.append(h)
        cv2.putText(q,f"{name} {f} c{j} e{J[name]['e'][f]}",(3,10),0,.35,(0,0,255),1)
    rows+=[np.hstack(up),np.hstack(dn),np.hstack(hf)]
w=max(r.shape[1] for r in rows); cv2.imwrite(sys.argv[1],np.vstack([np.pad(r,((0,0),(0,w-r.shape[1]),(0,0))) for r in rows]))
