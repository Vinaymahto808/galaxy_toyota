"""batch.py <worker> <of>: re-dress every clip of assets_red; identical files (hard links) once. Resumable (done/)."""
import os,sys,time
import stream,red
from red import A0,A1
k,n=int(sys.argv[1]),int(sys.argv[2]); D=red.W/"done"; D.mkdir(exist_ok=True)
order=["clips_neha_rx2d","talk_videos","clips_neha_lp","clips_neha_ltx","clips_neha_lp_cuts"]; seen={}; groups=[]
for d in order:
    for p in sorted((A0/"prepared"/d).glob("*.webm"))+(sorted((A0/"prepared"/d).glob("*.mp4")) if d=="talk_videos" else []):
        i=os.stat(p).st_ino
        if i in seen: seen[i].append(p)
        else: seen[i]=[p]; groups.append(seen[i])
for j,g in enumerate(groups):
    if j%n!=k: continue
    src=g[0]; tag=D/(src.parent.name+"__"+src.name)
    if tag.exists(): continue
    t=time.time(); dst=A1/src.relative_to(A0); c,mx=stream.run(src,dst,D/(src.parent.name+"_"+src.stem+".jpg"))
    for q in g[1:]:
        for s in ([".webm",".mp4"] if src.suffix==".webm" else [".mp4"]):
            x=(A1/q.relative_to(A0)).with_suffix(s); t2=x.with_name("tmp_"+x.name); t2.unlink(missing_ok=True); os.link(dst.with_suffix(s),t2); os.replace(t2,x)
    tag.write_text(f"{c} frames {time.time()-t:.0f}s flow {mx:.1f}"); print(j,len(groups),src.parent.name,src.name,tag.read_text(),flush=True)
print("WORKER DONE",flush=True)
