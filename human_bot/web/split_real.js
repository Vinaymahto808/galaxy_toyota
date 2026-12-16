/* 2026-12-15 owner "the opening video looks fully real, the other answers do not": while Neha speaks a LIVE answer her head, jaw, neck, hair,
   shoulders and eyes move as in her filmed takes.
   One WebGL picture: the body video + her live mouth (split_hg.js S.lips) + the expression muscles (split_expr.js) + filmed blinks, drawn on a
   16 px mesh. How the mesh moves was measured on 11 filmed answers (hg_real.json: optical flow -> 8 controls: six of the face's own track, jaw by
   mouth opening, slow sway of the chest). WHAT she does comes from the filmed curves of these controls: at a sentence start, a phrase, a pause or a
   stress the place in the library is looked up whose pose, speed and last half second of mouth opening are nearest to now, and played on from there.
   Only numbers come from the takes, no picture of her jaw or throat. The blinks are her own lids (hg_blink.webp, 3 blinks of 11 frames).
   It starts and ends at warp zero = exactly the plain video. ?real=0 off. Off by itself: no WebGL, reduced motion, slow device. window.__hhHG.R for checks. */
(() => {
  const S = window.__hhHG, q = new URLSearchParams(location.search); if (!S || !S.x || S.R || q.get("real") === "0") return;
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const { V, T, box } = S.x, W = 640, H = 892, B = document.body, sm = (x) => { x = Math.max(0, Math.min(1, x)); return x * x * (3 - 2 * x); };
  const R = S.R = { on: false, g: 0, k: null, phrase: -1, shut: 0, gain: +q.get("rgain") || 0.95, turn: q.has("rturn") ? +q.get("rturn") : 0.6, ygain: q.has("ryaw") ? +q.get("ryaw") : 0.45, ms: 17, log: [], pose: new Float32Array(8), tick, full: q.get("real") === "full", frames: 0, ups: 0, up: 0, all: 0 };
  /* 2026-12-16 owner "reactions smoother and more real". Each has its own switch: ?body=0 collar, shoulders and hair follow the head, breath; ?blink=0 one clock for
     filmed and drawn blinks; ?hold=0 head movement by phrases with small rests (the looks: split_expr.js); ?mouth=0 calmer mouth (lips.js). */
  const on = (k) => q.get(k) !== "0", BODY = on("body"), BLINK1 = on("blink"), CALM = on("hold");
  const cv = document.createElement("canvas"); cv.className = "hg hgr on"; cv.setAttribute("aria-hidden", "true"); cv.style.zIndex = 8; cv.style.visibility = "hidden"; cv.style.transition = "none";
  const css = document.createElement("style"); css.textContent = ".hgw.real > video.hg, .hgw.real > .hgm { opacity:0 !important; transition:none !important; } .hgw.realx > video.hg { transition:none !important; }"; document.head.append(css);
  const gl = cv.getContext("webgl", { alpha: true, premultipliedAlpha: true, antialias: false, depth: false, powerPreference: "high-performance" }); if (!gl) { R.err = "no webgl"; return; }
  // ------------------------------------------------------------------ picture
  const VS = `attribute vec2 a;attribute vec4 x0,x1,y0,y1;attribute float tn;uniform vec4 c0,c1,e0,e1,far,bd;uniform vec2 yw;varying vec2 f,fo;
  void main(){f=a;float w=1.-smoothstep(430.,880.,a.y);fo=a+vec2(dot(e0,x0)+dot(e1,x1)+tn*yw.y,dot(e0,y0)+dot(e1,y1))+far.zw*w;vec2 p=a+vec2(dot(c0,x0)+dot(c1,x1)+tn*yw.x,dot(c0,y0)+dot(c1,y1))+far.xy*w;
  float sx=abs(a.x-318.),b=max(smoothstep(400.,570.,a.y),smoothstep(95.,165.,sx)*smoothstep(250.,470.,a.y))*(1.-smoothstep(760.,884.,a.y)),ed=smoothstep(0.,48.,min(a.x,640.-a.x));vec2 bw=vec2(b*ed,b);p+=bw*bd.xy;fo+=bw*bd.zw;
  gl_Position=vec4(p.x/320.-1.,1.-p.y/446.,0.,1.);}`;
  // s = body now, o = body before a change (xf), h = her last open eyes (hold), l = mouth, b = blinks. Muscles d: the same formulas as split_expr.js
  const FS = `precision highp float;varying vec2 f,fo;uniform sampler2D s,o,h,l,b;uniform float xf,hold,la,bw,fx;uniform vec2 mo[13],bp[13],en[2],eh[2];uniform vec2 bc;uniform float k[12];uniform vec4 lb,mi;uniform vec2 mt;
  float g(vec2 p,float x,float y,float a,float b){vec2 q=(p-vec2(x,y))/vec2(a,b);return exp(-dot(q,q));}
  float eye(vec2 p,float x,float s){float v=p.y-268.+.06*s*(p.x-x);vec2 r=vec2((p.x-x)/47.,v<0.?v/27.:v/22.);return smoothstep(0.,.28,1.-length(r));}
  // two bodies hold brows, bindi and eyes up to 13 px apart: during a change both are brought to the same place (xf of the way), so nothing is seen twice
  vec2 morph(vec2 c){vec2 a=vec2(0.);float s=0.;for(int i=0;i<13;i++){vec2 r=(c-bp[i])/vec2(17.,13.);float w=exp(-dot(r,r));a+=w*mo[i];s+=w;}return a/max(s,.35);}
  void main(){vec2 p=vec2(mi.x*(f.x-mt.x)+mi.z*(f.y-mt.y),mi.y*(f.x-mt.x)+mi.w*(f.y-mt.y));vec2 d=vec2(0.);
  vec2 e=min(f-vec2(196.,190.),vec2(444.,430.)-f);float m=min(e.x,e.y);
  if(fx>0.&&m>0.){
  if(p.y<325.){
  float il=g(p,296.,240.,24.,20.),ir=g(p,342.,240.,24.,20.),ol=g(p,243.,229.,24.,15.),or=g(p,397.,229.,24.,15.);
  float bl=g(p,268.,233.,42.,19.),br=g(p,372.,233.,42.,19.);
  d.y-=k[0]*(7.5*(il+ir)-2.4*(ol+or)); d.y-=k[1]*7.5*(bl+br); d+=k[2]*(vec2(4.,3.6)*il+vec2(-4.,3.6)*ir); d.y-=k[3]*8.*br;
  d.y-=k[4]*(3.2*(g(p,262.,259.,26.,9.)+g(p,378.,259.,26.,9.))-.8*(g(p,262.,279.,26.,8.)+g(p,378.,279.,26.,8.)));
  d.y+=k[5]*(1.3*(g(p,262.,259.,26.,8.)+g(p,378.,259.,26.,8.))-3.*(g(p,262.,284.,30.,10.)+g(p,378.,284.,30.,10.)));
  d+=vec2(k[10]*8.5,k[11]*4.5)*(g(p,263.,268.,17.,9.)+g(p,377.,268.,17.,9.));}
  if(p.y>230.&&abs(k[6])+abs(k[7])+abs(k[8])+abs(k[9])>.004){
  float ml=g(p,272.,380.,32.,30.),mr=g(p,364.,380.,32.,30.),cl=g(p,246.,338.,38.,36.),cr=g(p,390.,338.,38.,36.);
  d+=k[6]*(vec2(-5.,-8.)*ml+vec2(5.,-8.)*mr+vec2(-1.,-3.)*cl+vec2(1.,-3.)*cr); d.y+=k[7]*6.*(ml+mr)-k[7]*1.6*g(p,318.,384.,28.,26.);
  d+=k[8]*vec2(5.,-7.)*mr; d.y-=k[9]*(p.y-382.)*.38*g(p,318.,382.,58.,24.);}
  d*=smoothstep(0.,14.,m);}
  vec2 q=f-d,c=p-d,u=q/vec2(640.,892.);vec2 z2=vec2(640.,892.);vec4 t;if(xf<1.){float xq=smoothstep(.3,.58,xf);vec2 a=c.y>130.&&c.y<330.?morph(c):vec2(0.);vec2 w=(fo-xf*a)/z2;t=mix(texture2D(o,vec2(w.x,1.-w.y)),texture2D(s,u+(1.-xf)*a/z2),xq);}else t=texture2D(s,u);
  vec2 e0=c.x<320.?en[0]:en[1],e1=c.x<320.?eh[0]:eh[1];vec2 ce=c-e0;if(ce.y>236.&&ce.y<300.&&ce.x>208.&&ce.x<432.){float w=max(eye(ce,261.,1.),eye(ce,379.,-1.));
    if(hold>0.)t=mix(t,texture2D(h,u+(e1-e0)/z2),w*hold);
    if(bw>0.){vec4 z=texture2D(b,(clamp((ce-vec2(208.,236.))/vec2(224.,64.),.004,.996)+bc)/vec2(11.,3.))*bw;t=z+t*(1.-z.a);}}
  vec2 r=(c-lb.xy)/lb.zw;if(la>0.&&r.x>0.&&r.y>0.&&r.x<1.&&r.y<1.){vec4 z=texture2D(l,r)*la;t=z+t*(1.-z.a);}
  gl_FragColor=t;}`;
  const U = {}; let P = null, N = 0, D = null, blinkImg = null, tex = {}, lipKey = null;
  const b64 = (s) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));
  function init() {
    const sh = (t, x) => { const o = gl.createShader(t); gl.shaderSource(o, x); gl.compileShader(o); if (!gl.getShaderParameter(o, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(gl.getShaderInfoLog(o)); return o; };
    const pr = gl.createProgram(); gl.attachShader(pr, sh(gl.VERTEX_SHADER, VS)); gl.attachShader(pr, sh(gl.FRAGMENT_SHADER, FS)); gl.linkProgram(pr); if (!gl.getProgramParameter(pr, gl.LINK_STATUS)) throw new Error("link " + gl.getProgramInfoLog(pr)); gl.useProgram(pr);
    const nx = D.gx[2], ny = D.gy[2], m = new Int8Array(b64(D.m).buffer), n = nx * ny, VS1 = 19, tv = D.turn ? new Int8Array(b64(D.turn).buffer) : null, vx = new Float32Array(n * VS1);   // pos, then x and y of 8 controls
    for (let j = 0; j < ny; j++) for (let i = 0; i < nx; i++) { const t = j * nx + i, o = t * VS1; vx[o + 18] = tv ? (tv[t] * D.ts) / 127 : 0; vx[o] = Math.min(W, D.gx[0] + i * D.gx[1]); vx[o + 1] = j === 0 ? 0 : j === ny - 1 ? H : D.gy[0] + j * D.gy[1];
      for (let k = 0; k < 8; k++) { const s = D.ms[k] / 127; vx[o + 2 + k] = m[(k * n + t) * 2] * s; vx[o + 10 + k] = m[(k * n + t) * 2 + 1] * s; } }
    const ix = new Uint16Array((nx - 1) * (ny - 1) * 6); let c = 0; for (let j = 0; j < ny - 1; j++) for (let i = 0; i < nx - 1; i++) { const a = j * nx + i; ix.set([a, a + 1, a + nx, a + 1, a + nx + 1, a + nx], c); c += 6; } N = c;
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, vx, gl.STATIC_DRAW); gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, ix, gl.STATIC_DRAW);
    [["a", 2, 0], ["x0", 4, 2], ["x1", 4, 6], ["y0", 4, 10], ["y1", 4, 14], ["tn", 1, 18]].forEach(([k, z, o]) => { const a = gl.getAttribLocation(pr, k); gl.enableVertexAttribArray(a); gl.vertexAttribPointer(a, z, gl.FLOAT, false, VS1 * 4, o * 4); });
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);
    for (const k of ["s", "o", "h", "l", "b"]) { const t = tex[k] = gl.createTexture(); gl.bindTexture(gl.TEXTURE_2D, t); for (const [a, v] of [[gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE], [gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR]]) gl.texParameteri(gl.TEXTURE_2D, a, v); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 1, 1, 0, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4)); }
    gl.bindTexture(gl.TEXTURE_2D, tex.b); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, blinkImg);
    for (const k of ["c0", "c1", "e0", "e1", "far", "bd", "yw", "s", "o", "h", "l", "b", "xf", "hold", "la", "bw", "bc", "k", "lb", "mi", "mt", "fx", "mo", "bp", "en", "eh"]) U[k] = gl.getUniformLocation(pr, k);
    ["s", "o", "h", "l", "b"].forEach((k, i) => gl.uniform1i(U[k], i)); lipKey = null; gl.uniform2fv(U.bp, new Float32Array([...D.bp.flat(), 262, 273, 378, 273])); P = pr; warm();
  }
  /* 2026-12-16 owner "laggy": one canvas for all clips (640 x 892; more only on a card that really shows more pixels, less when all clips are the small ones).
     It is chosen while the mesh is off and stays: no new canvas in the middle of a change. */
  let cW = 0; function size(v) { const need = box.clientWidth * (window.devicePixelRatio || 1), cap = half || need <= 720 ? 640 : Math.min(800, Math.ceil(need / 16) * 16), w = Math.min(cap, Math.max(v.videoWidth, cW)); if (!w || w === cv.width && cW) return; cW = w; cv.width = w; cv.height = Math.round(w * H / W); gl.viewport(0, 0, cv.width, cv.height); }
  let half = q.get("half") === "1", halfAt = 0, halfTill = half ? 1e15 : 0, halfN = 0, hm = 17, hs = 0, drawn = 0, acc = 0;
  function warm() {   // the first draw makes the card compile and the first video picture make its textures: 50-150 ms, spent here and not at her first word
    const v = V[0]; if (v.videoWidth && !R.on) size(v);
    ["s", "o", "h"].forEach((k, i) => { act(i, tex[k]); if (v.readyState >= 2) gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, v); }); act(1, tex.o);
    gl.copyTexImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 0, 0, cv.width, cv.height, 0); oW = cv.width; oH = cv.height; act(3, tex.l); act(4, tex.b); gl.uniform1f(U.fx, 1); gl.uniform1f(U.xf, 0.5); gl.uniform1f(U.hold, 1); gl.uniform1f(U.bw, 1); gl.uniform4f(U.mi, 1, 0, 0, 1); gl.drawElements(gl.TRIANGLES, N, gl.UNSIGNED_SHORT, 0); gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, new Uint8Array(4)); if (M && G) match(performance.now(), "warm"), M.at = -1, M.used.length = 0, R.log.length = 0;
  }
  cv.addEventListener("webglcontextlost", (e) => { e.preventDefault(); P = null; if (R.on) off(); }); cv.addEventListener("webglcontextrestored", () => { try { init(); } catch (e) { R.err = String(e); } });
  // ------------------------------------------------------------------ the filmed movement
  let G = null, F = null, YL = null, WY = null, WR = null, nF = 0, endAt = null, cutOf = null;
  function library() {
    const raw = new Int16Array(b64(D.c).buffer), n = nF = D.n; G = new Float32Array(n * 8); for (let i = 0; i < n * 8; i++) G[i] = (raw[i] / 32767) * D.cs[i % 8];
    const st = new Uint8Array(n); for (const s of D.starts) for (let i = -3; i <= 8; i++) if (s + i >= 0 && s + i < n) st[s + i] = 1;
    YL = new Float32Array(n); if (D.yaw) { const y = new Int8Array(b64(D.yaw).buffer); for (let i = 0; i < n; i++) YL[i] = y[i] / 10; } WY = new Float32Array(n); WR = new Float32Array(n); F = new Float32Array(n * 12); endAt = new Int32Array(n);   // look-up row: pose 3, speed 2, opening now / 0.12 / 0.24 / 0.4 s ago, quiet, start
    for (const [a, len] of D.cuts) { let qt = 20; for (let i = a; i < a + len; i++) { const g = (j, k) => G[Math.max(a, Math.min(a + len - 1, j)) * 8 + k], o = i * 12; endAt[i] = a + len;
      F[o] = g(i, 0) / 9; F[o + 1] = g(i, 1) / 10; F[o + 2] = rollOf(g(i, 2), g(i, 3), g(i, 4), g(i, 5)) / 1.6; F[o + 3] = (g(i + 1, 0) - g(i - 1, 0)) / 5; F[o + 4] = (g(i + 1, 1) - g(i - 1, 1)) / 5;
      WY[i] = 0; WR[i] = 0; for (let j = 6; j < 30; j += 2) { const z = Math.min(a + len - 1, i + j); WY[i] += YL[z] / 12; WR[i] += rollOf(g(z, 2), g(z, 3), g(z, 4), g(z, 5)) / 12; }
      [0, 3, 6, 10].forEach((b, j) => { F[o + 5 + j] = g(i - b, 7) / 0.3; }); qt = g(i, 7) > 0.14 ? 0 : qt + 1; F[o + 9] = Math.min(qt, 10) / 8; F[o + 10] = st[i]; } }
  }
  const rollOf = (xx, xy, yx, yy) => (Math.atan2(yx - xy, 200 + xx + yy) * 180) / Math.PI;
  const M = { at: -1, off: new Float32Array(7), vo: new Float32Array(7), x: new Float32Array(7), v: new Float32Array(7), lx: new Float32Array(7), lv: new Float32Array(7), run: 1, rest: 0, since: 0, next: 0, hist: [], used: [], quiet: 0, was: false, ph: -1, sg: 1, side: Math.random() < 0.5 ? -1 : 1, y: 0, vy: 0, yo: 0, vyo: 0 };
  const lib = (at, k) => { const i = Math.floor(at), f = at - i, j = Math.min(nF - 1, i + 1); return (G[i * 8 + k] * (1 - f) + G[j * 8 + k] * f) * (M.sg < 0 && (k === 0 || k === 3 || k === 4) ? -1 : 1); }, yawAt = (at) => { const i = Math.floor(at), f = at - i; return (YL[i] * (1 - f) + YL[Math.min(nF - 1, i + 1)] * f) * M.sg; };   // sg -1: the same filmed movement to the other side
  function match(now, why) {
    const h = (ms) => { let v = 0; for (let i = M.hist.length - 1; i >= 0; i--) { v = M.hist[i][1]; if (M.hist[i][0] <= now - ms) break; } return v; }, x = M.x, gn = R.gain;
    const t = [x[0] / gn / 9, x[1] / gn / 10, rollOf(x[2] / gn, x[3] / gn, x[4] / gn, x[5] / gn) / 1.6, (M.v[0] * 0.08) / 5, (M.v[1] * 0.08) / 5, h(0) / 0.3, h(120) / 0.3, h(240) / 0.3, h(400) / 0.3, Math.min(M.quiet / 40, 10) / 8], w = [0.45, 0.7, 0.45, 0.6, 0.6, 0.5, 0.4, 0.4, 0.3, 1.2];
    let b = -1, bs = 1, bc = 1e9; const rest = why === "pause"; if (!rest && now - (M.sat || 0) > 1100) { M.side = -M.side; M.sat = now; }   // a new phrase: she turns to the other side; at its end she comes back to the customer
    for (const sg of D.yaw ? [1, -1] : [1]) for (let i = sg > 0 ? 0 : 1; i < nF; i += 2) { if (endAt[i] - i < 30) continue; const o = i * 12, wy = WY[i] * sg * M.side, wr = WR[i] * sg * M.side; let c = rest ? 0.5 * Math.abs(wy) + 0.15 * Math.abs(wr) : 1.6 - R.turn * Math.max(-3, Math.min(3, wy)) - 0.22 * Math.max(-3, Math.min(3, wr)); for (let k = 0; k < 10; k++) { const d = F[o + k] * (sg < 0 && (k === 0 || k === 2 || k === 3) ? -1 : 1) - t[k]; c += w[k] * d * d; if (c > bc) break; } if (c > bc) continue;
      c += why === "start" ? (F[o + 10] ? 0 : 2.5) : 0; for (const u of M.used) if (Math.abs(i - u) < 40) c += 4; c += 0.6 * Math.random(); if (M.at >= 0 && Math.abs(i - M.at) < 12) c += 3; if (c < bc) { bc = c; b = i; bs = sg; } }
    if (b < 0) return; M.sg = bs; M.yo = M.y - yawAt(b) * R.ygain; M.vyo = M.vy - (yawAt(b + 1) - yawAt(b)) * 25 * R.ygain; M.used.push(b); if (M.used.length > 7) M.used.shift();
    for (let k = 0; k < 7; k++) { M.off[k] = x[k] - lib(b, k) * gn; M.vo[k] = M.v[k] - (lib(b + 1, k) - lib(b, k)) * 25 * gn; } M.at = b; M.since = now; M.next = now + (CALM ? 3000 + 1800 * Math.random() : 1500 + 1500 * Math.random()); R.log.push([Math.round(now), why, b, +bc.toFixed(1)]); if (R.log.length > 120) R.log.shift();   // carried over: no jump in place or speed
  }
  const spring = (x, v, t, wn, dt) => { const a = x - t, c = v + wn * a, e = Math.exp(-wn * dt); return [t + (a + c * dt) * e, (v - wn * c * dt) * e]; };
  function move(now, dt, o, live, hurry) {
    const loud = o > 0.14; M.quiet = loud ? 0 : M.quiet + dt * 1000; M.hist.push([now, o]); while (M.hist.length > 60) M.hist.shift();
    if (live) {
      if (M.at < 0) match(now, "start"); else {
        const age = now - M.since; if (loud && M.was > (CALM ? 320 : 220) && age > (CALM ? 900 : 300)) match(now, M.was > 450 ? "start" : "on"); else if (M.quiet > 200 && M.pq <= 200 && age > 400) match(now, "pause");
        else if (R.phrase !== M.ph && age > (CALM ? 1500 : 900)) match(now, "phrase"); else if (now > M.next || M.at > endAt[Math.floor(M.at)] - 4) match(now, "on");
      }
      M.ph = R.phrase; M.was = M.quiet; M.pq = M.quiet; const s0 = M.at; if (CALM) { if (R.phrase !== M.lp) { M.lp = R.phrase; M.rest = now + 300; } M.run += ((M.quiet > 180 || now < M.rest ? 0 : 1) - M.run) * Math.min(1, dt / 0.12); }   // a small rest where a phrase ends
      M.at = Math.min(endAt[Math.floor(s0)] - 1.01, s0 + dt * 25 * (CALM ? 0.85 * M.run : 1));
      for (let k = 0; k < 7; k++) { [M.off[k], M.vo[k]] = spring(M.off[k], M.vo[k], 0, 8.5, dt); const x = lib(M.at, k) * R.gain + M.off[k]; M.v[k] = dt > 0 ? (x - M.x[k]) / dt : 0; M.x[k] = x; }
      [M.yo, M.vyo] = spring(M.yo, M.vyo, 0, 7, dt); const y = Math.max(-5.5, Math.min(5.5, yawAt(M.at) * R.ygain + M.yo)); M.vy = dt > 0 ? (y - M.y) / dt : 0; M.y = y;
    } else { M.at = -1; M.was = 0; [M.y, M.vy] = spring(M.y, M.vy, 0, hurry ? 10 : 6, dt); for (let k = 0; k < 7; k++) [M.x[k], M.v[k]] = spring(M.x[k], M.v[k], 0, hurry ? 13 : 6.5, dt); }
  }
  // ------------------------------------------------------------------ eyes: filmed blinks (0.3 s shut to open), never a drooping lid, never a stare
  const E = { t: -1e9, row: 0, next: 0, hold: 0, in: false };
  function blink(now) { E.t = now; E.row = (E.row + 1 + Math.floor(Math.random() * 2)) % 3; E.next = now + (BLINK1 ? 2300 : 1900) + 2600 * Math.random(); }
  const LIDS = (n, f) => { const L = D.lids[n]; let g = 1e9; if (L) for (const [a, b] of L) if (f >= a && f - b < g) g = Math.max(0, f - b); return g * 40; };   // ms since the last filmed blink of this clip ended
  function eyes(now, dt, n, f, live) {
    if (BLINK1) { if (!live) { const g = LIDS(n, f); if (g < 1800) E.t = Math.max(E.t, now - g - 300); E.next = 0; } else if (!E.next) { const g = LIDS(n, f); if (g < 1800) E.t = Math.max(E.t, now - g - 300); E.next = Math.max(now + 1300 + 1500 * Math.random(), E.t + 2300); } }
    const L = D.lids[n], dr = live && f >= 0 && L && L.some(([a, b]) => f >= a && f < b);
    if (live) { if (!E.next) E.next = now + 900 + 1500 * Math.random(); if (now > E.next || (R.phrase !== E.ph && now - E.t > (BLINK1 ? 2300 : 1900) && Math.random() < 0.5 && (!BLINK1 || v0 > 0 && now - v0 > 900))) blink(now); E.ph = R.phrase; }
    const u = (now - E.t) / 33, c = u < 0 ? -1 : u < 8 ? Math.floor(u) : u < 14 ? 8 + Math.floor((u - 8) / 2) : -1; E.hold = dr ? 1 : Math.max(0, E.hold - dt / 0.2);
    E.cell = c; E.w = c < 0 ? 0 : c === 0 ? 0.9 : u < 11.5 ? 1 : 1 - sm((u - 11.5) / 2); R.shut = c < 0 ? 0 : c < 5 ? 1 : c < 8 ? 0.6 : 0.2; return dr;
  }
  // ------------------------------------------------------------------ one frame
  var ready = false;   // var: tick() is asked even when this file gave up above
  // brows, bindi, corners of the eyes of a body loop at frame f: 11 points, px from the calm face
  const BR = {}, br = (n, f) => { const h = !D.brow[n] && HD && HD.t[n]; if (h) { const b = (BR[n] ||= new Int8Array(b64(h.b).buffer)), m = b.length / 22, g = Math.max(0, Math.min(m - 1, f / 4)), i = Math.floor(g), j = Math.min(m - 1, i + 1), o = new Float32Array(22); for (let k = 0; k < 22; k++) o[k] = (b[i * 22 + k] * (1 - g + i) + b[j * 22 + k] * (g - i)) / 6; return o; } if (!D.brow[n]) return null; const b = (BR[n] ||= new Int8Array(b64(D.brow[n]).buffer)), m = b.length / 22, g = Math.max(0, Math.min(m - 1, f / 2)), i = Math.floor(g), j = Math.min(m - 1, i + 1), o = new Float32Array(22); for (let k = 0; k < 22; k++) o[k] = (b[i * 22 + k] * (1 - g + i) + b[j * 22 + k] * (g - i)) / 8; return o; };
  const Z26 = new Float32Array(26), ZERO = new Float32Array(22), eyeOf = (b) => [(b[14] + b[16]) / 2, (b[15] + b[17]) / 2, (b[18] + b[20]) / 2, (b[19] + b[21]) / 2]; 
  // where the muscles of the live face (the same formulas as in the picture) have moved the 11 points: a change must start from the brows and the bindi as they were shown
  const gs = (x, y, a, b, u, v) => Math.exp(-(((x - a) / u) ** 2) - ((y - b) / v) ** 2);
  const musc = (k) => { const o = new Float32Array(22); if (k) D.bp.forEach(([x, y], i) => { const il = gs(x, y, 296, 240, 24, 20), ir = gs(x, y, 342, 240, 24, 20), ol = gs(x, y, 243, 229, 24, 15), or = gs(x, y, 397, 229, 24, 15), bl = gs(x, y, 268, 233, 42, 19), br = gs(x, y, 372, 233, 42, 19);
    o[i * 2] = k[2] * 4 * (il - ir); o[i * 2 + 1] = -k[0] * (7.5 * (il + ir) - 2.4 * (ol + or)) - k[1] * 7.5 * (bl + br) + k[2] * 3.6 * (il + ir) - k[3] * 8 * br; }); return o; };
  const PIN = q.has("pin") ? +q.get("pin") : 0, pin = { h: 0, t: 0, at: 0, a: [0, 0, 0, 0, 0, 0] }, sf = [0, 0, 0, 0, 0, 0];   // ?pin=0 old
  /* 2026-12-16 one mouth during a change: into and out of her filmed talking clips old and new lips were dissolved. hg_mouthof.json tells for every filmed picture which of her
     live mouths it equals (and where it sits). At the change that mouth is laid on, goes through the mouths in between to the one of the new clip (or shuts), and is taken off
     at the picture that fits best. Cut in a filmed answer (hold): the same, then shut. Both clips shut, file missing or ?lipin=0: as before. */
  let MO = null; const FM = { a: 0, t: 0, rel: 0, film: false, hold: false, snap: -1, x: 0, y: 0, n: 0 }, GTM = () => { const G = window.__hhMouth; return MO && G && G.step && S.lips && S.lips.dbg && !S.lipErr && G.n === MO.n ? G : null; };
  const MC = {}, cellOf = (n, f) => { const s = MO && MO.t[n]; if (!s) return null; const a = (MC[n] ||= b64(s)), i = Math.max(0, Math.min(a.length / 4 - 1, f)) * 4; return [a[i], a[i + 1] - 32, a[i + 2] - 32, a[i + 3]]; };
  const shutAt4 = (n, f, G) => { for (let i = 0; i < 9; i++) { const c = cellOf(n, f + i); if (c && G.gap[c[0]] > 3) return false; } return true; };
  function cover(now, n0, f0, n1, f1, hold) {   // clip n0 at f0 -> clip n1 at f1
    const G = GTM(), a = G && cellOf(n0, f0); if (!a || !hold && !cellOf(n1, f1)) return; const film = !steady(n1); if (!hold && steady(n0) && !film) return; if (FM.a <= 0 && !hold && !(T.a > 0 && steady(n0)) && G.gap[a[0]] <= 3 && shutAt4(n1, f1, G)) return;
    if (FM.a <= 0 && !(T.a >= 1 && steady(n0))) { FM.snap = a[0]; FM.x = steady(n0) ? 0 : a[1]; FM.y = steady(n0) ? 0 : a[2]; } FM.a = 1; FM.t = now; FM.film = film; FM.hold = !!hold; FM.n++;
    if (film && !hold) { let b = 1e9; for (let i = 5; i <= 12; i++) { const c = cellOf(n1, f1 + i); if (c && c[3] + i * 3 < b) { b = c[3] + i * 3; FM.rel = f1 + i; } } } }
  R.fm = (now, v) => { if (FM.a <= 0) { const G = v && steady(v.dataset.n) && GTM(), c = G && cellOf(v.dataset.n, now2(v)); return c && G.gap[c[0]] <= 12 ? { own: c[0], idle: 1 } : null; }
    const o = { snap: FM.snap, own: 1 }; FM.snap = -1; if (FM.hold) { o.mode = "rest"; o.cell = 1; } else if (FM.film) { const c = cellOf(name, lastF); o.mode = "film"; o.cell = c ? c[0] : 1; } return o; };
  R.cover = FM; if (q.get("lipin") !== "0") fetch("/avatar_clips/hg_mouthof.json?set=neha_lp&v=1").then((r) => (r.ok ? r.json() : null)).then((j) => { MO = j; }).catch(() => {});
  const BD = { x: [0, 0], y: [0, 0], px: 0, py: 0, ox: 0, oy: 0, t: 0 };   // body: spring x, y | shown | shown in the picture before a change
  let wasLive = false, v0 = 0, soft = 0, kOld = ZERO, kShown = ZERO;
  const BP0 = [240, 234, 272, 228, 298, 241, 320, 240, 344, 240, 372, 227, 402, 234, 234, 272, 290, 275, 350, 275, 406, 271, 262, 273, 378, 273], G13 = Array.from({ length: 13 }, () => new Float64Array(15));
  function exact(c, m) {   // neighbours pull at each other: the 13 moves are solved so that every point lands exactly where it should
    for (let i = 0; i < 13; i++) { let s = 0; const g = G13[i]; for (let j = 0; j < 13; j++) s += g[j] = gs(c[i * 2], c[i * 2 + 1], c[j * 2], c[j * 2 + 1], 17, 13); s = Math.max(s, 0.35); for (let j = 0; j < 13; j++) g[j] /= s; g[13] = m[i * 2]; g[14] = m[i * 2 + 1]; }
    for (let i = 0; i < 13; i++) { let b = i; for (let j = i + 1; j < 13; j++) if (Math.abs(G13[j][i]) > Math.abs(G13[b][i])) b = j; const t = G13[i]; G13[i] = G13[b]; G13[b] = t; const g = G13[i]; if (Math.abs(g[i]) < 0.12) return;
      for (let j = 0; j < 13; j++) if (j !== i) { const f = G13[j][i] / g[i]; if (f) for (let k = i; k < 15; k++) G13[j][k] -= f * g[k]; } }
    for (let i = 0; i < 13; i++) { m[i * 2] = Math.max(-22, Math.min(22, G13[i][13] / G13[i][i])); m[i * 2 + 1] = Math.max(-22, Math.min(22, G13[i][14] / G13[i][i])); }
  }
  let bOld = null, bNow = null, eHold = [0, 0, 0, 0], morph = false, px = null;
  let src = "", el = null, name = "", xf = 1, drooped = false, lastOn = 0, slowT = 0, prev = 0, prev0 = 0, jaw = 0, wantAt = 0;
  /* 2026-12-16 owner "she jerks when the video switches": EVERY change of clip (calm, nod, smile, greeting, filmed answer, live body) goes through here.
     Each clip has a head track (hg_heads.json; the loops: hg_steady / hg_bodies). At a change the last shown picture is kept as it was on screen, the new clip
     is bent so that her head starts exactly there and with the same speed, and the difference runs out in ~0.4 s; old and new face are dissolved on
     top of each other (brows and bindi too). When nothing is bent any more the plain video takes over. */
  let HD = null; const HC = {}, C6 = () => new Float32Array(6), now2 = (v) => Math.max(0, Math.round((v._mt === undefined || v._n !== v.dataset.n ? v.currentTime : v._mt) * 25)), steady = (n) => T.st && T.st[n];
  const ctlm = (m) => [m[0] * 316 + m[2] * 322 + m[4] - 316, m[1] * 316 + m[3] * 322 + m[5] - 322, (m[0] - 1) * 100, m[2] * 100, m[1] * 100, (m[3] - 1) * 100];
  function ctl(n, f) {   // the head of clip n at frame f as the 6 controls, or null
    const s = steady(n); if (s) return ctlm(s.m[Math.max(0, Math.min(s.m.length - 1, f))]); const h = HD && HD.t[n]; if (!h) return null;
    const a = (HC[n] ||= new Int16Array(b64(h.h).buffer)), g = Math.max(0, Math.min(a.length / 6 - 1, f / 2)), i = Math.floor(g), j = Math.min(a.length / 6 - 1, i + 1), o = []; for (let k = 0; k < 6; k++) o.push((a[i * 6 + k] * (1 - g + i) + a[j * 6 + k] * (g - i)) / 40); return o;
  }
  const vel = (n, f) => { const a = ctl(n, f + 1), b = ctl(n, Math.max(0, f - 1)); return a ? a.map((x, k) => (x - b[k]) * 12.5) : [0, 0, 0, 0, 0, 0]; };
  const matOf = (c) => { const a = 1 + c[2] / 100, b = c[4] / 100, cc = c[3] / 100, d = 1 + c[5] / 100; return [a, b, cc, d, c[0] + 316 - a * 316 - cc * 322, c[1] + 322 - b * 316 - d * 322]; };
  const Q = { x: C6(), v: C6() }, J = R.J = { n: 0, log: [] };   // what is left of the last change
  let base = [0, 0, 0, 0, 0, 0], baseV = [0, 0, 0, 0, 0, 0], lastF = 0, hBase = base, sh = 0, heldEl = null, la = 0, dCtl = null, oW = 0, oH = 0; R.keep = 0;
  const act = (k, t) => { gl.activeTexture(gl.TEXTURE0 + k); gl.bindTexture(gl.TEXTURE_2D, t); };
  function off() { R.on = false; R.g = 0; box.classList.add("realx"); box.classList.remove("real"); setTimeout(() => box.classList.remove("realx"), 250); requestAnimationFrame(() => requestAnimationFrame(() => { if (!R.on) cv.style.visibility = "hidden"; })); }   // the plain video is the same picture now
  function begin(v, now) {
    if (half && now > halfTill) half = R.half = false; size(v); hm = 17; hs = 0; drawn = 0; acc = 0;
    R.on = true; R.g = 0; M.x.fill(0); M.v.fill(0); M.y = M.vy = 0; M.at = -1; M.hist = []; M.quiet = 0; M.pq = 0; M.was = 0; M.used.splice(0, Math.max(0, M.used.length - 4)); xf = 1; src = ""; el = null; E.next = 0; E.hold = 0; jaw = 0; px = null; bNow = bOld = null; slowT = 0; R.ms = 17; wantAt = now; prev = 0;
    FM.a = 0; FM.snap = -1; FM.hold = false; pin.h = 0; sf.fill(0); BD.x = [0, 0]; BD.y = [0, 0]; BD.px = BD.py = BD.ox = BD.oy = BD.t = 0; M.lx.fill(0); M.lv.fill(0); M.run = 1; Q.x.fill(0); Q.v.fill(0); R.pose.fill(0); sh = 0; heldEl = null; dCtl = null; drooped = false;
  }
  const upload = (v) => { act(0, tex.s); const t0 = performance.now(); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, v); R.ups++; R.up += (performance.now() - t0 - R.up) * 0.1; };
  const keyOf = (v) => v.dataset.n + "|" + (v._mt === undefined ? v.currentTime.toFixed(2) : v._mt);
  /* split_hg.js, right before it shows another clip (or jumps inside the one on screen): the picture now on screen goes to the mesh, unchanged */
  R.take = (v, keep) => {
    if (!ready || !P || R.dead || !v || !v.dataset.n || document.hidden || q.get("switch") === "0") return; const now = performance.now(); R.keep = Math.max(R.keep, now + (keep || 250));
    if (!R.on) { if (v.readyState < 2 || !v.videoWidth) return; try { begin(v, now); upload(v); } catch (e) { R.dead = true; R.err = String(e); return off(); }
      el = v; name = v.dataset.n; lastF = now2(v); src = keyOf(v); base = ctl(name, lastF) || [0, 0, 0, 0, 0, 0]; baseV = v.paused ? [0, 0, 0, 0, 0, 0] : vel(name, lastF); bNow = br(name, lastF); kShown = R.k && steady(name) ? musc(R.k) : ZERO; la = T.a; gl.uniform2fv(U.mo, Z26); paint(0, 0, 0); cv.style.visibility = "visible"; }
    S.kick();
  };
  R.shutAt = (v) => { const h = HD && HD.t[v.dataset.n], f = now2(v); return !!(h && h.l && h.l.some(([a, b]) => f >= a - 1 && f <= b)); };
  R.hold = (v) => { R.take(v, 2000); if (R.on) { heldEl = v; baseV = [0, 0, 0, 0, 0, 0]; if (!steady(name)) cover(now2t(), name, lastF, name, lastF, true); } };   // interrupted in a filmed answer: the picture stays, the mouth shuts, the head settles
  const now2t = () => performance.now();
  const lm = (v, m) => Math.max(-m, Math.min(m, v));
  function paint(dt, c6, c7) {   // everything into one picture, from the state above
    const c = R.pose, LP = S.lipNow || S.lips, film = !steady(name), m = matOf(base), det = m[0] * m[3] - m[1] * m[2]; act(0, tex.s); act(1, tex.o); act(2, tex.h); act(3, tex.l); act(4, tex.b); c[6] = c6; c[7] = c7;
    const d = dCtl || ZERO, cx = lm(c[0], 20), cy = lm(c[1] + 3, 30) - 3, dx = lm(d[0], 20), dy = lm(d[1] + 3, 30) - 3, q8 = (v) => lm(v, 9);   // further than she was filmed (cut in the namaste bow): the rest is spread over the whole figure
    gl.uniform4f(U.c0, cx, cy, q8(c[2]), q8(c[3])); gl.uniform4f(U.c1, q8(c[4]), q8(c[5]), c[6], c[7]); gl.uniform4f(U.e0, dx, dCtl ? dy : 0, q8(d[2]), q8(d[3])); gl.uniform4f(U.e1, q8(d[4]), q8(d[5]), 0, d[7] || 0); gl.uniform4f(U.far, c[0] - cx, c[1] - cy, d[0] - dx, dCtl ? d[1] - dy : 0); gl.uniform2f(U.yw, M.y, dCtl ? dCtl.y : 0); gl.uniform4f(U.bd, BD.px, BD.py, BD.ox, BD.oy);
    gl.uniform4f(U.mi, m[3] / det, -m[1] / det, -m[2] / det, m[0] / det); gl.uniform2f(U.mt, m[4], m[5]); const fx = !!R.k && !film;
    if (fx) { const k = kk; k.set(R.k); k[4] += 0.22 * R.g * (1 - R.shut); k[10] = Math.max(-0.7, Math.min(0.7, k[10] - c[0] * 0.018 - M.y * 0.1)); k[11] = Math.max(-0.5, Math.min(0.5, k[11] - c[1] * 0.012)); gl.uniform1fv(U.k, k); } gl.uniform1f(U.fx, fx ? 1 : 0);   // the eyes stay on the customer while the head turns
    gl.uniform1f(U.xf, morph ? sm(xf) : xf); gl.uniform1f(U.hold, E.hold); gl.uniform1f(U.bw, E.cell < 0 ? 0 : E.w); gl.uniform2f(U.bc, Math.max(0, E.cell), E.row); gl.uniform1f(U.la, la); gl.uniform4f(U.lb, LP.box[0] + FM.x, LP.box[1] + FM.y, LP.box[2], LP.box[3]);
    gl.drawElements(gl.TRIANGLES, N, gl.UNSIGNED_SHORT, 0); R.frames++;
  }
  /* 2026-12-16 slow laptop. 1) Ticks over 21 ms on average for 0.5 s: the picture is drawn every ~33 ms instead of every tick (even steps, half the work of the card);
     it stays so for a minute at least, then 2, 4 ... and goes back only while the mesh is off, so the rhythm never changes to and fro.
     2) Still over 26 ms for 1 s after that: her head settles and the plain clip goes on for 30 s or more. ?half=1 always, ?half=0 never, ?real=full never falls back. */
  const noHalf = q.get("half") === "0"; R.half = half;
  function pace(now, busy) {
    if (document.hidden) { prev = now; return; } const gap = prev ? now - prev : 17; prev = now; if (gap > 500) return;
    R.ms += (Math.min(120, gap) - R.ms) * Math.min(1, gap / 700); hm += (Math.min(50, gap) - hm) * Math.min(1, gap / 500);
    if (!half && !noHalf) { hs = hm > 21 ? hs + gap : Math.max(0, hs - gap); if (hs > 500) { half = R.half = true; halfAt = now; halfTill = now + 60000 * 2 ** halfN; halfN = Math.min(4, halfN + 1); slowT = 0; R.log.push([Math.round(now), "half", Math.round(hm)]); } }
    slowT = (noHalf || half && now - halfAt > 700) && R.ms > 26 && !R.full ? slowT + gap : Math.max(0, slowT - gap);
    if (busy && !R.slow && slowT > 1000 && now - wantAt > 1200) { R.slow = true; R.log.push([Math.round(now), "slow", Math.round(R.ms)]); }
  }
  function tick(now, dt, x) {
    if (!ready || !P || R.dead) return false;
    const tk = performance.now(), v = x.v, film = !!(S.say && (!S.say.lib || S.say.up)), want = T.on && !film && !!x.p && !R.slow && !(R.until && now < R.until); if (T.on) lastOn = now;
    if (!R.on) { if (!want || v.readyState < 2 || document.hidden) return false; begin(v, now); }
    pace(now, want || pin.h > 0); acc += dt; if (el === v && name === v.dataset.n && now - drawn < (half ? 25 : 12)) return true; dt = acc; acc = 0; drawn = now;   // not yet: the last picture stays
    const live = want || (!film && !R.slow && now - lastOn < 350 && !!x.p);   // the short gap between two sentences is still her turn
    R.g += Math.max(-dt / 0.35, Math.min(dt / 0.3, (live ? 1 : 0) - R.g)); R.g = Math.max(0, Math.min(1, R.g));
    move(now, dt, x.sp ? x.o : 0, live, film);
    if (CALM) for (let k = 0; k < 7; k++) [M.lx[k], M.lv[k]] = spring(M.lx[k], M.lv[k], M.x[k], live ? 7.5 : 14, dt); const mx = CALM ? M.lx : M.x, mv = CALM ? M.lv : M.v;   // the quick to and fro is taken out, the slow way stays
    const n = v.dataset.n, key = keyOf(v), nu = key !== src && v.readyState >= 2, f = nu || !el ? now2(v) : lastF, other = !!el && (el !== v || name !== n), chg = nu && !!el && (other || (Math.abs(f - lastF) > 9 && !(v.loop && f < 20)));
    const c = R.pose, shown = chg ? [0, 1, 2, 3, 4, 5].map((k) => base[k] + c[k]) : null, shownV = chg ? baseV.map((b, k) => b * (1 - sf[k]) + Q.v[k] + mv[k]) : null, bodyM = c[7], yOld = R.yw || 0; R.yw = M.y;
    let eS = eyeOf(bNow || ZERO); if (morph && bOld) { const a = eyeOf(bOld), t = sm(xf); eS = eS.map((b, k) => a[k] + (b - a[k]) * t); }
    if (chg) {   // the picture as it was on screen (mouth, lids, bend and all) becomes the old one
      paint(0, c[6], c[7]); act(1, tex.o); if (oW !== cv.width || oH !== cv.height) { oW = cv.width; oH = cv.height; gl.copyTexImage2D(gl.TEXTURE_2D, 0, gl.RGBA, 0, 0, oW, oH, 0); } else gl.copyTexSubImage2D(gl.TEXTURE_2D, 0, 0, 0, 0, 0, oW, oH);
      if (bNow && bOld && xf < 1) { const t = sm(xf), b = new Float32Array(22); for (let k = 0; k < 22; k++) b[k] = bOld[k] + (bNow[k] - bOld[k]) * t; bOld = b; const o = new Float32Array(22); for (let k = 0; k < 22; k++) o[k] = kOld[k] + (kShown[k] - kOld[k]) * t; kOld = o; } else { bOld = bNow; kOld = kShown; }
      xf = 0; E.hold = 0; sh = 0; heldEl = null; S.hold = null; if (BLINK1 ? live && !steady(name) : live && now - E.t > 1500) { if (!BLINK1 && steady(name)) blink(now); else { E.t = now - 1000; E.next = now + 1500 + 1200 * Math.random(); } }   // out of a filmed answer: no second blink right after her own
    }
    const lastF0 = lastF, was = name; if (chg) cover(now, was, lastF0, n, f, false); const dr = eyes(now, dt, el && !nu ? name : n, f, live);
    if (nu) {
      if (dr && el && (chg || !drooped)) { const t = tex.h; tex.h = tex.s; tex.s = t; eHold = eyeOf(bNow || ZERO); hBase = base; }   // her lids are about to sink: keep the open eyes
      drooped = dr; try { upload(v); } catch (e) { R.err = String(e); R.dead = true; off(); return false; }
      if (!chg && el === v && f - lastF > 2 && f - lastF < 10) { const bn = ctl(n, f), vn = bn && vel(n, f); if (bn) { for (let k = 0; k < 6; k++) { Q.x[k] += (base[k] + baseV[k] * 0.04 - bn[k]) * (1 - sf[k]); Q.v[k] = Math.max(-150, Math.min(150, Q.v[k] + (baseV[k] - vn[k]) * (1 - sf[k]))); } R.skips = (R.skips || 0) + 1; } }   // the page stood still and the clip ran on: the way in between is made up for in the next pictures
      if (n === "listen1" || n === "r_happy") R.keep = Math.max(R.keep, now + 300);   // the nod is quick: it stays on the mesh, so that a late picture does not show as a step
      el = v; name = n; src = key; lastF = f; base = ctl(n, f) || (chg ? shown : [0, 0, 0, 0, 0, 0]); baseV = v.paused ? [0, 0, 0, 0, 0, 0] : vel(n, f); bNow = br(n, f);
    }
    if (!el) return false; if (heldEl && now > R.keep) heldEl = null;
    xf = Math.min(1, xf + (chg ? 0 : dt / (bNow && bOld ? 0.24 : 0.14))); morph = !!(bNow && bOld && xf < 1); kShown = R.k && steady(name) ? musc(R.k) : ZERO; const xs = morph ? sm(xf) : xf, eN = eyeOf(bNow || ZERO);
    if (morph) { const a = new Float32Array(26); for (let k = 0; k < 22; k++) a[k] = bNow[k] + kShown[k] - bOld[k] - kOld[k]; const mid = (z) => { const o = new Float32Array(26); o.set(z); for (let k = 0; k < 4; k++) o[22 + k] = (z[14 + k + (k > 1 ? 2 : 0)] + z[16 + k + (k > 1 ? 2 : 0)]) / 2; return o; }, t = sm(xf), bn = mid(bNow), d = mid(a), P13 = new Float32Array(26); a.set(d);
      for (let k = 0; k < 26; k++) P13[k] = BP0[k] + bn[k] - (1 - t) * a[k]; gl.uniform2fv(U.bp, P13); exact(P13, a); /* the points where they are drawn in THIS picture */ gl.uniform2fv(U.mo, a); if (chg) R.eS = eS; const eo = R.eS || eN; for (let k = 0; k < 4; k++) eN[k] = eo[k] + (eN[k] - eo[k]) * xs; } else gl.uniform2fv(U.mo, Z26);
    gl.uniform2fv(U.en, eN); gl.uniform2fv(U.eh, [0, 1, 2, 3].map((k) => eHold[k] + (hBase[k & 1] - base[k & 1])));
    if ((T.a > 0 || heldEl || FM.a > 0) && x.lk && lipKey !== x.lk) { lipKey = x.lk; gl.activeTexture(gl.TEXTURE3); gl.bindTexture(gl.TEXTURE_2D, tex.l); gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, x.lips); }
    // pose: the filmed controls + the mood of the turn (worry: lower and tilted; happy: up) + the nod at her first words
    const Fv = (window.__hhFX && window.__hhFX.v) || {}, tilt = ((Fv.tilt || 0) * 0.8 * R.g + R.g * (1.1 * (T.l || 0) - 0.5 * (T.h || 0))) * 1.745, drop = R.g * ((Fv.drop || 0) * 0.8 + (T.nd || 0) * 0.9 + 4 * (T.l || 0) - 0.8 * (T.h || 0)), calm = 1 - 0.35 * (T.l || 0);
    for (let k = 0; k < 6; k++) c[k] = mx[k] * calm; if (live && !wasLive && Math.abs(mx[1]) < 1.5) v0 = -1; wasLive = live; if (v0 < 0 && x.sp && Math.max(x.o, (S.lipNow || S.lips).open || 0) > 0.06) v0 = now; /* her first sound, not the flag: that comes 0.4-0.7 s earlier */ { const up = v0 < 0 ? 0 : sm((now - v0 - 800) / 1000); c[1] = (c[1] + drop) * up; c[5] *= up; }   // 2026-12-16 owner: no up-down at the start of an answer: her head begins level, the nods come in from ~0.6 s to 1.6 s
    c[3] -= tilt; c[4] += tilt; c[0] += tilt * 1.2;
    // never faster than she was filmed (99.5 % of the takes stay under ~230 px/s at the eyes), whatever starts or stops: the rest is caught up in the next pictures
    if (px) { const d = Math.hypot(c[0] - px[0], c[1] - px[1]), dr2 = Math.abs(c[4] - c[3] - px[4] + px[3]) * 0.286, q2 = Math.max(d / (195 * dt + 0.01), dr2 / (40 * dt + 0.01)); if (q2 > 1) { for (let k = 0; k < 6; k++) c[k] = px[k] + (c[k] - px[k]) / q2; R.held = (R.held || 0) + 1; } } (px ||= new Float32Array(6)).set(c.subarray(0, 6));
    soft = name === "listen1" || name === "r_happy" ? 0.35 : 0; if (soft) for (let k = 0; k < 6; k++) c[k] -= soft * base[k];
    /* 2026-12-16 owner "no up-down at the start of an answer": a filmed answer lifts her head 15-29 px with its first words. Its height is pinned to the pose at the
       cut until ~0.5 s after her first sound and goes over into the filmed movement by ~1.6 s. Lips, side movement and tilt stay as filmed. The same when a live
       answer starts while she is still in the pose of a cut filmed one. */
    if (chg) { const a = /^a\d+$/.test(name), st = !!steady(name); if (a && (other || f < lastF0 - 9) || st && (live || /^a\d+$/.test(was)) && pin.h <= 0 && Math.abs(shown[1]) > 3) { pin.h = PIN; pin.t = 0; pin.at = now; pin.a = shown.slice(); pin.a[1] = Math.max(-28, Math.min(10, shown[1])); } else if (!a && !st) pin.h = 0; }
    if (pin.h > 0) { if (!pin.t && !heldEl && (x.o > 0.15 || now - pin.at > 900)) pin.t = now; if (heldEl && pin.t) pin.t += dt * 1000; if (R.slow) pin.t = (pin.t || now) - dt * 1000;
      pin.h = pin.t ? PIN * (1 - sm((now - pin.t - 700) / 1100)) : PIN; if (pin.h > 0) R.keep = Math.max(R.keep, now + 200); c[1] += pin.h * (pin.a[1] - base[1]); c[5] += 0.5 * pin.h * (pin.a[5] - base[5]); }   // the height of her face half: measured, forehead and nose then both stay
    for (let k = 0; k < 6; k++) sf[k] = Math.max(soft, k === 1 ? pin.h : k === 5 ? pin.h * 0.5 : 0);   // between two answers her filmed nod (up to 225 px/s) is quicker than anything in her speech: a third smaller
    if (chg) { let big = 0; for (let k = 0; k < 6; k++) { Q.x[k] = shown[k] - base[k] - c[k]; Q.v[k] = Math.max(-150, Math.min(150, shownV[k] - baseV[k] * (1 - sf[k]) - mv[k])); } big = Math.hypot(Q.x[0], Q.x[1]); Q.w = Math.max(4.5, Math.min(8.5, 190 / (big + 1))); J.n++; J.log.push([Math.round(now), name, f, +big.toFixed(1)]); if (J.log.length > 60) J.log.shift(); }
    else for (let k = 0; k < 6; k++) [Q.x[k], Q.v[k]] = spring(Q.x[k], Q.v[k], heldEl ? Math.max(-25, Math.min(25, -0.45 * base[k] * (1 - sf[k]))) : 0, heldEl ? 4 : Q.w || 8.5, dt);
    for (let k = 0; k < 6; k++) c[k] += Q.x[k];
    if (chg) { dCtl = new Float32Array(8); for (let k = 0; k < 6; k++) dCtl[k] = shown[k]; dCtl[7] = bodyM; dCtl.s = shown; dCtl.y = yOld; } if (dCtl && xf < 1) for (let k = 0; k < 6; k++) dCtl[k] = dCtl.s[k] - base[k]; else if (xf >= 1) dCtl = null;
    const LP = S.lipNow || S.lips; jaw += ((LP.open === undefined ? x.o : LP.open) * T.a - jaw) * Math.min(1, dt * 40); sh = heldEl ? Math.min(1, sh + dt / 0.09) : 0; la = heldEl ? sh : steady(name) ? T.a : 0;
    if (FM.a > 0) {   // one mouth over the change; the first picture after it is still the old one, whole
      const age = now - FM.t, c0 = FM.film && !FM.hold ? cellOf(name, lastF) : null, k = age < 110 ? Math.min(1, dt / 0.04) : 1; if (!chg) { FM.x += ((c0 ? c0[1] : 0) - FM.x) * k; FM.y += ((c0 ? c0[2] : 0) - FM.y) * k; }
      if (FM.hold && !heldEl && !chg && nu && !v.paused) { FM.hold = false; FM.film = true; FM.rel = lastF + 5; FM.t = now; }   // the take goes on
      la = chg || FM.snap >= 0 ? (FM.hold || chg ? 0 : la) : FM.a;
      if (!chg && !FM.hold) { if (FM.film) { if (xf >= 0.6 && (lastF >= FM.rel || age > 700)) { la = 0; FM.a = 0; FM.x = FM.y = 0; } } else if (T.a >= 1) { if (age > 110) { FM.a = 0; FM.x = FM.y = 0; } } else if (xf >= 1 && T.a <= 0 && window.__hhMouth.done) { FM.a = Math.max(0, FM.a - dt / 0.04); la = FM.a; if (!FM.a) FM.x = FM.y = 0; } } }
    if (chg) { BD.ox = BD.px; BD.oy = BD.py; }
    if (BODY) {   // 15 % of her head's way sideways, 12 % up and down, ~0.2 s behind; in a filmed take her body moves by itself
      const own = live && steady(name) && !heldEl; BD.x = spring(BD.x[0], BD.x[1], own ? lm(c[0] * 0.15, 3) : 0, 10, dt); BD.y = spring(BD.y[0], BD.y[1], own ? lm(c[1] * 0.12, 3) : 0, 10, dt);
      BD.t += dt; BD.px = BD.x[0]; BD.py = BD.y[0] - R.g * 0.5 * (1 - Math.cos((2 * Math.PI * BD.t) / 4)); }   // breath: 1 px, 4 s
    paint(dt, jaw * (LP.jaw === undefined ? 0.45 : LP.jaw), chg ? bodyM : mx[6]);
    if (cv.style.visibility !== "visible") { cv.style.visibility = "visible"; } else if (!box.classList.contains("real")) box.classList.add("real");
    if (!live) { let z = 0; for (let k = 0; k < 7; k++) z = Math.max(z, Math.abs(c[k]) * (k > 1 ? 2 : 1), Math.abs(mv[k]) * 0.05); z = Math.max(z, Math.abs(c[6]) * 10, Math.abs(BD.px), Math.abs(BD.py));
      if (z < 0.35 && R.g <= 0 && xf >= 1 && E.cell < 0 && E.hold <= 0 && (T.a <= 0 || R.slow || R.until > now) && FM.a <= 0 && !heldEl && now > R.keep) { off(); if (R.slow) { R.slow = false; R.until = now + (R.pause = Math.min(600000, (R.pause || 30000) * 2)); } } }
    if (R.trace) R.trace.push([+(performance.timeOrigin + now).toFixed(0), name, f, live ? 1 : 0, v._n === n ? 1 : 0, +(base[0] + c[0]).toFixed(1), +(base[1] + c[1]).toFixed(1), +xf.toFixed(2), E.cell, +(now - prev0).toFixed(0), +(performance.now() - tk).toFixed(1), chg ? 1 : 0, +M.y.toFixed(2), "|", ...base.map((z) => +z.toFixed(1)), "|", ...Array.from(Q.x, (z) => +z.toFixed(1)), "|", ...Array.from(Q.v, (z) => Math.round(z))]); prev0 = now;
    R.all += (performance.now() - tk - R.all) * 0.05; return true;
  }
  const kk = new Float32Array(12);
  // ------------------------------------------------------------------ the two files: after her first picture, before her first live answer
  const json = fetch("/avatar_clips/hg_real.json?set=neha_lp&v=1").then((r) => { if (!r.ok) throw new Error("hg_real.json " + r.status); return r.json(); });
  fetch("/avatar_clips/hg_heads.json?set=neha_lp&v=1").then((r) => (r.ok ? r.json() : null)).then((j) => { HD = j; if (j && !D) return; if (j) for (const n in j.t) { ctl(n, 0); br(n, 0); } }).catch(() => {});   // missing: clips still dissolve, without the alignment
  const img = fetch("/avatar_puppet/hg_blink.webp?v=1").then((r) => { if (!r.ok) throw new Error("hg_blink.webp " + r.status); return r.blob(); }).then((b) => createImageBitmap(b, { premultiplyAlpha: "premultiply" }));
  Promise.all([json, img]).then(([j, i]) => { D = j; blinkImg = i; library(); init(); box.append(cv); ready = R.ready = true; }).catch((e) => { R.err = String(e); });
})();
