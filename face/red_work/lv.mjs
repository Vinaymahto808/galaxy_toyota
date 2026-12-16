import pw from "file:///C:/Users/Galaxy/Desktop/acr/kb/node_modules/playwright/index.mjs";
const [,,port,url]=process.argv; const b=await pw.chromium.launch({channel:"chrome",headless:true,args:["--autoplay-policy=no-user-gesture-required"]});
const bad=[]; const p=await b.newPage({viewport:{width:1366,height:768}}); p.on("pageerror",e=>bad.push("JS "+e.message)); p.on("response",r=>{if(r.status()>=400)bad.push(r.status()+" "+r.url().slice(0,110))});
await p.goto(url+"/",{timeout:60000}); const h=p.locator("#hh-human-bot"); await h.locator("#open").click({timeout:30000}); await p.waitForTimeout(13000); await p.screenshot({path:`t/L${port}.png`});
await h.locator(".board li button").nth(2).click(); await p.waitForTimeout(14000); await p.screenshot({path:`t/L${port}b.png`});
const f=p.frames().find(f=>/\/embed/.test(f.url())); console.log(port,await f.evaluate(()=>[...document.querySelectorAll("#log .msg")].map(m=>m.textContent.slice(0,110)).join(" | ")),"\n",bad.join("\n")||"no errors"); await b.close();
