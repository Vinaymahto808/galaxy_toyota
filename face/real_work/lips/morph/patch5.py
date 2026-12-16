s=open('patch.py',encoding='utf-8').read()
def r(a,b):
    global s; assert s.count(a)==1,(s.count(a),a[:70]); s=s.replace(a,b)
r('sh0: 0.5, sh1: 9,','sh0: 0.5, sh1: 9, st: 1.35, bad: [32, 6, 46],')
r('else if ((now - since > o.keep || stuck)','else if ((now - since > o.keep || stuck || Math.max(gp, X.g.gap) > o.st * (GP[X.cell] - g0) + 1)')   # teeth are hard: they are not pulled long
r("if (b !== X.cell && (stuck || bc < c0 - o.hys))","if (b !== X.cell && (stuck || bc < c0 - o.hys || Math.max(gp, X.g.gap) > o.st * (GP[X.cell] - g0) + 1 && bc < c0))")
r("let e = o.tp * teeth[c] * teeth[c]","const sx = gp / Math.max(1, GP[c] - g0); let e = o.tp * teeth[c] * teeth[c] + (sx > 1.2 ? 12 * Math.min(3, sx - 1.2) : 0) + (o.bad.includes(c) ? 50 : 0)")
open('patch.py','w',encoding='utf-8').write(s)
