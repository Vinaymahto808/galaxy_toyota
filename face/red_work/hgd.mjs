import pw from "file:///C:/Users/Galaxy/Desktop/acr/kb/node_modules/playwright/index.mjs";
const b=await pw.chromium.launch({channel:"chrome",headless:true,args:["--autoplay-policy=no-user-gesture-required"]}); const p=await b.newPage({viewport:{width:400,height:660}});
await p.goto(`http://127.0.0.1:4002/embed?persona=galaxy-toyota`); await p.waitForTimeout(3000); await p.locator("#go").click(); await p.waitForTimeout(16000);
for(const t of process.argv.slice(2)){await p.evaluate(t=>window.__hhAsk(t),t); for(let i=0;i<60;i++){await p.waitForTimeout(400); if(i>8&&!await p.evaluate(()=>document.body.classList.contains("speaking")||window.__hhHG.K.on))break} console.log(t,"=>",JSON.stringify(await p.evaluate(()=>window.__hhHG.K.log.splice(0))),"|",await p.evaluate(()=>[...document.querySelectorAll("#log > *")].slice(-3).map(e=>e.className+":"+e.textContent.slice(0,20)).join(" / ")))}
await b.close();
