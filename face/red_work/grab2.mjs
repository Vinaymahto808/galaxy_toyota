// the real card's own voice clips for a list of typed questions: t/lib2/<i>.json {q, s:[{t,f}]} + mp3 (same cached audio every customer hears)
import pw from "file:///C:/Users/Galaxy/Desktop/acr/kb/node_modules/playwright/index.mjs"; import fs from "fs";
const Q=fs.readFileSync("lib_q.txt","utf8").split("\n").map(x=>x.trim()).filter(Boolean), want=(process.argv[2]||"").split(",").filter(Boolean).map(Number); fs.mkdirSync("t/lib2",{recursive:true});
const b=await pw.chromium.launch({channel:"chrome",headless:true,args:["--autoplay-policy=no-user-gesture-required"]});
for(const i of want){ const p=await b.newPage({viewport:{width:400,height:660}}); let on=false; const U=[]; p.on("request",q=>{const u=q.url(); if(on&&u.includes("/tts?")&&!U.includes(u))U.push(u)});
 await p.goto("http://127.0.0.1:4002/embed?persona=galaxy-toyota"); await p.waitForTimeout(2500); await p.locator("#go").click(); await p.waitForTimeout(21500); on=true; const t0=Date.now();
 await p.evaluate(()=>{window.TS=[];const o=window.__hhHG.start;window.__hhHG.start=(t,a)=>{TS.push([t,a.src]);return o(t,a)}}); await p.evaluate(q=>__hhAsk(q),Q[i]); await p.waitForTimeout(2500); await p.waitForFunction(()=>{const s=document.body.classList.contains("speaking");window._q=s?0:(window._q||performance.now());return !s&&performance.now()-window._q>1800},null,{timeout:45000}).catch(()=>{});
 const S=await p.evaluate(()=>TS), bot=await p.evaluate(()=>[...document.querySelectorAll("#log .bot")].pop().textContent), out=[];
 for(const [k,[t,src]] of S.entries()){ const d=await p.evaluate(async u=>{const r=await fetch(u),a=new Uint8Array(await r.arrayBuffer());let s="";for(const c of a)s+=String.fromCharCode(c);return btoa(s)},src); fs.writeFileSync(`t/lib2/${i}_${k}.mp3`,Buffer.from(d,"base64")); out.push({t,f:`${i}_${k}.mp3`,p:new URL(src).searchParams.get("p")}); }
 fs.writeFileSync(`t/lib2/${i}.json`,JSON.stringify({q:Q[i],bot,s:out},null,1)); console.log(i,Q[i],JSON.stringify(out),"| BOT:",bot); await p.close(); }
await b.close();
