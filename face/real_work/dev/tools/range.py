import numpy as np,glob,os
from scipy.ndimage import gaussian_filter1d as G
P=np.array([[316,290,1],[316,400,1]],float)  # eyes mid, mouth
for n in ['greet','hd_a5','hd_a7','hd_a9','hd_a0','hd_a14','hd_a27','hd_a3','hd_a29','hd_a11']:
    T=np.load(f't/tr_{n}.npy'); roll=np.degrees(np.arctan2(T[:,1,0]-T[:,0,1],T[:,0,0]+T[:,1,1])); c=T@np.array([316,322,1.]); s=np.sqrt(np.linalg.det(T[:,:,:2]))
    v=np.linalg.norm(np.diff(G(c,1,axis=0),axis=0),axis=1)*25
    f=lambda x:np.percentile(x,[5,50,95]).round(2)
    print(n,len(T),'roll',f(roll),'nx',f(c[:,0]-316),'ny',f(c[:,1]-322),'scale',f(s),'speed px/s med/p95',np.percentile(v,[50,95]).round(1),'roll speed p95',np.percentile(abs(np.diff(G(roll,1)))*25,95).round(1),'sx/sy p5-95',f(np.linalg.norm(T[:,:,0],axis=1)/np.linalg.norm(T[:,:,1],axis=1)))
