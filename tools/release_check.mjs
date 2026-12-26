// Local, disposable Chromium profile. No user browser session or external requests.
import assert from "node:assert/strict";
const [debug,port]=process.argv.slice(2);
const url="http://127.0.0.1:"+port;

const wait=ms=>new Promise(r=>setTimeout(r,ms)), errs=[];
let ws,id=0;
async function call(method,params={}) {
 return new Promise((resolve,reject)=>{
   const idx=++id;
   function receive(msg){const body=JSON.parse(msg.data);if(body.id===idx){ws.removeEventListener('message',receive);if(body.error)reject(Error(body.error.message));else resolve(body.result);}}
   ws.addEventListener('message',receive);ws.send(JSON.stringify({id:idx,method,params}));
 });
}
async function ev(expression) {
 const data=await call("Runtime.evaluate",{expression,returnByValue:true,awaitPromise:true});
 if(data.exceptionDetails)throw Error(data.exceptionDetails.exception?.description||data.exceptionDetails.text);
 return data.result?.value;
}
async function until(expr){
 for(let i=0;i<65;i++){if(await ev(expr))return;await wait(150)}
 throw Error(expr);
}

async function layout(){
  const errors=await ev(`["html","#guide[open]","#release-panel:not([hidden])"].filter(selector=>{
    const el=document.querySelector(selector);
    return el && el.scrollWidth>el.clientWidth+1;
  })`);
  assert.deepEqual(errors,[]);
  assert.equal(await ev("q('#error').hidden"),true);
}
try {
  const targets=await (await fetch("http://127.0.0.1:"+debug+"/json/list")).json();
  ws=new WebSocket(targets.find(x=>x.type==="page").webSocketDebuggerUrl);
  await new Promise((resolve,reject)=>{ws.onopen=resolve;ws.onerror=reject;});
  ws.addEventListener("message",e=>{
    const d=JSON.parse(e.data);
    if(d.method==="Runtime.exceptionThrown")errs.push(d.params.exceptionDetails.text);
  });
  await call("Runtime.enable");
  await call("Page.enable");
  await call("Page.navigate",{url:url+"/#overview"});
  await until("document.querySelectorAll('#instrument option').length===4&&!document.querySelector('#version').disabled");
  await ev("window.q=s=>document.querySelector(s);true");
  const keys=["TW-2330","US-AAPL","TW-0050","US-SPX"];
  const views=[];
  for(const width of [1440,375]){
    await call("Emulation.setDeviceMetricsOverride",{width,height:width===375?812:960,deviceScaleFactor:1,mobile:width===375});
    for(const theme of ["light","dark"]){
      await ev(`if(document.documentElement.dataset.theme!=='${theme}')q('#theme').click();true`);
      await until(`document.documentElement.dataset.theme==='${theme}'`);
      for(const key of keys){
        await ev(`q('#instrument').value='${key}';q('#instrument').onchange();true`);
        await until(`q('.overview-head')?.innerText.includes('${key}')`);
        await layout();
      }
      await ev("q('#version').click();q('#release-health').open=true");
      await until("q('#release-build').textContent.includes('建置一致')&&!q('#release-backup').disabled");
      await layout();
      if(!views.length){
        await ev("window.confirm=()=>true;q('#release-backup').click()");
        await until("q('#release-catalog').textContent.includes('已完成備份')");
        await layout();
      }
      await ev("q('#release-health').open=false;q('#guide-close').click();location.hash='archive'");
      await until("q('#reports').children.length===4&&!q('#archive').hidden");
      await layout();
      assert.equal(await ev("fetch(q('#reports a').href).then(r=>r.text()).then(t=>t.includes('舊版合成報告'))"),true);
      await ev("location.hash='overview'");
      await until("!q('#overview').hidden");
      views.push({width,theme});
    }
  }
  assert.deepEqual(errs,[]);
  console.log(JSON.stringify({ok:true,browser:(await call("Browser.getVersion")).product,views,keys}));
} catch(e) {
  console.error(e.message,errs);
  if(ws?.readyState===1)console.error(await ev("['error','service-message','overview-content','release-catalog'].map(id=>document.getElementById(id)?.innerText.slice(0,115))").catch(()=>""));
  process.exitCode=1;
} finally {
  if(ws?.readyState===1)ws.send(JSON.stringify({id:++id,method:"Browser.close"}));
  setTimeout(()=>process.exit(process.exitCode||0),500);
}
