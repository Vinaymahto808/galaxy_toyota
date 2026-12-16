# head height of each expression body over its first 3 s (clip px, up = -)
import sys,os; here=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,here+'/../../test'); fs=sys.argv[1:]; sys.argv=['x','x']
import facelib as F,cv2,numpy as np
for f in fs:
    v=cv2.VideoCapture(f); y=[]
    for i in range(76):
        ok,im=v.read()
        if not ok: break
        s=640/im.shape[1]; im=cv2.resize(im,(F.W,F.H))
        try: y.append(F.measure(im)['_P'][F.STABLE].mean(0)[1]/F.Z)
        except Exception as e: (y.append(np.nan),print(repr(e)) if i==0 else 0)
    y=np.array(y); print(os.path.basename(f),'first %.0f'%y[0],'0-0.6s range %.1f'%np.ptp(y[:15]),'0-3s range %.1f'%np.ptp(y),np.round(y[::4]-y[0]).tolist())
