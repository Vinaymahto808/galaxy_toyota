s=open('old_split_hg.js',encoding='utf-8',newline='').read()
def rep(a,b):
    global s
    assert s.count(a)==1,(a[:60],s.count(a)); s=s.replace(a,b)
i=s.index('  const GREET = q.get("greet") === "1";'); j=s.index('\n',i)
s=s[:i]+'''  /* 2026-12-16 owner "starting me namaste wala webm video": her filmed namaste opens the talk again. The take has today's whole greeting (all four sentences, same voice clips), so one
     video runs from the folded hands to the end. The lag of before came from loading it at the click: now it lies decoded and parked on its first picture, and is used only then. ?greet=0 = calm clip */
  const GREET = q.get("greet") !== "0", HI = { v: null, ok: () => !!HI.v && HI.v.dataset.n === "greet" && (S.cur === "greet" || HI.v.readyState >= 4 && HI.v.currentTime < 0.05) }; S.HI = HI;'''+s[j:]
rep('|| !ok() || (S.cur !== "greet" && !L.got.greet && slow()))','|| !ok() || !HI.ok() || (S.cur !== "greet" && d[0] > 0))')
rep('await fetch(url(n), { priority: "low" }).then((x) => x.blob()).then(() => { L.got[n] = 1; })','''if (n === "greet") { if (S.met || navigator.connection && navigator.connection.saveData) continue; const v = HI.v = V[1]; v.loop = false; v.dataset.n = n; v.src = url(n); v.load(); for (let t = 0; t < 150 && v.readyState < 4 && !S.met; t++) await new Promise((d) => setTimeout(d, 100)); if (v.readyState >= 4) L.got[n] = 1; continue; }
      await fetch(url(n), { priority: "low" }).then((x) => x.blob()).then(() => { L.got[n] = 1; })''')
open('split_hg.js','w',encoding='utf-8',newline='').write(s)
