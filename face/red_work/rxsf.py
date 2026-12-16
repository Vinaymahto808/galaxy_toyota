import subprocess,numpy as np,cv2,glob
FF=r"C:\Users\Galaxy\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-9.0.2-full_build\bin\ffmpeg.exe"
R=[]
for f in sorted(glob.glob('../heygen_clips/final/*.webm')):
    b=subprocess.run([FF,'-v','error','-c:v','libvpx-vp9','-i',f,'-vf','fps=2,scale=180:320','-f','rawvideo','-pix_fmt','bgra','-'],capture_output=True).stdout
    print(f,len(b))
    if not b: continue
    a=np.frombuffer(b,np.uint8).reshape(-1,320,180,4)[:10]; al=a[...,3:]/255.; c=(a[...,:3]*al+np.array([150,190,120])*(1-al)).astype(np.uint8)
    r=np.hstack(list(c)+[c[0]*0]*(10-len(c))); cv2.putText(r,f.split('rx_')[-1],(4,16),0,.5,(0,0,255),1); R.append(r)
cv2.imwrite('t/rf1.png',np.vstack(R[:4])); cv2.imwrite('t/rf2.png',np.vstack(R[4:]))
