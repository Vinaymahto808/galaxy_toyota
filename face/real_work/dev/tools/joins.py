# test/venv python joins.py <run> <case> <t from voice idx> : face pictures round each change of clip -> dev/tools/joins_<run>_<case>.jpg
import sys,os; here=os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0,here+'/../../test'); R,seg=sys.argv[1],sys.argv[2:]; sys.argv=['x','runs/'+R]; os.chdir(here+'/../../test')
import analyse as A,numpy as np,cv2
rows=[]
for n in seg:
    r=A.Rec(n); L=[((x[0]-r.t0)/1000,x) for x in r.log if len(x)>14]; p=None
    for t,x in L:
        if p and x[2]!=p and x[2][0]=='a' or p and p[0]=='a' and x[2]!=p:
            K=[k for k,u in enumerate(r.T) if t-.03<=u<=t+.32]; K=K[4:13]+[int(np.searchsorted(r.T,t+z)) for z in (.5,.8,1.1,1.4,1.7)]; K=[k for k in K if k<len(r.T)]; ims=[]
            for k in K[:14]:
                im=r.img(k)[60:624,90:440].copy(); im=cv2.resize(im,None,fx=.5,fy=.5); cv2.putText(im,'%s %+.2f'%(x[2],r.T[k]-t),(3,14),0,.45,(0,0,255),1); ims.append(im)
            while len(ims)<14: ims.append(np.zeros_like(ims[0]))
            rows.append(np.hstack(ims))
        p=x[2]
cv2.imwrite(here+'/joins_%s.jpg'%R,np.vstack(rows)); print(len(rows),'joins')
