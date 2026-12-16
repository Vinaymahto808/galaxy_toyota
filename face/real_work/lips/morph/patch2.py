s=open('patch.py',encoding='utf-8').read()
def r(a,b):
    global s; assert s.count(a)==1,(s.count(a),a[:70]); s=s.replace(a,b)
r('tz: 0.012, tv: 0.016, tj: 0.045,','tz: 0.016, tv: 0.02, tj: 0.045, pr: 0, g1: 12, g2: 0.45,')
r('''if (d) for (let k = 0, q = i * N2; k < N2; k++) to[k] += d * W[q + k]; } }''','''if (d) for (let k = 0, q = i * N2; k < N2; k++) to[k] += d * W[q + k]; }
        const gp = to[A.lo * 2 + 1] - to[A.up * 2 + 1] - g0, f = gp > o.g1 ? (o.g1 + (gp - o.g1) * o.g2) / gp : 1; if (f < 1) for (let k = 0; k < N2; k++) to[k] = V[k] + (to[k] - V[k]) * f;   // a wide open mouth: softly held back, all of it together
        if (o.pr) for (let k = 0; k < N2; k++) { const v = (to[k] - was[k]) / dt; was[k] = to[k]; sp[k] += (v - sp[k]) * (1 - Math.exp(-dt / 0.02)); to[k] += sp[k] * o.pr; } }''')
r('put = new Float32Array(N2), tmax','was = new Float32Array(cur), sp = new Float32Array(N2), tmax')
open('patch.py','w',encoding='utf-8').write(s)
