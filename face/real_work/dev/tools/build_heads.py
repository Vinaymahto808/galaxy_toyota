"""Head track of every take that is not a body loop (greeting, nod, smile, filmed answers), numbers only -> ../hg_heads.json : what the renderer needs to bring
any two clips to the same head place at a change. h = the 6 controls of hg_real.json every 2nd frame (int16, /40), b = 11 brow/bindi/eye points every 4th frame (int8 /6)"""
from strip import *
import json,base64,glob
RW=r'D:\galaxy_toyota_bot\face\red_work\t'; PT=json.load(open(here+'/../hg_real.json'))['bp']; c0=np.array([316,322,1.])
dis=cv2.DISOpticalFlow_create(cv2.DISOPTICAL_FLOW_PRESET_MEDIUM); dis.setFinestScale(0); X0,Y0,WW,HH=200,186,240,118
def stream(n,size=(640,892)):
    p=subprocess.Popen([FF,'-v','error','-c:v','libvpx-vp9','-i',rf'..\assets_red\prepared\clips_neha_lp\hg_hd_{n}.webm','-vf',f'scale={size[0]}:{size[1]}','-f','rawvideo','-pix_fmt','bgra','-'],stdout=subprocess.PIPE); N=size[0]*size[1]*4
    while True:
        q=p.stdout.read(N)
        if len(q)<N: break
        f=np.frombuffer(q,np.uint8).reshape(size[1],size[0],4); al=f[...,3:].astype(np.float32)/255; yield (f[...,:3]*al+np.array([170,175,170],np.float32)*(1-al)).astype(np.uint8)
    p.wait()
st=json.load(open(r'..\assets_red\prepared\clips_neha_lp\hg_steady.json'))
def track(n):
    if n in st: m=np.array(st[n]['m']); return np.stack([np.stack([m[:,0],m[:,2],m[:,4]],1),np.stack([m[:,1],m[:,3],m[:,5]],1)],1)
    return np.load(RW+rf"\tr_{'hd_' if n[0]=='a' else ''}{n}.npy")[:,:2,:3].astype(float)
def gray(f,T): M=T.copy(); M[:,2]+=M[:,:2]@np.array([X0,float(Y0)]); return cv2.cvtColor(cv2.warpAffine(f,M,(WW,HH),flags=cv2.INTER_CUBIC|cv2.WARP_INVERSE_MAP),cv2.COLOR_BGR2GRAY)
ref=gray(next(stream('idle')),track('idle')[0]); out={}; show=[]
L=json.load(open(r'..\assets_red\prepared\clips_neha_lp\hg_lib.json',encoding='utf8'))
for n in ['greet','listen1','r_happy']+sorted(L,key=lambda x:int(x[1:])):
    T=track(n); t=T@c0-c0[:2]; l=(T[:,:,:2]-np.eye(2))*100; C=np.c_[t,l[:,0,0],l[:,0,1],l[:,1,0],l[:,1,1]]; C=cv2.GaussianBlur(C,(1,3),0.5); R=[]; nf=0
    for i,f in enumerate(stream(n)):
        nf+=1
        if i%4 or i>=len(T): continue
        g=gray(f,T[i]); fl=dis.calc(ref,g,None); r=[np.median(fl[y-Y0-6:y-Y0+7,x-X0-8:x-X0+9].reshape(-1,2),0) for x,y in PT]
        for k,(a,b,u,v,th) in {3:(9,10,17,24,.55),**{k:(12,9,22,25,.5) for k in range(7,11)}}.items():
            x,y=PT[k]
            if k==3: a=9;b=9
            tm=ref[y-Y0-b:y-Y0+b+1,x-X0-a:x-X0+a+1]; c=cv2.matchTemplate(g[max(0,y-Y0-u if k==3 and False else y-Y0-25):y-Y0+26,x-X0-22:x-X0+23],tm,cv2.TM_CCOEFF_NORMED); _,m,_,p=cv2.minMaxLoc(c); o=np.array([p[0]-(22-a),p[1]-(min(25,y-Y0)-b)],float)
            r[k]=o if m>th else (r[k] if k==3 else np.array([np.nan]*2))
        R.append(r)
        if n in('a7','greet','a0') and i%80==40: h=cv2.warpAffine(f,np.c_[T[i][:,:2],T[i][:,2]+T[i][:,:2]@np.array([X0,float(Y0)])],(WW,HH),flags=cv2.WARP_INVERSE_MAP|1); [cv2.circle(h,(int(x-X0+d[0]),int(y-Y0+d[1])),2,(0,255,0),-1) for (x,y),d in zip(PT,r) if np.isfinite(d).all()]; show.append(h)
    R=np.array(R,float); i=np.arange(len(R))
    for k in range(7,11):
        for c in (0,1): g=np.isfinite(R[:,k,c]); R[:,k,c]=np.interp(i,i[g],R[g,k,c]) if g.any() else 0
    R=cv2.GaussianBlur(R.reshape(len(R),-1),(1,3),0.6)
    out[n]={'n':len(T),'h':base64.b64encode(np.round(C[::2]*40).astype('<i2').tobytes()).decode(),'b':base64.b64encode(np.clip(np.round(R*6),-127,127).astype(np.int8).tobytes()).decode()}; print(n,len(T),nf,'head y',C[:,1].min().round(),C[:,1].max().round(),'bindi',R[:,7].min().round(1),R[:,7].max().round(1),'brow',R[:,[3,11]].min().round(1),R[:,[3,11]].max().round(1),'eye',R[:,15].min().round(1),R[:,15].max().round(1),flush=True)
json.dump({'v':1,'t':out},open(here+'/../hg_heads.json','w'),separators=(',',':')); print(os.path.getsize(here+'/../hg_heads.json')//1024,'KB'); cv2.imwrite(here+'/img/heads.jpg',np.vstack([np.hstack(show[i:i+5]) for i in range(0,len(show)-4,5)]))
