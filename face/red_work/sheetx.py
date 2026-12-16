"""sheetx.py <i>.. : 16 even frames of each HD take + last frame -> t/SX_a<i>.jpg"""
import sys,cv2,numpy as np; from stream import reader
for i in sys.argv[1:]:
    F=[cv2.resize((f[...,:3]*(f[...,3:]/255.)+200*(1-f[...,3:]/255.)).astype(np.uint8)[:800],(200,200),interpolation=3) for k,f in enumerate(reader(rf't\libhd\hg_hd_a{i}.webm',4,1114,800)) if k%6==0]
    R=[F[int(x)] for x in np.linspace(0,len(F)-1,16)]; cv2.imwrite(f't/SX_a{i}.jpg',np.vstack([np.hstack(R[:8]),np.hstack(R[8:])]))
