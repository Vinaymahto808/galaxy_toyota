s=open('patchgrid.py',encoding='utf-8').read(); i=s.index('r("n=r(n,'); j=s.index("open(p,'w'",i)
s=s[:i]+r'''X="""k=n.index('  // the net speaks in real lip height'); n=n[:k]+\'\'\'  // the net speaks in real lip height (0 shut .. 1 widest): the grid column that has it
  const col = (o) => { const h = N.m && N.m.H && N.m.H[0]; if (!h) return Math.round(o * (NC - 1)); let j = 0; while (j < NC - 1 && h[j] < o) j++; return j > 0 && o - h[j - 1] < h[j] - o ? j - 1 : j; };\'\'\'
"""
r("n=r(n,'const NC','const NC') if 'const NC' in n else n\n",X)
'''+s[j:]
open('patchgrid.py','w',encoding='utf-8').write(s)
