"""after turn1.py + build_real.py + build_brow.py: the turn of her head for the renderer -> hg_real.json "yaw" (her filmed turn at every library row, int8 /10 deg) and "turn" (how far each mesh point
moves sideways per degree: the depth of her own calm face, nose ~3.1 px, ears 0), plus the eyes-shut stretches of the takes in hg_heads.json"""
import numpy as np,json,base64,os; from scipy.interpolate import griddata; from scipy.ndimage import gaussian_filter,gaussian_filter1d
J=json.load(open('../hg_real.json')); S=json.load(open('src.json')); P=np.load('depth.npy'); Y=[]; RO=[]
for n,a,b in S:
    t=np.load(f'turn_{n}.npy'); i=np.arange(len(t))*2; f=lambda v:gaussian_filter1d(np.interp(np.arange(b+2),i[np.isfinite(v)],v[np.isfinite(v)]),1.6)[a:b]; y=f(t[:,0]); Y.append(y-np.median(y)); RO.append(f(t[:,1]))
Y=np.concatenate(Y); assert len(Y)==J['n']; print('library turn p5/50/95',np.percentile(Y,[5,50,95]).round(1)); J['yaw']=base64.b64encode(np.clip(np.round(Y*10),-127,127).astype(np.int8).tobytes()).decode()
G=np.load('real.npz')['G']; A=np.c_[G[:,[0,3,4]],np.ones(len(G))]; q=np.linalg.lstsq(A,Y,rcond=None)[0]; print('turn explained by the other controls r',np.corrcoef(A@q,Y)[0,1].round(2))
nx,ny=J['gx'][2],J['gy'][2]; gx=np.minimum(640,np.arange(nx)*16.); gy=4+16.*np.arange(ny); XX,YY=np.meshgrid(gx,gy); d=np.clip(118-P[:,2],0,None); hull=griddata(P[:,:2],d,(XX,YY)); near=griddata(P[:,:2],d,(XX,YY),method='nearest')
from scipy.spatial import cKDTree; dist=cKDTree(P[:,:2]).query(np.c_[XX.ravel(),YY.ravel()])[0].reshape(XX.shape); R=np.where(YY<200,110,np.where(YY>430,75,45)); fall=np.clip(1-np.maximum(dist-8,0)/R,0,1); fall=fall*fall*(3-2*fall)
D=np.where(np.isfinite(hull),hull,near*fall); D=gaussian_filter(D,.6); D[0]=D[-1]=0; D[:,0]=D[:,-1]=0; D=D*np.pi/180; print('px per degree: nose',D[20,20].round(2),'max',D.max().round(2),'stretch at 4 deg min/max',(1+4*np.diff(D,axis=1)/16).min().round(2),(1+4*np.diff(D,axis=1)/16).max().round(2)); print(D[4:34:2,8:32:2].round(1))
J['turn']=base64.b64encode(np.round(D/D.max()*127).astype(np.int8).tobytes()).decode(); J['ts']=round(float(D.max()),4); json.dump(J,open('../hg_real.json','w'),separators=(',',':')); print(os.path.getsize('../hg_real.json')//1024,'KB')
