"""Expression loops, second way (2026-12-15, owner: the first ones looked like retching). xb_build.py kept the whole talking take under the live
lips, so jaw, cheeks, throat and head went on saying OTHER words. Here head, jaw, throat and body are the calm loop's (nothing in it speaks);
only brows, eyes and forehead come from the take, laid on through both head tracks.
  python xc_build.py [name ...] -> clips_neha_lp/hg_{hd,lo}_x_<name>.webm + hg_bodies.json, preview t/xc_<name>.jpg"""
import sys,json,subprocess; from trk import *; import stream
from hd_build import frames,card,SRC,OUT,FF,writer
from xb_build import smooth
B={'concerned':('k_sorry',132,195),'apologetic':('k_sorry',180,232),'reassuring':('a30',34,123),'explaining':('k_explain2',27,109),'friendly':('q_talk2',38,114),
   'enthusiastic':('a9',26,112),'proud':('a5',52,144),'happy':('q_happy',142,220),'curious':('x_curious',99,136),'serious':('x_serious',52,130),'check':('x_check',19,100)}
Z=1.25; S=np.array([[Z,0,Z*.5-.5],[0,Z,Z*.5-.5],[0,0,1.]]); Si=np.linalg.inv(S); H3=lambda A:np.vstack([A,[0,0,1]])
TI=np.array([[[m[0],m[2],m[4]],[m[1],m[3],m[5]]] for m in json.load(open(OUT/'hg_steady.json'))['idle']['m']],float)
# brows, eyes, forehead in the calm pose (HD px); soft edge, ends above the nostrils and inside the hair
def mask():
    m=np.zeros((1114,800),np.float32); pts=np.array([(214,206),(250,172),(316,160),(384,172),(424,206),(432,256),(418,296),(372,308),(334,300),(316,292),(298,300),(260,308),(214,296),(202,256)],np.float32)*Z
    cv2.fillPoly(m,[pts.round().astype(np.int32)],1.); return cv2.GaussianBlur(cv2.erode(m,np.ones((15,15))),(0,0),8)
_y=(np.arange(90)*4+120)/Z; FH=(_y<200).astype(np.float32)[:,None]; FW=np.clip((214-_y)/22,0,1).astype(np.float32)[:,None,None]; MK=mask(); bx=slice(150,400),slice(220,570)
def main(names):
    J=OUT/'hg_bodies.json'; out=json.load(open(J)) if J.exists() else {}; I=[]
    for i,f in enumerate(stream.reader(str(OUT/'hg_hd_idle.webm'),4,1114,800)):
        if i>100: break
        I.append(f.copy())
    for n in names:
        src,a,b=B[n]; T=smooth(np.load(f't/trx_{src}.npy')); F=[]
        for i,f in enumerate(frames(SRC/f'n_{src}.webm')):
            if i>b: break
            if i<a: continue
            k=i-a; M=S@H3(TI[k])@np.linalg.inv(H3(T[i]))@Si; w=cv2.warpAffine(card(f)[:1114,:,:3],M[:2],(800,1114),flags=cv2.INTER_CUBIC).astype(np.float32)
            A=(S@H3(TI[k])@Si)[:2]; mk=cv2.warpAffine(MK,A,(800,1114))[...,None]; base=I[k].astype(np.float32)
            R=slice(120,480),slice(160,640); sm=lambda x:cv2.resize(x,(120,90),interpolation=cv2.INTER_AREA); e=sm((mk*(1-mk))[R])      # skin tone matched along the seam
            d=sm((base[...,:3]-w)[R]); d=cv2.GaussianBlur(d*e[...,None],(0,0),10)/np.maximum(cv2.GaussianBlur(e,(0,0),10),1e-4)[...,None]; 
            # the forehead keeps the calm loop's light (a raised chin made it shine); its creases stay the take's
            g=cv2.resize(mk[R][...,0],(120,90))*FH; l=cv2.GaussianBlur(sm((base[...,:3]-w)[R])*g[...,None],(0,0),5)/np.maximum(cv2.GaussianBlur(g,(0,0),5),1e-3)[...,None]; d=d*(1-FW)+l*FW
            D=np.zeros_like(w); D[R]=cv2.resize(d.astype(np.float32),(480,360),interpolation=cv2.INTER_CUBIC); d=D
            o=base.copy(); o[...,:3]=base[...,:3]*(1-mk)+(w+d)*mk; F.append(cv2.imencode('.png',o.clip(0,255).astype(np.uint8),[cv2.IMWRITE_PNG_COMPRESSION,1])[1])
        order=list(range(len(F)))+list(range(len(F)-2,0,-1)); hd=OUT/f'hg_hd_x_{n}.webm'; q=writer(hd,'36','25')
        for i in order: q.stdin.write(np.vstack([cv2.imdecode(F[i],-1),np.zeros((1,800,4),np.uint8)]).tobytes())
        stream.close(q); lo=OUT/f'hg_lo_x_{n}.webm'
        subprocess.run([FF,'-v','error','-y','-c:v','libvpx-vp9','-i',str(hd),'-an','-vf','scale=480:670:flags=lanczos','-c:v','libvpx-vp9','-pix_fmt','yuva420p','-crf','46','-b:v','0','-row-mt','1','-threads','4','-deadline','good','-cpu-used','3','-g','25','-auto-alt-ref','0','-cues_to_front','1','-metadata:s:v:0','alpha_mode=1',str(lo)],check=True)
        out['x_'+n]={'s':0,'m':[[round(float(x),4) for x in (A[0,0],A[1,0],A[0,1],A[1,1],A[0,2],A[1,2])] for A in TI[order]]}; json.dump(out,open(J,'w'),separators=(',',':'))
        ix=np.linspace(0,len(F)-1,8).astype(int); cv2.imwrite(f't/xc_{n}.jpg',np.hstack([cv2.resize(cv2.imdecode(F[i],-1)[130:620,180:620,:3],(220,245),interpolation=3) for i in ix]))
        print(n,len(order)/25,'s; HD',hd.stat().st_size//1024,'KB, light',lo.stat().st_size//1024,'KB',flush=True)
if __name__=='__main__': main(sys.argv[1:] or list(B))
