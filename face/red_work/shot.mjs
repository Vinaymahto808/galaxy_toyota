import pw from "file:///C:/Users/Galaxy/Desktop/acr/kb/node_modules/playwright/index.mjs";
const port=process.argv[2]; const b=await pw.chromium.launch({channel:"chrome",headless:true,args:["--autoplay-policy=no-user-gesture-required","--use-fake-ui-for-media-stream","--use-fake-device-for-media-stream"]});
const p=await b.newPage({viewport:{width:420,height:760}}); const bad=[]; p.on("response",r=>{if(r.status()>=400)bad.push(r.status()+" "+r.url())}); p.on("pageerror",e=>bad.push("JS "+e.message));
await p.goto(`http://127.0.0.1:${port}/embed?persona=galaxy-toyota${process.argv[3]||""}`); await p.waitForTimeout(15000); await p.screenshot({path:`t/s${port}_a.png`});
for(let i=0;i<3;i++){await p.waitForTimeout(4000); await p.screenshot({path:`t/s${port}_${"bcd"[i]}.png`});}
const w=await b.newPage({viewport:{width:1100,height:760}}); await w.goto(`http://127.0.0.1:${port}/`).catch(e=>bad.push(e.message)); await w.waitForTimeout(9000); await w.screenshot({path:`t/s${port}_page.png`});
console.log(bad.join("\n")||"no errors"); await b.close();
