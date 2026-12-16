import pickle,json,base64,numpy as np,os; h=os.path.dirname(os.path.abspath(__file__)); J=json.load(open(h+'/../hg_heads.json'))['t']; R=pickle.load(open(h+'/gain.pkl','rb')); Z=np.load(h+'/fit.npz')
def ctl(n,f): a=np.frombuffer(base64.b64decode(J[n]['h']),np.int16).reshape(-1,6)/40; g=f/2; i=int(g); j=min(i+1,len(a)-1); return a[i]*(1-g+i)+a[j]*(g-i)
# true heights of each take per frame, from the files
LIB=json.load(open('D:/galaxy_toyota_bot/face/assets_red/prepared/clips_neha_lp/hg_lib.json')); n_=Z['n']; T={}
for n in set(n_): i=np.flatnonzero(n_==n); T[n]=(int(round(LIB[n][0][1]*25)),Z['W'][i],Z['Y'][i])
for o in (-2,-1.5,-1,-.5,0,.5,1):
    M=[];A=[];B=[]
    for q in R:
        f=q[5][8]*25+o; b=ctl(q[2],f); f0,w,y=T[q[2]]; x=np.arange(len(w)); g=f-f0; A.append(q[6]-np.interp(g,x,w)); B.append(q[7]-np.interp(g,x,y)); M.append([.93*-b[1],q[3]*-b[5]])
    M=np.array(M)
    for nm,t in (('all',A),('bindi+nose',B)): t=np.array(t); s=np.linalg.lstsq(M,t,rcond=None)[0]; print(o,nm,np.round(s,2),'left rms %.1f'%(t-M@s).std())
print()
last=None
for k,q in enumerate(R):
    if (q[0],q[1])!=last: last=(q[0],q[1]); print('\n',q[:3])
    if k%2: continue
    f=q[5][8]*25; b=ctl(q[2],f); f0,w,y=T[q[2]]; raw=np.interp(f-f0,np.arange(len(w)),w); c=.93*-b[1]; c5=q[3]*-b[5]
    print('t%.2f f%.1f real %.0f pin %+.0f -> due %.1f shown %.1f | extra %.1f'%(q[4],f,raw,c,raw+c*1.0-c5*.42*1,q[6],q[6]-(raw+c-c5*.42)),end=' ; ')
