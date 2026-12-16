import numpy as np,json,base64
z=np.load('mesh.npz'); V=z['V']; T=z['T']; C=z['C'].astype(np.float64); M=json.load(open('old_lips.json')); D=V.reshape(176,-1); X=np.c_[C,np.ones(176)]
W=np.linalg.solve(X.T@X+.5*np.eye(24)*np.r_[np.ones(23),0],X.T@D)[:23]
def b(a): k=float(np.abs(a).max())/32767; return [round(k,12),base64.b64encode(np.round(a/k).astype(np.int16).tobytes()).decode()]
x,y,w,h=M['box']; M['mesh']=dict(n=V.shape[1],v=b((V-[x,y]).ravel()),w=b(W.ravel()),t=base64.b64encode(T.astype(np.uint8).tobytes()).decode(),teeth=[int(i) for i in z['teeth']],at=dict(up=25,lo=35,l=0,r=10,chin=44),jaw=[40,40+9])
json.dump(M,open('neha_lips.json','w'),separators=(',',':')); import os; print(os.path.getsize('neha_lips.json')//1024,'KB')
