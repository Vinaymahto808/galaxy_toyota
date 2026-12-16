"""Answer library: t/lib/<i>.json chunks -> one HeyGen audio aud/a<i>.mp3 (0.3 s calm lead, chunks back to back, 0.7 s calm tail) + offsets. mklib.py <i>.."""
import sys,json,subprocess,re
FP=r'C:\Users\Galaxy\AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-9.0.2-full_build\bin'+'\\'; AUD=r'..\heygen_clips\aud'+'\\'
GREET=('main neha','namaste ji','aapko nayi car leni','ya service aur insurance')
def pcm(f): return subprocess.run([FP+'ffmpeg','-v','error','-i',f,'-f','s16le','-ac','1','-ar','24000','-'],capture_output=True).stdout
for i in sys.argv[1:]:
    J=json.load(open(f't/lib/{i}.json',encoding='utf-8')); S=[s for s in J['s'] if not s['t'].lower().startswith(GREET)]; assert all(s['p']=='openai' for s in S),S
    d=bytes(int(.3*24000)*2); off=[]
    for s in S: x=pcm('t/lib/'+s['f']); off.append([s['t'],round(len(d)/48000,3),round(len(x)/48000,3)]); d+=x
    d+=bytes(int(.7*24000)*2); subprocess.run([FP+'ffmpeg','-v','error','-y','-f','s16le','-ac','1','-ar','24000','-i','-','-b:a','128k',f'{AUD}a{i}.mp3'],input=d,check=True)
    J['off']=off; J['dur']=round(len(d)/48000,2); json.dump(J,open(f't/lib/{i}.json','w',encoding='utf-8'),ensure_ascii=False,indent=1); print(i,J['dur'],'s',off)
