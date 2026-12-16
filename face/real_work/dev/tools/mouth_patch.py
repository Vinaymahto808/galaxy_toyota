s=open('lips.js',encoding='utf8',newline='').read()
def r(a,b):
    global s
    assert s.count(a)==1,(s.count(a),a[:80]); s=s.replace(a,b)
# soft: shapes nearer to her middle mouth, the far ones more; closings are decided apart (p) and stay
r("P = M.p, shape = M.shape,","P = Object.assign({}, M.p, SOFT, root.NEHA_SOFT || {}), shape = M.shape,")
r("z[i] = c.mean[i] + (v - c.mean[i]) * c.gain[i] * P.gain; }","z[i] = c.mean[i] + (v - c.mean[i]) * c.gain[i] * P.gain * P.soft; }")
r("    let fb = null, fsr = 0;","    const far = Float32Array.from({ length: nc }, (_, j) => M.closed[j] ? -(P.cb || 0) : P.fg * Math.max(0, (shape.gap[j] - P.g0) / 10) ** 2 + P.fw * Math.max(0, (Math.abs(shape.width[j] - wm) - P.w0) / 10) ** 2);   // the widest and the most pursed mouths cost more, the closed ones nothing\n    let fb = null, fsr = 0;")
r("    const D2 = new Float32Array(nc * nc);","    const ws = Array.from(shape.width).sort((a, b) => a - b), wm = ws[nc >> 1]; const D2 = new Float32Array(nc * nc);")
r("let e = P.ine * D2[j * nc + pr] -","let e = far[j] + P.ine * D2[j * nc + pr] -")
r("  const FN = 1024, HOP = 0.02;","  /* 2026-12-16 owner: the mouth ~15 % calmer, softer peaks. ?mouth=0 as before */\n  const SOFT = typeof location !== \"undefined\" && /[?&]mouth=0(&|$)/.test(location.search) ? { soft: 1, fg: 0, g0: 99, fw: 0, w0: 99, cb: 0 } : { soft: 0.85, fg: 4, g0: 22, fw: 1, w0: 6, cb: 0.3 };\n  const FN = 1024, HOP = 0.02;")
open('lips_smooth.js','w',encoding='utf8',newline='').write(s)
