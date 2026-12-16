import pw from "file:///C:/Users/Galaxy/Desktop/acr/kb/node_modules/playwright/index.mjs"; import fs from "fs";
const b=await pw.chromium.launch({channel:"chrome",headless:true,args:["--autoplay-policy=no-user-gesture-required"]}); 
for(const port of [4001,4002]) for(const r of [0,1]){const p=await b.newPage({viewport:{width:400,height:660}}); let n=0;
p.on("response",async r=>{const u=r.url(); if(u.includes("/session")&&r.request().method()=="POST"){const s=await r.json(); console.log(port,"greeting:",s.greeting,"| chunks:",JSON.stringify(s.chunks))}});
await p.goto(`http://127.0.0.1:${port}/embed?persona=galaxy-toyota`); await p.waitForTimeout(2500); await p.locator("#go").click(); 
const urls=[]; p.on("request",q=>{if(q.url().includes("/tts?"))urls.push(q.url())}); await p.waitForTimeout(9000);
for(const u of [...new Set(urls)]){const d=await p.evaluate(async u=>{const r=await fetch(u);const a=new Uint8Array(await r.arrayBuffer());let s="";for(const c of a)s+=String.fromCharCode(c);return [r.headers.get("content-type"),r.headers.get("x-tts-voice"),btoa(s)]},u); const f=`t/gr_${port}_${r}_${n++}`; fs.writeFileSync(f,Buffer.from(d[2],"base64")); console.log(f,decodeURIComponent(u.split("?")[1]).slice(0,150),d[0],d[1],fs.statSync(f).size)}
await p.close();} await b.close();
