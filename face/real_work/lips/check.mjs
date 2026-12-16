// node check.mjs : lips.js against the Python numbers (check_a12.json), and its speed
import fs from "fs"; import { createRequire } from "module"; const L = createRequire(import.meta.url)("./lips.js"), here = new URL(".", import.meta.url), rd = (f) => fs.readFileSync(new URL(f, here));
const lips = L.make({ model: JSON.parse(rd("neha_lips.json")) }), ref = JSON.parse(rd("check_a12.json")), b = rd("check_a12.f32"), x = new Float32Array(b.buffer.slice(b.byteOffset, b.byteOffset + b.length));
const T = [], t0 = performance.now(), tr = lips.analyse(x, ref.rate, { lead: 0.12, trace: (s) => T.push([Array.from(s.z), s.p]) }), ms = performance.now() - t0;
let dz = 0, dp = 0; ref.z.forEach((r, i) => { r.forEach((v, k) => (dz = Math.max(dz, Math.abs(v - T[i * 50][0][k])))); dp = Math.max(dp, Math.abs(ref.p[i] - T[i * 50][1])); }); const n = Math.min(ref.cells.length, tr.cells.length), same = Array.from({ length: n }, (_, i) => tr.cells[i] === ref.cells[i]).filter(Boolean).length;
console.log(`hops js ${tr.cells.length} python ${ref.cells.length}; largest difference shape code ${dz.toExponential(1)}, shut probability ${dp.toExponential(1)}; same mouth chosen ${same}/${n}; ${(ms / n).toFixed(2)} ms per 20 ms of sound`);
if (dz > 5e-3 || same / n < 0.99) { console.log("DIFFERENT"); process.exit(1); } console.log("OK");
