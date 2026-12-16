import sys,numpy as np; sys.path.insert(0,r'D:\galaxy_toyota_bot\face\real_work\test'); import facelib as F,os
A=np.load(os.path.dirname(os.path.abspath(__file__))+'/pp.npy'); R=[]
for a,b in A:
    x,y=F.measure(a),F.measure(b)
    if x and y: R.append([[m[k] for k in ('pitch','yaw','roll','y','x')] for m in (x,y)])
R=np.array(R)
for k,n in enumerate(('pitch','yaw','roll','y','x')): f,w=R[:,0,k],R[:,1,k]; print(n,'slope',np.polyfit(f,w,1)[0].round(2),'r',np.corrcoef(f,w)[0,1].round(2),'film range',np.ptp(np.percentile(f,[5,95])).round(1),'warp range',np.ptp(np.percentile(w,[5,95])).round(1))
