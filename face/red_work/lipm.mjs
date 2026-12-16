import pw from "file:///C:/Users/Galaxy/Desktop/acr/kb/node_modules/playwright/index.mjs"; import fs from "fs";
const rms=JSON.parse(fs.readFileSync("t/rms.json")); const b=await pw.chromium.launch({channel:"chrome",headless:true});
for(const [tag,file] of [["OLD","embed.html.bak_20261212_eyes"],["NEW",null]]){
 const p=await b.newPage({viewport:{width:400,height:660}}); p.on("pageerror",e=>console.log("JS",e.message));
 if(file) await p.route(/\/embed\?/,r=>{let s=fs.readFileSync("../../human_bot/web/"+file,"utf8"); s=s.replaceAll('/*BODY_DEFAULT*/""','"half"').replaceAll('/*UI_DEFAULT*/""','"split"'); r.fulfill({body:s,contentType:"text/html"})});
 await p.goto("http://127.0.0.1:4002/embed?persona=galaxy-toyota&live=off"); await p.waitForTimeout(7000);
 const o=await p.evaluate(rms=>new Promise(res=>{document.body.classList.add("speaking");const out=[];let i=0;const t0=performance.now();const iv=setInterval(()=>{i=Math.floor((performance.now()-t0)/20); if(i>=rms.length){clearInterval(iv);res(out);return} __hhMouthLive(rms[i],Math.sin(i/7)*1.1)},20);
  const L=()=>{const l=__hhLIP;out.push([performance.now()-t0,l.o,l.w]);if(i<rms.length)requestAnimationFrame(L)};L()}),rms);
 let rev=0,dir=0,last=o[0][1],ext=o[0][1],row=0,spd=[]; for(let k=1;k<o.length;k++){const v=o[k][1]; spd.push(Math.abs(v-o[k-1][1])/Math.max(1,o[k][0]-o[k-1][0])*1000); if(dir>=0&&v<ext-.08){rev++;dir=-1;ext=v}else if(dir<=0&&v>ext+.08){rev++;dir=1;ext=v}else if(dir>=0)ext=Math.max(ext,v);else ext=Math.min(ext,v); if((o[k][2]<-.4)!==(o[k-1][2]<-.4))row++}
 spd.sort((a,b)=>a-b); const T=o.at(-1)[0]/1000, op=o.map(x=>x[1]).filter(x=>x>.05).sort((a,b)=>a-b);
 console.log(tag,"fps",(o.length/T).toFixed(0),"open-close/s",(rev/2/T).toFixed(2),"shape changes/s",(row/T).toFixed(2),"speed p90",spd[Math.floor(spd.length*.9)].toFixed(1),"open median",op[op.length>>1]?.toFixed(2),"max",op.at(-1)?.toFixed(2)); await p.close(); }
await b.close();
