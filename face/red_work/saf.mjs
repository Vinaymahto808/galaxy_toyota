import pw from "file:///C:/Users/Galaxy/Desktop/acr/kb/node_modules/playwright/index.mjs";
const b=await pw.chromium.launch({channel:"chrome",headless:true});
const a=await b.newPage({viewport:{width:400,height:660}}); await a.goto(`http://127.0.0.1:4003/embed?persona=galaxy-toyota&alpha=0`); await a.waitForTimeout(7000); await a.screenshot({path:"t/w_safari.png"}); await b.close();
