import sys,os,subprocess,numpy as np,cv2
sys.path.insert(0,r'D:\galaxy_toyota_bot\face\red_work'); here=os.path.dirname(os.path.abspath(__file__)); os.chdir(r'D:\galaxy_toyota_bot\face\red_work')
from red import FF
def clip(n,a,b,size=(640,892)):
    q=subprocess.run([FF,'-v','error','-c:v','libvpx-vp9','-i',rf'..\assets_red\prepared\clips_neha_lp\hg_hd_{n}.webm','-vf',f'trim=start_frame={a}:end_frame={b},scale={size[0]}:{size[1]}','-f','rawvideo','-pix_fmt','bgra','-'],capture_output=True).stdout
    f=np.frombuffer(q,np.uint8).reshape(-1,size[1],size[0],4); al=f[...,3:]/255.; return (f[...,:3]*al+np.array([170,175,170])*(1-al)).astype(np.uint8)
if __name__=='__main__':
    n,a,b,st=sys.argv[1],*map(int,sys.argv[2:5]); F=clip(n,a,b)[::st]; F=[cv2.resize(f,(320,446)) for f in F]
    R=[np.hstack(F[i:i+6]) for i in range(0,len(F)-5,6)]; cv2.imwrite(os.path.join(here,'img',f'f_{n}.jpg'),np.vstack(R))
