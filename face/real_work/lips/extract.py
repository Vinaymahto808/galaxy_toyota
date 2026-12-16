"""Every filmed talking frame, pose-normalised (head track undone) at 1.25 px per card px, straight from the 1080p sources.
cache/c_<take>.npy  (N,250,300,3) card box 196,300,240,200   cache/f_<take>.npy (N,256,256,3) whole face, card box 138,130,360,360"""
import sys,os,json,subprocess,time,numpy as np,cv2
from pathlib import Path
FACE=Path(r'D:\galaxy_toyota_bot\face'); RW=FACE/'red_work'; SRC=FACE/'heygen_clips/final'; HERE=Path(__file__).parent; CA=HERE/'cache'
FF='ffmpeg'; cv2.setNumThreads(1)
A=np.load(RW/'t/A_hg.npy').copy(); A[1,2]+=40; A=np.vstack([A,[0,0,1]])         # source px -> card px
CX,CY,CW,CH=196,300,240,200; Z=1.25; BX,BY,BW,BH=170,130,780,880                   # crop of the source that ffmpeg hands over
TK=json.load(open(FACE/'assets_red/prepared/clips_neha_lp/hg_talk.json')); TQ=json.load(open(RW/'t/talk_q.json'))
def track(n):
    p=RW/f't/tr_hd_{n}.npy'
    if n[0]=='a' and p.exists(): return np.load(p)
    if n=='idle' or n.startswith('k_'): M=TK[n]['m']
    else: M=TQ[n]['m']
    M=np.array(M); return np.stack([np.stack([M[:,0],M[:,2],M[:,4]],1),np.stack([M[:,1],M[:,3],M[:,5]],1)],1)
def s2(sc,x0,y0): return np.array([[sc,0,-x0*sc+(sc-1)/2],[0,sc,-y0*sc+(sc-1)/2],[0,0,1.]])
C1=s2(Z,CX,CY); F1=s2(256/360,138,130); OFF=np.array([[1,0,BX],[0,1,BY],[0,0,1.]])
def src(n):
    q=subprocess.Popen([FF,'-v','error','-threads','1','-i',str(SRC/f'n_{n}.webm'),'-vf',f'crop={BW}:{BH}:{BX}:{BY},format=gbrp,format=bgr24','-f','rawvideo','-'],stdout=subprocess.PIPE); k=BW*BH*3
    while True:
        b=q.stdout.read(k)
        if len(b)<k: q.wait(); return
        yield np.frombuffer(b,np.uint8).reshape(BH,BW,3)
def run(n):
    if (CA/f'f_{n}.npy').exists(): return
    t=time.time(); T=track(n); C=np.lib.format.open_memmap(CA/f'tc_{n}.npy','w+',np.uint8,(len(T),250,300,3)); F=np.lib.format.open_memmap(CA/f'tf_{n}.npy','w+',np.uint8,(len(T),256,256,3)); k=0
    for i,f in enumerate(src(n)):
        if i>=len(T): break
        inv=np.linalg.inv(np.vstack([T[i],[0,0,1]]))@A@OFF                        # crop px -> canonical card px
        C[i]=cv2.warpAffine(f,(C1@inv)[:2],(300,250),flags=cv2.INTER_AREA if 0 else cv2.INTER_CUBIC,borderMode=1); F[i]=cv2.warpAffine(cv2.GaussianBlur(f,(0,0),.8),(F1@inv)[:2],(256,256),flags=cv2.INTER_LINEAR,borderMode=1); k=i+1
    C.flush();F.flush(); del C,F
    if k<len(T) and n!='idle': print('SHORT',n,k,len(T)); return
    for x in 'cf': os.replace(CA/f't{x}_{n}.npy',CA/f'{x}_{n}.npy')
    print(n,k,len(T),round(time.time()-t),'s',flush=True)
NAMES=['idle','greet']+['k_'+x for x in 'explain1 explain2 price book sorry happy ask place'.split()]+sorted((p.stem[2:] for p in SRC.glob('n_a*.webm')),key=lambda s:int(s[1:]))+['q_talk1','q_talk2','q_talk3','q_sorry','q_happy']
if __name__=='__main__':
    k,m=int(sys.argv[1]),int(sys.argv[2])
    for n in NAMES[k::m]:
        if (SRC/f'n_{n}.webm').exists(): run(n)
        else: print('no source',n)
