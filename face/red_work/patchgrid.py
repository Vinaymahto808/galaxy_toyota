s=open('hd_build.py',encoding='utf-8').read()
i=s.index("    R=[]\n    for r in bank.ROWS:"); j=s.index("    m=np.zeros((892,640),np.float32); m[bank.BY")
new='''    # one family of real mouths (spread row), morphed only between neighbours; roundness = the same picture narrowed (never two mouths on top of each other)
    q=[even(cut(i)) for i in bank.ROWS[0]]; base=[q[0]]
    for a,b in zip(q,q[1:]): base+=[bank.mix(a.copy(),b.copy(),k/4,dis) for k in (1,2,3)]+[b]
    NR=7; u=xx/Z+224-316; v=yy/Z+320-394
    def narrow(c,s):
        fall=np.clip((1-np.hypot(u/80,v/62))/.62,0,1); fall=fall*fall*(3-2*fall); return cv2.remap(c,(xx+(1/s-1)*u*Z*fall).astype(np.float32),yy,cv2.INTER_CUBIC,borderMode=1).clip(0,255)
    G=[[narrow(c,1-.25*k/(NR-1)) if k else c for c in base] for k in range(NR)]
'''
s=s[:i]+new+s[j:]; s=s.replace('(4 roundness rows x 29 openings','(7 roundness rows x 29 openings'); open('hd_build.py','w',encoding='utf-8').write(s)
p='mkv3.py'; s=open(p,encoding='utf-8').read()
def r(x,y):
    global s; assert s.count(x)==1,(s.count(x),x); s=s.replace(x,y)
r("const rf = Math.round(w * 15) / 5, r0 = Math.min(2, Math.floor(rf)), ra = rf - r0, ci = col(o, r0, ra), key = v.dataset.n + p[1] + \",\" + ci + \",\" + rf;","const r0 = Math.round(w * 6), ci = col(o), key = v.dataset.n + p[1] + \",\" + ci + \",\" + r0;")
i=s.index("    if (ra > 0) {"); k=s.index("\n",i); s=s[:i]+s[k+1:]
r("4 roundness rows x 29 openings","7 roundness rows x 29 openings"); r("hg_mouths_hd.webp?v=1","hg_mouths_hd.webp?v=2")
X="""k=n.index('  // the net speaks in real lip height'); n=n[:k]+\'\'\'  // the net speaks in real lip height (0 shut .. 1 widest): the grid column that has it
  const col = (o) => { const h = N.m && N.m.H && N.m.H[0]; if (!h) return Math.round(o * (NC - 1)); let j = 0; while (j < NC - 1 && h[j] < o) j++; return j > 0 && o - h[j - 1] < h[j] - o ? j - 1 : j; };\'\'\'
"""
r("n=r(n,'const NC','const NC') if 'const NC' in n else n\n",X)
open(p,'w',encoding='utf-8').write(s)
