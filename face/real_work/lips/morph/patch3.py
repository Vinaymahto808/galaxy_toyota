s=open('patch.py',encoding='utf-8').read()
def r(a,b):
    global s; assert s.count(a)==1,(s.count(a),a[:70]); s=s.replace(a,b)
r('tv: 0.02, tj:','tv: 0.02, tc: 0.011, tj:')
r('      const a = 1 - Math.exp(-dt / tv), aj','      if (goal < 0 && to[A.lo * 2 + 1] - to[A.up * 2 + 1] < cur[A.lo * 2 + 1] - cur[A.up * 2 + 1]) tv = o.tc;   // lips meet quicker than they part (m, b, p)\n      const a = 1 - Math.exp(-dt / tv), aj')
open('patch.py','w',encoding='utf-8').write(s)
