// steady-face player test: node hg3.mjs <port|url> [draft] ; consecutive frames of the real card while she answers + numbers
import pw from "file:///C:/Users/Galaxy/Desktop/acr/kb/node_modules/playwright/index.mjs"; import fs from "fs";
const a=process.argv[2]||"4002", base=/^http/.test(a)?a:`http://127.0.0.1:${a}`, draft=process.argv.includes("draft"), phone=process.argv.includes("phone");
const b=await pw.chromium.launch({channel:"chrome",headless:true,args:["--autoplay-policy=no-user-gesture-required"]}); const p=await b.newPage({viewport:{width:400,height:phone?780:660},deviceScaleFactor:phone?2:1.5,hasTouch:phone});
const errs=[]; p.on("pageerror",e=>errs.push(e.message)); p.on("response",r=>{if(r.status()>=400)errs.push(r.status()+" "+new URL(r.url()).pathname)});
if(draft){await p.route("**/split_hg.js*",r=>r.fulfill({contentType:"text/javascript; charset=utf-8",body:fs.readFileSync("t/split_hg_v3.js","utf8")})); await p.route("**/split_ui.css*",r=>r.fulfill({contentType:"text/css; charset=utf-8",body:fs.readFileSync("t/split_ui_v3.css","utf8")}));}
await p.goto(`${base}/embed?persona=galaxy-toyota`); await p.waitForTimeout(4000); await p.locator("#go").click(); await p.waitForTimeout(19000);
const Q=["Hyryder ke baare me batao","Meri car raste me band ho gayi, bahut pareshan hoon","Thank you, bahut badhiya"], shots=process.argv.includes("shots"); let k=0;
await p.evaluate(()=>{window.R=[];let l=performance.now();const f=(t)=>{requestAnimationFrame(f);const H=__hhHG,T=H.T;if(document.body.classList.contains("speaking")&&!H.say)R.push([t-l,T.a,T.ci,H.cur,document.getElementById("stage").classList.contains("hgon")?1:0]);l=t};requestAnimationFrame(f)});
for(const q of Q){ await p.evaluate(q=>window.__hhAsk(q),q); await p.waitForFunction(()=>document.body.classList.contains("speaking"),null,{timeout:25000}).catch(()=>console.log("no voice",q));
 if(shots) for(let i=0;i<14;i++){ await p.screenshot({path:`t/h3_${String(k++).padStart(2,"0")}.jpg`,type:"jpeg",quality:92}); await p.waitForTimeout(60);} 
 await p.waitForFunction(()=>{const s=document.body.classList.contains("speaking");window._q=s?0:(window._q||performance.now());return !s&&performance.now()-window._q>1500},null,{timeout:45000}).catch(()=>{}); }
const r=await p.evaluate(()=>({R,log:__hhHG.log.map(x=>x[1]),paints:__hhHG.T.paints,bad:__hhHG.bad})); const R=r.R,n=R.length,d=R.map(x=>x[0]).sort((x,y)=>x-y),c=R.map(x=>x[2]||0);
let j=0;for(let i=1;i<n;i++)j=Math.max(j,Math.abs(c[i]-c[i-1])); const cs=[...c].sort((x,y)=>x-y);
console.log({frames:n,secs:Math.round(d.reduce((x,y)=>x+y,0)/1000),medMs:d[n>>1],over100:d.filter(x=>x>100).length,mouthOn:(R.filter(x=>x[1]>.9).length/n).toFixed(3),hgon:(R.filter(x=>x[4]).length/n).toFixed(3),col:[cs[n>>1],cs[n*.9|0],cs[n-1]],maxJump:j,paints:r.paints,log:r.log.join(" "),bad:r.bad,errs}); await b.close();
