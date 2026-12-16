s=open('patch.py',encoding='utf-8').read()
def r(a,b):
    global s; assert s.count(a)==1,(s.count(a),a[:70]); s=s.replace(a,b)
r('use: [0, 8, 12, 50,','use: [0, 8, 50,')
r('58, 83, 76, 78,','58, 83, 78,')
r('4, 109, 148,','4, 148,')
r('swap(b, now, stuck && X.g.gap < 4)','swap(b, now, GP[X.cell] - g0 < 4)')
open('patch.py','w',encoding='utf-8').write(s)
