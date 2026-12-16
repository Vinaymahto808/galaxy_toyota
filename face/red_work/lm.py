"""68 landmarks per frame of a card-space HeyGen clip -> t/lm_<name>.npy (no face detector: the box follows the last frame)."""
import sys,numpy as np,cv2,torch,time,face_alignment
from stream import reader
torch.set_num_threads(3)
fa=face_alignment.FaceAlignment(face_alignment.LandmarksType.TWO_D,device='cpu',face_detector='blazeface')
def run(p,out):
    L=[]; box=np.array([190,110,450,430,1.]); t=time.time()
    for f in reader(p,4,892,640):
        a=f[...,3:]/255.; im=(f[...,2::-1]*a+200*(1-a)).astype(np.uint8)
        pts=fa.get_landmarks_from_image(im,detected_faces=[box])[0][:,:2]; L.append(pts)
        x0,y0=pts.min(0); x1,y1=pts.max(0); h=y1-y0; box=.5*box+.5*np.array([x0-.03*h,y0-.12*h,x1+.03*h,y1+.02*h,1.])
    L=np.array(L,np.float32); np.save(out,L); print(out,L.shape,round(time.time()-t),'s',flush=True)
if __name__=='__main__':
    for n in sys.argv[1:]: run(rf'D:\galaxy_toyota_bot\face\assets_red\prepared\clips_neha_lp\hg_{n}.webm',f't/lm_{n}.npy')
