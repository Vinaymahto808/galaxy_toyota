import pw from "file:///C:/Users/Galaxy/Desktop/acr/kb/node_modules/playwright/index.mjs"; const b=await pw.chromium.launch({channel:"chrome",headless:true,args:["--autoplay-policy=no-user-gesture-required"]}); const p=await b.newPage({viewport:{width:400,height:660}});
await p.goto("http://127.0.0.1:4002/embed?persona=galaxy-toyota"); await p.waitForTimeout(3000); await p.locator("#go").click(); await p.waitForTimeout(22000);
await p.evaluate(()=>{window.TS=[];const o=__hhHG.start;__hhHG.start=(t,a)=>{const r=o(t,a);TS.push([t.slice(0,90),__hhHG.say&&__hhHG.say.lib,__hhHG.say&&__hhHG.say.k,__hhHG.cur]);return r}});
for(const q of ["Taisor ki price kya hai","Rumion ki price kya hai"]){await p.evaluate(q=>__hhAsk(q),q);await p.waitForTimeout(27000)}
console.log(JSON.stringify(await p.evaluate(()=>[TS,[...document.querySelectorAll("#log .bot")].slice(-2).map(e=>e.textContent)]),null,1)); await b.close();
