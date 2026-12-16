s=open('mkv3.py',encoding='utf-8').read(); m="n=r(n,"; k=s.index("mid='''")
add='''a=r(a,'const V = [mk(), mk()]','const V = [mk(), mk(), mk()]')   # 0 = the calm loop, always loaded; 1/2 = the other takes
a=r(a,'const id = ++S.seq, i = 1 - S.f, v = V[i], o = V[S.f];','const id = ++S.seq, i = n === "idle" ? 0 : S.f === 1 ? 2 : 1, v = V[i]; S.pv = v;   // the calm loop has its own element, parked at its first frame: no loading when she starts to answer')
a=r(a,'v.style.zIndex = 4; o.style.zIndex = 3; v.classList.add("on"); S.f = i; stage.classList.add("hgon"); setTimeout(() => { if (S.seq === id) { o.classList.remove("on"); o.pause(); } }, 100); };','for (const z of V) z.style.zIndex = z === v ? 4 : 3; v.classList.add("on"); S.f = i; stage.classList.add("hgon"); setTimeout(() => { if (S.seq === id) for (const z of V) if (z !== v) { z.classList.remove("on"); z.pause(); if (z === V[0]) z.currentTime = 0; } }, 100); };')
a=r(a,'const v = V.find((x) => x.dataset.n === "greet");','const v = S.pv && S.pv.dataset.n === "greet" ? S.pv : null;')
'''
s=s[:k]+add+s[k:]; open('mkv3.py','w',encoding='utf-8').write(s)
