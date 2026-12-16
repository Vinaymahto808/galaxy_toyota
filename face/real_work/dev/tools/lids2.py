"""frames of the filmed takes in which her lids are down -> hg_heads.json "l" (a take cut there is not held with shut eyes)"""
from lids import *
H=json.load(open(here+'/../hg_heads.json'))
for n in H['t']:
    if n[0]!='a' and n!='greet': continue
    o,_=run(n); s=o<.8*np.percentile(o,70); e=np.flatnonzero(np.diff(np.r_[0,s,0].astype(int))); H['t'][n]['l']=[[int(a),int(b)] for a,b in zip(e[::2],e[1::2])]; print(n,H['t'][n]['l'][:6],s.mean().round(2),flush=True)
    json.dump(H,open(here+'/../hg_heads.json','w'),separators=(',',':'))
