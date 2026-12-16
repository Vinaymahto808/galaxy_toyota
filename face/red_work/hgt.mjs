import pw from "file:///C:/Users/Galaxy/Desktop/acr/kb/node_modules/playwright/index.mjs"; import fs from "fs";
const port=process.argv[2]||4002, T=process.argv[3]||"hg";
const b=await pw.chromium.launch({channel:"chrome",headless:true,args:["--autoplay-policy=no-user-gesture-required"]});
const p=await b.newPage({viewport:{width:400,height:660}}); p.on("pageerror",e=>console.log("PAGEERR",e.message)); p.on("response",r=>{if(r.status()>=400)console.log(r.status(),r.url().slice(0,140))});
const st=()=>p.evaluate(()=>{const s=window.__hhHG,g=document.getElementById("stage");return {cur:s&&s.cur,say:s&&s.say&&s.say.text,on:g.className,body:document.body.className,v:[...document.querySelectorAll("video.hg")].map(v=>[v.dataset.n,+v.currentTime.toFixed(2),v.paused,v.classList.contains("on")]),a:s&&s.say?+s.say.audio.currentTime.toFixed(2):null,log:s&&s.log.slice(-4)}});
const shot=async n=>{await p.screenshot({path:`t/${T}_${n}.png`}); console.log(n,JSON.stringify(await st()))};
await p.goto(`http://127.0.0.1:${port}/embed?persona=galaxy-toyota`); await p.waitForTimeout(3000); await shot("pre");
await p.locator("#go").click(); let seen={};
for(let i=0;i<44;i++){await p.waitForTimeout(400); const s=await st(); if(s.say){const d={"Namaste ji":0}; seen[s.say]=1} if(i%4==1) await shot("g"+i); if(i>20&&!s.say&&!s.body.includes("speaking"))break}
await p.waitForTimeout(1500); await shot("idle");
const ask=async(t,k)=>{await p.evaluate(t=>window.__hhAsk?window.__hhAsk(t):null,t); for(let i=0;i<14;i++){await p.waitForTimeout(500); if(i%3==0) await shot(k+i)} for(let i=0;i<40;i++){await p.waitForTimeout(500); if(!(await st()).body.includes("speaking"))break} await p.waitForTimeout(800)};
await ask("Meri gaadi raste me kharab ho gayi hai, bahut pareshan hoon","sorry"); await ask("Thank you, bahut accha","happy"); await shot("end");
await p.evaluate(()=>document.body.classList.add("hearing")); await p.waitForTimeout(2600); await shot("listen"); await b.close();
