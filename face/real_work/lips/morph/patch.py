s=open('old_lips.js',encoding='utf-8').read()
def r(a,b):
    global s; assert s.count(a)==1,(s.count(a),a[:70]); s=s.replace(a,b)
r('  const IN = !(typeof','''  /* 2026-12-16 18:00 owner "the mouth must look like a real person speaking": root cause = the mouth jumped 12-15 times a second from one photo to another and stood still in between (chin up to 10 px in
     one picture, smile <-> round). MORPH: the voice's mouth is a SHAPE (124 points on lips, chin, skin: mesh in neha_lips.json), moving a little in every picture; the photo nearest to it is bent onto that shape,
     and a change of photo is dissolved only after both lie on the same lips, so there is never a second pair of lips. ?morph=0 = photos only, as before. No WebGL: the same */
  const MORPH = { tz: 0.016, tv: 0.02, tc: 0.011, tj: 0.045, pr: 0, g1: 11, g2: 0.45, ts: 0.05, fade: 60, keep: 170, hys: 2.5, tp: 1.4, tg: 0.8, sh0: 0.5, sh1: 9, st: 1.35, use: [0, 8, 50, 62, 118, 58, 83, 78, 81, 173, 74, 57, 130, 59, 4, 148, 149, 51, 13, 17, 113, 119, 54, 2, 145, 112, 40, 111, 170, 108, 22, 61, 140, 82], amp: 0.47 }, MON = !OLD && !(typeof location !== "undefined" && /[?&]morph=0(&|$)/.test(location.search));
  const IN = !(typeof''')
r('''    const far = Float32Array''','''    const X = MON && M.mesh ? mesher(M, sprite, cells, Object.assign({}, MORPH, root.NEHA_MORPH || {})) : null; if (X) { P.amp = X.o.amp; P.tau = P.tauc = X.o.tz; }
    const far = Float32Array''')
r('''      GT.done = u >= 1; GT.shown = shown; GT.at = now; }''','''      GT.done = u >= 1; GT.shown = shown; GT.at = now; }
    function mput(now) {   // the same with the moving shape
      if (GT && GT.snap >= 0) { X.snap(GT.snap); GT.snap = -1; } const free = !GT || GT.mode === "free"; X.move(now, free ? (talk ? S.z : null) : undefined, free ? -1 : GT.cell);
      const g = X.g; shown = st.cell = X.cell; st.gap = g.gap; st.width = g.width; st.chin = g.chin; st.open = Math.min(1, g.gap / 36); st.closed = g.gap < 1.5; st.rev = X.rev; if (GT) { GT.done = free || X.still; GT.shown = shown; GT.at = now; } }''')
