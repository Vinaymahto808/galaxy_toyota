// change into a filmed answer: the real engine, the rules of cover()/tick() -> cell, place, alpha per picture.  node cover_sim.js clip:firstframe ...  (cut: clip:frame:hold)
const fs=require("fs"),D=__dirname+"/..",M=JSON.parse(fs.readFileSync(D+"/neha_lips.json")),MO=JSON.parse(fs.readFileSync(D+"/hg_mouthof.json"));const out=[];
const cell=(n,f)=>{const a=Buffer.from(MO.t[n],"base64"),i=Math.max(0,Math.min(a.length/4-1,f))*4;return[a[i],a[i+1]-32,a[i+2]-32,a[i+3]]};
for(const z of process.argv.slice(2)){const[n,fs0,h]=z.split(":"),f1=+fs0,g={},m={exports:{}};new Function("module","globalThis",fs.readFileSync(D+"/lips_smooth.js","utf8"))(m,g);const L=m.exports.make({model:M}),G=g.__hhMouth;let rel=f1+5,b=1e9;for(let i=5;i<=12;i++){const c=cell(n,f1+i);if(c[3]+i*3<b){b=c[3]+i*3;rel=f1+i}}
 const c0=h?cell(n,f1):cell("idle",100);let x=h?c0[1]:0,y=h?c0[2]:0,xf=h?1:0,on=1;G.snap=c0[0];const S=[];
 for(let i=0;i<(h?16:34);i++){const now=1000+i*16.7,f=h?f1:f1+Math.floor(i*16.7/40),c=cell(n,f);if(h){G.mode="rest";G.cell=1}else{G.mode="film";G.cell=c[0];xf=Math.min(1,xf+.0167/.24)}L.hear(null,now);const k=i*16.7<110?.0167/.04:1;x+=((h?0:c[1])-x)*k;y+=((h?0:c[2])-y)*k;if(!h&&xf>=.6&&f>=rel)on=0;S.push([f,+xf.toFixed(3),L.state.cell,+x.toFixed(1),+y.toFixed(1),on,+(i*16.7).toFixed(0)])}
 out.push({n,h:!!h,S})}
fs.writeFileSync(__dirname+"/cover_sim.json",JSON.stringify(out));
