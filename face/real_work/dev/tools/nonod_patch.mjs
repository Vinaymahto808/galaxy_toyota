// node nonod_patch.mjs <split_hg.js>
// 2026-12-16 owner: "expression start hote time up down hilna cut karo, seedha answer aur lip sync". No nod take after a
// question or while the customer talks, no added nod on her first words. ?nod=1 brings them back.
import fs from "fs";
const p = process.argv[2]; let s = fs.readFileSync(p, "utf8");
if (s.includes("const NOD =")) { console.log("already there"); process.exit(); }
const put = (a, b, must = 1) => { const n = s.split(a).length - 1; if (n !== 1) { if (must) throw Error(n + "x " + a); return; } s = s.replace(a, () => b); };
put("  const loads = {}; function fetchX", "  const NOD = q.get(\"nod\") === \"1\";   // 2026-12-16 owner: no up-down move before an answer, her lips start at once\n  const loads = {}; function fetchX");
put("S.nod = 1;", "S.nod = NOD ? 1 : 0;");
put("once(S.mood === \"happy\" ? \"r_happy\" : \"listen1\");", "if (NOD) once(S.mood === \"happy\" ? \"r_happy\" : \"listen1\");", 0);   // the live copy
put("S.ask = { n: S.mood === \"happy\" ? \"r_happy\" : \"listen1\", t: performance.now() };", "S.ask = NOD ? { n: S.mood === \"happy\" ? \"r_happy\" : \"listen1\", t: performance.now() } : null;", 0);   // the new version
put("if (S.hear && now - S.hear > 700 && now > S.next) once(", "if (NOD && S.hear && now - S.hear > 700 && now > S.next) once(");
fs.writeFileSync(p, s); console.log("patched", p);
