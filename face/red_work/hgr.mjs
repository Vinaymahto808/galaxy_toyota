import pw from "file:///C:/Users/Galaxy/Desktop/acr/kb/node_modules/playwright/index.mjs";
const port=process.argv[2]||4002; const b=await pw.chromium.launch({channel:"chrome",headless:true,args:["--autoplay-policy=no-user-gesture-required","--use-fake-device-for-media-stream","--use-fake-ui-for-media-stream","--use-file-for-fake-audio-capture=C:/none.wav"]});
for(const [w,h] of [[400,660]]){const p=await b.newPage({viewport:{width:w,height:h}}); p.on("pageerror",e=>console.log("PAGEERR",e.message));
await p.goto(`http://127.0.0.1:${port}/embed?persona=galaxy-toyota`); await p.waitForTimeout(3000); await p.locator("#go").click(); await p.waitForTimeout(17500);
for(const [n,t] of [["sorry","Meri gaadi raste me kharab ho gayi hai, bahut pareshan hoon"],["happy","Thank you, bahut accha"],["nod","Glanza ki price kya hai?"]]){
 await p.evaluate(t=>window.__hhAsk(t),t); for(let i=0;i<9;i++){await p.waitForTimeout(130); await p.screenshot({path:`t/rr_${w}_${n}_${i}.png`,clip:{x:0,y:0,width:w,height:260}})}
 const s=await p.evaluate(()=>[document.body.className,window.__hhHG.cur,JSON.stringify(window.__hhHG.log.slice(-2))]); console.log(w,n,s.join(" | "));
 for(let i=0;i<50;i++){await p.waitForTimeout(400); if(!await p.evaluate(()=>document.body.classList.contains("speaking")))break} await p.waitForTimeout(900)}
await p.screenshot({path:`t/rr_${w}_full.png`}); await p.close()} await b.close();
