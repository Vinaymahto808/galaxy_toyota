import pw from "file:///C:/Users/Galaxy/Desktop/acr/kb/node_modules/playwright/index.mjs";
const b=await pw.chromium.launch({channel:"chrome",headless:true,args:["--autoplay-policy=no-user-gesture-required"]});   // no mic: typed only
for(const k of [0,1,2,3]){const p=await b.newPage({viewport:{width:400,height:660}});await p.goto(`http://127.0.0.1:4003/embed?persona=galaxy-toyota`);await p.waitForTimeout(2500);await p.locator("#go").click();await p.locator(".topics button").nth(k).click({timeout:20000});await p.waitForTimeout(16000);
console.log(await p.evaluate(()=>[...document.querySelectorAll("#log .msg")].slice(1).map(m=>m.className+": "+m.textContent.slice(0,200)).join("\n")));if(k==0)await p.screenshot({path:"t/w_nomic.png"});await p.close();}
await b.close();
