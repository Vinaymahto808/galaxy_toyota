import pw from "file:///C:/Users/Galaxy/Desktop/acr/kb/node_modules/playwright/index.mjs";
const port=process.argv[2]||4003; const b=await pw.chromium.launch({channel:"chrome",headless:true,args:["--autoplay-policy=no-user-gesture-required","--use-fake-ui-for-media-stream","--use-fake-device-for-media-stream"]});
const p=await b.newPage({viewport:{width:1440,height:800}}); const bad=[]; p.on("response",r=>{if(r.status()>=400)bad.push(r.status()+" "+r.url().slice(0,140))}); p.on("pageerror",e=>bad.push("JS "+e.message)); p.on("console",m=>{if(m.type()==="error")bad.push("C "+m.text().slice(0,160))});
const s=n=>p.screenshot({path:`t/u_${n}.png`});
await p.goto(`http://127.0.0.1:${port}/`); await p.waitForTimeout(5000); await s("launch");
await p.locator("#hh-human-bot").locator("#open").click(); for(const i of [1,2,3,4]){await p.waitForTimeout(i==1?1500:5000); await s("open"+i);}
console.log(bad.join("\n")||"no errors"); await b.close();
