"""filmed library vs a live run: how much the head moves (card px, degrees)"""
import sys,json,numpy as np,os
H=os.path.dirname(os.path.abspath(__file__)); Z=np.load(H+'/real.npz'); G=Z['G']
def f(P,fs,tag):
    k=max(1,int(round(fs/25))); P=P[::k]; r=np.degrees(np.arctan2(P[:,4]-P[:,3],200+P[:,2]+P[:,5])); v=np.hypot(*np.diff(P[:,:2],axis=0).T)*25
    w=[P[i:i+25] for i in range(0,len(P)-25,12)]; print(f'{tag:28s} up/down p5..p95 {np.percentile(P[:,1],5):.0f}..{np.percentile(P[:,1],95):.0f}  side {np.percentile(P[:,0],5):.0f}..{np.percentile(P[:,0],95):.0f}  roll {np.percentile(r,5):.1f}..{np.percentile(r,95):.1f}  speed px/s med {np.median(v):.0f} p95 {np.percentile(v,95):.0f}  travel in 1 s {np.median([np.ptp(a[:,1]) for a in w]):.0f} px')
f(G[:,:6],25,'filmed (11 answers)')
for r in sys.argv[1:]:
    d=json.load(open(f'{H}/runs/{r}/meta.json'))
    for q in d['Q']:
        J=[j for j in q['J'] if j[1] and j[3]]; t=np.array([j[0] for j in J]); P=np.array([j[4:10] for j in J]); u=np.arange(t[0],t[-1],.04); f(np.stack([np.interp(u,t,P[:,k]) for k in range(6)],1),25,'live '+q['q'][:22])