r('function hear(an, now, delay) { listen(an, now, delay); put(now); }','let talk = false; function hear(an, now, delay) { listen(an, now, delay); talk = !!an; X && X.ok ? mput(now) : put(now); }')
r('closeAt = now; } put(now); }\n    function draw(ctx) {','closeAt = now; } put(now); }\n    function draw(ctx) { if (X && X.ok) return X.draw(ctx);')
r('return { hear, follow, analyse, draw, state: st,','return { hear, follow, analyse, draw, mesh: X, stream: (x, sr, k) => { bank(sr); const s = fresh(); return (at) => { step(s, x, at, k || 0); return s; }; }, state: st,')
r('  function make({ model: M, sprite }) {','''  // ---- the moving shape: one triangle net over all photos (face/real_work/lips/morph)
  function mesher(M, sprite, cells, o) {
    const E = M.mesh, n = E.n, dim = M.dim, nc = M.closed.length, V = dec(E.v), W = dec(E.w), B = M.box, A = E.at, cols = M.cols, rows = Math.ceil(nc / cols), b = typeof atob === "function" ? atob(E.t) : Buffer.from(E.t, "base64").toString("binary"), T0 = Array.from(b, (c) => c.charCodeAt(0)), tri = []; for (let i = 0; i < T0.length; i += 3) tri.push(T0.slice(i, i + 3)); const inner = (t) => t.every((v) => v >= 20 && v < 40), T = Uint16Array.from([...tri.filter((t) => !inner(t)), ...tri.filter(inner)].flat()), NI = 3 * tri.filter(inner).length;
    const N2 = n * 2, cur = new Float32Array(V.subarray(0, N2)), to = new Float32Array(N2), was = new Float32Array(cur), sp = new Float32Array(N2), tmax = Math.max(...E.teeth), GP = Float32Array.from({ length: nc }, (_, j) => V[(j * n + A.lo) * 2 + 1] - V[(j * n + A.up) * 2 + 1]), g0 = GP[0];
    const teeth = E.teeth.map((t) => t / tmax), X = { ok: true, o, cell: 0, old: 0, u: 1, rev: 0, still: true, g: { gap: 0, width: 0, chin: 0 }, cur, changes: 0 }; let at = 0, since = -1e9, shutT = 0;
    const geo = () => { X.g.gap = Math.max(0, cur[A.lo * 2 + 1] - cur[A.up * 2 + 1] - g0); X.g.width = cur[A.r * 2] - cur[A.l * 2]; X.g.chin = cur[A.chin * 2 + 1] - V[A.chin * 2 + 1]; };
    const swap = (j, now, quick) => { X.old = X.cell; X.cell = j; X.u = 0; X.q = !!quick; since = now; X.changes++; };
    X.snap = (j) => { cur.set(V.subarray(j * N2, j * N2 + N2)); X.cell = X.old = j; X.u = 1; X.rev++; geo(); };
    /* z = the voice's mouth (latent), null = nobody speaks, j >= 0 = go to photo j exactly */
    X.move = (now, z, j) => {
      const dt = Math.min(0.06, Math.max(0.001, (now - at) / 1000)); at = now; const goal = j >= 0 ? j : z ? -1 : 0; let tv = o.tv, tj = o.tj;
      if (goal >= 0) { to.set(V.subarray(goal * N2, goal * N2 + N2)); if (j < 0) tv = tj = o.ts; else tv = tj = 0.025; }
      else { to.set(V.subarray(0, N2)); for (let i = 0; i < dim; i++) { const d = z[i] - cells[i]; if (d) for (let k = 0, q = i * N2; k < N2; k++) to[k] += d * W[q + k]; }
        const gp = to[A.lo * 2 + 1] - to[A.up * 2 + 1] - g0, f = gp > o.g1 ? (o.g1 + (gp - o.g1) * o.g2) / gp : 1; if (f < 1) for (let k = 0; k < N2; k++) to[k] = V[k] + (to[k] - V[k]) * f;   // a wide open mouth: softly held back, all of it together
        if (o.pr) for (let k = 0; k < N2; k++) { const v = (to[k] - was[k]) / dt; was[k] = to[k]; sp[k] += (v - sp[k]) * (1 - Math.exp(-dt / 0.02)); to[k] += sp[k] * o.pr; } }
      if (goal < 0 && to[A.lo * 2 + 1] - to[A.up * 2 + 1] < cur[A.lo * 2 + 1] - cur[A.up * 2 + 1]) tv = o.tc;   // lips meet quicker than they part (m, b, p)
      const a = 1 - Math.exp(-dt / tv), aj = 1 - Math.exp(-dt / tj); let far = 0; for (let k = 0; k < N2; k++) { const p = k >> 1, d = to[k] - cur[k], m = Math.abs(d); if (m > far) far = m; cur[k] += d * (p >= E.jaw[0] && p < E.jaw[1] ? aj : a); } geo();
      if (X.u < 1) { X.u = Math.min(1, X.u + (dt * 1000) / o.fade); X.rev++; }
      shutT = X.g.gap < 1.5 ? shutT || now : 0; const pull = GP[X.cell] - g0 < 4 && X.g.gap > 1;
      if (X.u >= 1 || pull && goal < 0) {
        if (goal >= 0) { if (X.cell !== goal && (GP[goal] - g0 > 3 || X.g.gap < 3)) swap(goal, now); }
        else {   // the photo nearest to the wanted mouth; kept as long as it is good enough; much teeth cost more; shut lips cannot be pulled open, so they are left at once
          const gp = to[A.lo * 2 + 1] - to[A.up * 2 + 1] - g0, cost = (c) => { const sx = gp / Math.max(1, GP[c] - g0); let e = o.tp * teeth[c] * teeth[c] + (sx > 1.2 ? 12 * Math.min(3, sx - 1.2) : 0) + 0 + o.tg * Math.max(0, (gp - (GP[c] - g0)) / Math.max(4, gp)) ** 2 * 10 + o.tg * Math.max(0, (GP[c] - g0 - gp) / Math.max(4, GP[c] - g0)) ** 2 * 10 + (M.closed[c] && gp > 3 ? 9 : 0); for (let i = 0, q = c * dim; i < dim; i++) { const d = cells[q + i] - z[i]; e += d * d; } return e; };
          const stuck = pull || GP[X.cell] - g0 < 3 && gp > 2, c0 = cost(X.cell); if (gp < 1 && X.g.gap < 1.5) { if (GP[X.cell] - g0 > 3 && now - shutT > 130) swap(0, now, true); } else if ((now - since > o.keep || stuck || Math.max(gp, X.g.gap) > o.st * (GP[X.cell] - g0) + 1) && (gp > 1.5 || pull)) { let b = -1, bc = 1e9; for (const c of o.use) { const e = cost(c); if (e < bc) { bc = e; b = c; } } if (b !== X.cell && (stuck || bc < c0 - o.hys || Math.max(gp, X.g.gap) > o.st * (GP[X.cell] - g0) + 1 && bc < c0)) swap(b, now, GP[X.cell] - g0 < 4); }
        }
      }
      if (far > 0.04) X.rev++; X.still = far < 0.6 && X.u >= 1 && (goal < 0 || X.cell === goal);
    };
    if (typeof document === "undefined" || !sprite) return X;
    try {
      const cv = document.createElement("canvas"), w = cv.width = Math.round(sprite.width / cols), h = cv.height = Math.round(sprite.height / rows), gl = cv.getContext("webgl", { alpha: true, premultipliedAlpha: true, antialias: false, depth: false, preserveDrawingBuffer: true });
      if (!gl || gl.getParameter(gl.MAX_TEXTURE_SIZE) < Math.max(sprite.width, sprite.height)) throw 0;
      const sh = (t, x) => { const s = gl.createShader(t); gl.shaderSource(s, x); gl.compileShader(s); return s; }, pr = gl.createProgram();
      gl.attachShader(pr, sh(gl.VERTEX_SHADER, "attribute vec2 p,a,b;uniform vec2 s,g,ca,cb;varying vec2 u,v;void main(){u=(ca+clamp(a/s,.003,.997))/g;v=(cb+clamp(b/s,.003,.997))/g;gl_Position=vec4(p.x/s.x*2.-1.,1.-p.y/s.y*2.,0.,1.);}"));
      gl.attachShader(pr, sh(gl.FRAGMENT_SHADER, "precision mediump float;varying highp vec2 u,v;uniform sampler2D t;uniform float m,d;void main(){vec4 c=mix(texture2D(t,u),texture2D(t,v),m);gl_FragColor=vec4(c.rgb*d,c.a);}")); gl.linkProgram(pr); if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) throw 0; gl.useProgram(pr);
      const L = ["p", "a", "b"].map((k) => gl.getAttribLocation(pr, k)), U = {}; for (const k of ["s", "g", "ca", "cb", "m", "d"]) U[k] = gl.getUniformLocation(pr, k); L.forEach((l) => gl.enableVertexAttribArray(l)); const bv = gl.createBuffer(), bp = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, bv); gl.bufferData(gl.ARRAY_BUFFER, V, gl.STATIC_DRAW);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, T, gl.STATIC_DRAW); gl.bindTexture(gl.TEXTURE_2D, gl.createTexture()); for (const [k, v] of [[gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE], [gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
      gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, sprite); gl.uniform2f(U.s, B[2], B[3]); gl.uniform2f(U.g, cols, rows); gl.viewport(0, 0, w, h); if (gl.getError()) throw 0;
      cv.addEventListener("webglcontextlost", () => { X.ok = false; }); let drawn = -1;
      X.draw = (ctx) => { if (drawn !== X.rev) { drawn = X.rev; gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT); gl.bindBuffer(gl.ARRAY_BUFFER, bp); gl.bufferData(gl.ARRAY_BUFFER, cur, gl.DYNAMIC_DRAW); gl.vertexAttribPointer(L[0], 2, gl.FLOAT, false, 0, 0); gl.bindBuffer(gl.ARRAY_BUFFER, bv); gl.vertexAttribPointer(L[1], 2, gl.FLOAT, false, 0, X.old * N2 * 4); gl.vertexAttribPointer(L[2], 2, gl.FLOAT, false, 0, X.cell * N2 * 4);
        gl.uniform2f(U.ca, X.old % cols, Math.floor(X.old / cols)); gl.uniform2f(U.cb, X.cell % cols, Math.floor(X.cell / cols)); gl.uniform1f(U.m, X.u * X.u * (3 - 2 * X.u)); gl.uniform1f(U.d, 1); gl.drawElements(gl.TRIANGLES, T.length - NI, gl.UNSIGNED_SHORT, 0);
        const q = Math.min(1, X.g.gap / o.sh1); if (X.q) gl.uniform1f(U.m, 1); gl.uniform1f(U.d, o.sh0 + (1 - o.sh0) * q * q * (3 - 2 * q)); gl.drawElements(gl.TRIANGLES, NI, gl.UNSIGNED_SHORT, (T.length - NI) * 2); } /* teeth behind nearly shut lips lie in shadow */ ctx.drawImage(cv, B[0], B[1], B[2], B[3]); };
    } catch (e) { X.ok = false; }
    return X;
  }
  function make({ model: M, sprite }) {''')
open('lips.js','w',encoding='utf-8').write(s)
a=open('old_adapter.js',encoding='utf-8').read(); 
for x,y in (('neha_lips.json?v=1','neha_lips.json?v=2'),('const c = "r" + L.state.cell;','const c = L.state.rev === undefined ? "r" + L.state.cell : "m" + L.state.rev;')): assert a.count(x)==1; a=a.replace(x,y)
open('lips_adapter.js','w',encoding='utf-8').write(a)
