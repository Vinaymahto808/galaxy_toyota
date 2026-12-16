"""picked mouths -> neha_mouths_hd.webp / neha_mouths_lo.webp (16 columns), cells in pick.npz order with the rest mouth first"""
from cells import *
from pick import code_basis,code
from PIL import Image
from pathlib import Path; HERE_=Path(__file__).parent
BOX=(221.6,332,188,168); COL=16                                                    # card px
def order():
    p=np.load(CA/'pick.npz'); r=int(((p['code']-code(code_basis(),'idle')[0])**2).sum(1).argmin()); return np.r_[r,np.delete(np.arange(len(p['code'])),r)]
def rgba():
    p=np.load(CA/'pick.npz'); x0,y0=round((BOX[0]-196)*Z),int((BOX[1]-300)*Z); w,h=int(BOX[2]*Z),int(BOX[3]*Z); s=slice(y0,y0+h),slice(x0,x0+w); out=[]
    print('mask at the box edge',[round(float(v),3) for v in (MASK[s][0].max(),MASK[s][-1].max(),MASK[s][:,0].max(),MASK[s][:,-1].max())],(x0,y0,w,h),(BOX[0]-196)*Z,(BOX[1]-300)*Z)
    fill=BODY[s].astype(np.float32); m=MASK[s][...,None]
    for i in order():
        c=tone(get(str(p['take'][i]),int(p['frame'][i])))[s]; c=np.where(m>.004,c,fill); out.append(np.dstack([c,m*255]).clip(0,255).round().astype(np.uint8))
    return out
if __name__=='__main__':
    A=rgba(); A+=[A[0]*0]*(-len(A)%COL); h,w=A[0].shape[:2]
    for tag,(ww,hh),q in (('hd',(w,h),86),('lo',(round(BOX[2]*.9),round(BOX[3]*.9)),74)):
        B=[a if tag=='hd' else cv2.resize(a,(ww,hh),interpolation=cv2.INTER_AREA) for a in A]; G=np.vstack([np.hstack(B[r:r+COL]) for r in range(0,len(B),COL)]); f=HERE_/f'neha_mouths_{tag}.webp'; Image.fromarray(cv2.cvtColor(G,cv2.COLOR_BGRA2RGBA)).save(f,quality=q,method=6,alpha_quality=80,exact=False); print(f.name,G.shape,(ww,hh),f.stat().st_size//1024,'KB')
