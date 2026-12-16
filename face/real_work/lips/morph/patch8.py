s=open('patch.py',encoding='utf-8').read()
def r(a,b):
    global s; assert s.count(a)==1,(s.count(a),a[:70]); s=s.replace(a,b)
r('if (X.u >= 1) {\n        if (goal','shutT = X.g.gap < 1.5 ? shutT || now : 0; const pull = GP[X.cell] - g0 < 4 && X.g.gap > 1;\n      if (X.u >= 1 || pull && goal < 0) {\n        if (goal')
r('if (GP[X.cell] - g0 > 3) swap(0, now, true); }','if (GP[X.cell] - g0 > 3 && now - shutT > 130) swap(0, now, true); }')
r('since = -1e9, fresh = true;','since = -1e9, shutT = 0;')
r('const stuck = GP[X.cell] - g0 < 3 && gp > 2,','const stuck = pull || GP[X.cell] - g0 < 3 && gp > 2,')
r('&& gp > 1.5) {','&& (gp > 1.5 || pull)) {')
open('patch.py','w',encoding='utf-8').write(s)
