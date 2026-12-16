import pw from "file:///C:/Users/Galaxy/Desktop/acr/kb/node_modules/playwright/index.mjs";
const port=process.argv[2], n=+(process.argv[3]||10); const b=await pw.chromium.launch({channel:"chrome",headless:true,args:["--autoplay-policy=no-user-gesture-required","--use-fake-ui-for-media-stream","--use-fake-device-for-media-stream"]});
const p=await b.newPage({viewport:{width:420,height:760}}); const bad=[],clips=new Set(); p.on("response",r=>{const u=r.url();if(r.status()>=400)bad.push(r.status()+" "+u.slice(0,150)); const m=u.match(/avatar_(clips|talk)\/([^?]+\.(webm|mp4))/); if(m)clips.add(m[2]);}); p.on("pageerror",e=>bad.push("JS "+e.message));
await p.goto(`http://127.0.0.1:${port}/embed?persona=galaxy-toyota`); await p.waitForTimeout(8000);
await p.getByText("Start conversation").click(); for(let i=0;i<n;i++){await p.waitForTimeout(1800); await p.screenshot({path:`t/k${port}_${i}.png`});}
console.log([...clips].join(" ")); console.log(bad.join("\n")||"no errors"); await b.close();
