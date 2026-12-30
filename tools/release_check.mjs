// Local, disposable Chromium profile. No user browser session or external requests.
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {mkdirSync,writeFileSync} from "node:fs";
import {join} from "node:path";
const [debug,port,chartPort,evidence]=process.argv.slice(2);
const captures=[],blocked=[];
let cancelledLocal=0, requests=0;
const hash=data=>createHash("sha256").update(data).digest("hex");
async function capture(name){
  const data=Buffer.from((await call("Page.captureScreenshot",{format:"png"})).data,"base64");
  const file=name+".png";
  if(evidence){mkdirSync(evidence,{recursive:true});writeFileSync(join(evidence,file),data);}
  captures.push({file,sha256:hash(data),bytes:data.length});
}
async function traceEvidence(ctx){
  await until("q('#dc-trade') && q('#dc-body').textContent.includes('③ 模擬成交')");
  assert.equal(await ev("q('#dc-run').value"),ctx.run);
  await ev("Array.from(q('#dc-controls').querySelectorAll('button')).find(b=>b.textContent==='追溯交易').click();true");
  const html=await ev("fetch(q('#dc-controls a').href).then(r=>r.text())");
  assert.match(html,/舊版合成報告/);
  const details=await ev("q('#dc-body').textContent");
  const checksum=details.match(/結果校驗碼 · ([a-f0-9]{64})/)?.[1];
  const report=details.match(/報告 SHA-256 · ([a-f0-9]{64})/)?.[1];
  assert.ok(checksum&&report&&details.includes(ctx.version));
  const trade=await ev("q('#dc-trade').parentElement.parentElement.querySelector('.dc-grid').textContent");
  assert.match(trade,/① 訊號與報價.*② 模擬委託.*③ 模擬成交/s);
  return {report,html:hash(html),version:ctx.version,checksum,trade:hash(trade)};
}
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

// Exercise real chart endpoints on an isolated, fully populated synthetic research root.
async function verifyAcademy(){
  const state="JSON.stringify([location.hash,history.state,q('#db-chart').value,q('#db-start')?.value,q('#db-end')?.value])";
  const before=await ev(state);
  await ev("q('#dashboard [data-lesson=chart]').click()");
  await until("q('#academy').open && !!q('#ac-frame')");
  assert.equal(await ev("document.querySelectorAll('#ac-list button').length"),26);
  assert.match(await ev("q('.ac-candle').innerText"),/3%.*-1.9%/);
  await ev("q('#ac-previous').value=99;q('#ac-previous').dispatchEvent(new Event('change',{bubbles:true}))");
  assert.match(await ev("q('.ac-candle').innerText"),/4.04%/);
  await ev("q('#ac-sample').value='jump';q('#ac-sample').dispatchEvent(new Event('change',{bubbles:true}))");
  assert.match(await ev("q('.ac-lab').innerText"),/缺口 6 元/);
  await ev("q('#ac-frame').value=1;q('#ac-basis').value=0.9;q('#ac-basis').dispatchEvent(new Event('change',{bubbles:true}))");
  assert.match(await ev("q('.ac-candle').innerText"),/90.9/);
  await ev("q('#ac-sample').value='gap';q('#ac-sample').dispatchEvent(new Event('change',{bubbles:true}))");
  assert.match(await ev("q('.ac-lab').innerText"),/缺交易日/);
  await ev("q('#ac-search').value='RSI';q('#ac-search').oninput();q('#ac-search').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter'}))");
  await until("!!q('#ac-count') && !!q('.ac-lab table')");
  await ev("q('#ac-count').value=3;q('#ac-count').dispatchEvent(new Event('change',{bubbles:true}))");
  await until("q('.ac-lab').innerText.includes('暖機不足')");
  await ev("q('#ac-search').value='';q('#ac-search').oninput();q('[data-course=index]').click()");
  assert.match(await ev("q('.ac-result').textContent"),/2.9%/);
  await ev("q('[data-course=risk]').click()");
  assert.match(await ev("q('.ac-lab').innerText"),/25%/);
  await ev("q('[data-course=performance]').click()");
  assert.match(await ev("q('.ac-result').textContent"),/80%.*-30/);
  await ev("q('[data-answer=\"8\"]').click()");
  assert.match(await ev("q('#ac-progress').textContent"),/完成 0 /);
  await ev("q('[data-answer=\"7\"]').click()");
  assert.match(await ev("q('#ac-progress').textContent"),/完成 1 /);
  await ev("q('#ac-filter').value='wrong';q('#ac-filter').onchange()");
  assert.equal(await ev("q('#ac-list button').dataset.course"),"performance");
  await ev("q('#ac-list button').click();q('[data-answer=\"7\"]').click()");
  assert.equal(await ev("!!q('#ac-list button')"),false);
  await ev("q('#ac-filter').value='all';q('#ac-filter').onchange();q('[data-course=verify]').click();q('.ac-star').click()");
  assert.match(await ev("q('.ac-lab').innerText"),/尚無可核對/);
  await ev("q('#ac-asof').value='2';q('#ac-dedup').value='1';q('#ac-asof').onchange()");
  assert.match(await ev("q('.ac-lab').innerText"),/重複 2 則/);
  await ev("q('[data-course=macro]').click()");
  await until("!!q('[data-macro]')");
  assert.equal(await ev("q('.ac-lab').innerText.includes('2026-02')"),false);
  await ev("q('[data-macro]').click()");
  await until("q('.ac-lab').innerText.includes('2026-02')");
  await ev("q('[data-course=replay]').click();q('#ac-start').click()");
  await until("!!q('#ac-step')");
  assert.equal(await ev("document.querySelectorAll('#ac-lesson svg rect').length"),12);
  assert.equal(await ev("q('#ac-lesson').innerText.includes('對照同版研究')"),false);
  await ev("q('#ac-step').click()");
  assert.match(await ev("q('.ac-lab').innerText"),/請先作答/);
  await ev("q('#ac-choice').value='觀望';q('#ac-step').click()");
  await until("document.querySelectorAll('#ac-lesson svg rect').length===13");
  await ev("q('.ac-lab details:nth-of-type(2)').open=true");
  await until("q('.ac-lab').innerText.includes('相較前收')");
  for(let i=14;i<=20;i++){
    await ev("q('#ac-choice').value='觀望';q('#ac-step').click()");
    await until("document.querySelectorAll('#ac-lesson svg rect').length==="+i);
  }
  assert.match(await ev("q('.ac-lab').innerText"),/回合複盤/);
  await ev("q('#ac-notebook').click()");
  assert.match(await ev("q('#ac-lesson').innerText"),/觀望未計分/);
  assert.equal(await ev("Array.from(q('#ac-lesson').querySelectorAll('input[type=checkbox]'),x=>x.checked).join()"),"true,true,true,false");
  await ev(`(async()=>{
    const f=q('#ac-lesson input[type=file]'),dt=new DataTransfer();
    dt.items.add(new File([JSON.stringify({format:"quantpilot.academy.v1",parts:{saved:["stock"]}})],'partial.json'));
    f.files=dt.files;
    const prev=window.confirm;window.confirm=()=>true;
    try{await f.onchange();}finally{window.confirm=prev;}
  })()`);
  assert.ok(await ev("learning.saved.has('stock')&&!learning.saved.has('verify')&&learning.completed.has('performance')"));
  await ev("q('#ac-notebook').click()");
  assert.match(await ev("q('#ac-lesson').innerText"),/觀望未計分/);
  for(const key of await ev("Array.from(document.querySelectorAll('#ac-list button'),b=>b.dataset.course)")){
    await ev(`q('[data-course=${key}]').click()`);
    assert.equal(await ev("document.querySelectorAll('.ac-quiz button').length"),2,key);
    assert.ok(await ev("q('#ac-lesson footer a')?.href.startsWith('https://')"),key);
    if(await ev("!!q('#ac-run')")){
      await ev("q('#ac-run').click()");
      await until("!q('#ac-run').disabled && !!q('.ac-lab td')");
    }
    assert.equal(await ev("q('#ac-lesson').scrollWidth<=q('#ac-lesson').clientWidth+1"),true,key);
  }
  await call("Input.dispatchKeyEvent",{type:"keyDown",key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
  await call("Input.dispatchKeyEvent",{type:"keyUp",key:"Escape",code:"Escape",windowsVirtualKeyCode:27});
  await until("!q('#academy').open");
  assert.equal(await ev(state),before);
}

// Simulate startup failures only in a disposable profile. No application token is recorded.
async function verifyBoot(){
  const cases={network:null,timeout:null,http:503,format:200,mismatch:200};
  for(const [reason,status] of Object.entries(cases)){
    await call("Page.navigate",{url:"about:blank"});
    await until("location.href==='about:blank'");
    const {identifier}=await call("Page.addScriptToEvaluateOnNewDocument",{source:`{
      const original=window.fetch.bind(window), mode="${reason}";
      window.fetch=async(path,options)=>{
        if(path!=="/api/version?mode=identity")return original(path,options);
        if(mode==="network")throw new TypeError();
        if(mode==="timeout")return new Promise((resolve,reject)=>
          options.signal.addEventListener("abort",()=>reject(options.signal.reason),{once:true}));
        if(mode==="http")return new Response("",{status:503});
        if(mode==="format")return new Response("{");
        return Response.json({app:"old",build:"other",version:"test",instance:"stale"});
      };
    }`});
    try{
      await call("Page.navigate",{url:url+"/"});
      await until("typeof qpService!=='undefined' && !!qpService.probe");
      const probe=await ev("qpService.probe");
      assert.equal(probe.reason,reason);
      assert.equal(probe.status,status);
      assert.ok(probe.ms>=(reason==="timeout"?2900:0));
      assert.ok((await ev("document.getElementById('service-message').textContent")).includes(url));
      assert.equal(await ev("!document.querySelector('script[src*=\"chartbrief\"]') && document.querySelector('main').hidden"),true);
    }finally{
      await call("Page.removeScriptToEvaluateOnNewDocument",{identifier});
    }
  }
}

async function verifyCharts(){
  await call("Page.navigate",{url:"http://127.0.0.1:"+chartPort+"/#dashboard?key=TW-2330"});
  await until("document.querySelectorAll('#db-list button').length===19");
  // Compare a real V1 row with V2 through the same loopback session.
  const parity=await ev(`(async()=>{
    const key="TW-2330";
    const {stamp}=(await (await fetch("/api/reports")).json()).find(r=>r.key===key);
    const v1=await (await fetch("/api/series/"+key+"/"+stamp+"?months=60&basis=close")).json();
    const row=v1.rows.at(-1);
    const end=new Date(Date.parse(row[0]+"T00:00:00Z")+86400000).toISOString().slice(0,10);
    const v2=await (await fetch("/api/v2/market/query",{method:"POST",
      headers:{"Content-Type":"application/json","X-Quantpilot-Token":token},
      body:JSON.stringify({symbols:[key],versions:{[key]:stamp},interval:"1d",basis:"raw",
        range:{from:row[0],toExclusive:end}})})).json();
    return [row,v2.data?.bars?.[0]?.row];
  })()`);
  assert.deepEqual(parity[0],parity[1],"V1/V2 daily price parity");
  await ev(`window.q=s=>document.querySelector(s);
    const create=URL.createObjectURL;
    URL.createObjectURL=function(blob){window.downloaded=blob;return create.call(this,blob)};
    HTMLAnchorElement.prototype.click=function(){if(!this.download)HTMLElement.prototype.click.call(this)};
    window.downloadChart=async type=>{
      window.downloaded=null;
      q('#db-result [data-export="'+type+'"]').click();
      return downloaded.text();
    };
    true`);
  for(let id=1;id<=19;id++){
    await ev(`q('#db-list button[data-id="${id}"]').click()`);
    await until("q('#db-result article')||q('#db-result .quality-warn')");
    assert.equal(await ev("q('#db-result article')?.dataset.chart"),String(id),"chart "+id);
    if(await ev("q('#db-end')?.options.length>3")){
      await ev("q('#db-start').value='1';q('#db-start').onchange();q('#db-end').value='3';q('#db-end').onchange()");
    }
    assert.equal(await ev(`q('.db-frame').getBoundingClientRect().right<=q('.db-data').getBoundingClientRect().left
      && q('.db-data td').offsetHeight<55`),true,"desktop table "+id);
    const checks=await ev(`(async()=>{
      const data=JSON.parse(await downloadChart("json"));
      const csv=await downloadChart("csv"),html=await downloadChart("html");
      const copy=new DOMParser().parseFromString(html,"text/html");
      const rows=root=>Array.from(root.querySelectorAll('.db-data tr')).slice(1).map(tr=>tr.textContent);
      const live=rows(document),saved=rows(copy),slider=q('.db-inspect');
      const lines=csv.split(String.fromCharCode(13,10));
      const quote=v=>'"'+String(v??"").replaceAll('"','""')+'"';
      if(lines.length!==data.rows.length+1||!data.rows.every((row,i)=>
        lines[i+1].startsWith(row.map(quote).join(",")+",")))return [];
      if(data.rebase){
        if(data.rows[0][1]!==0||!data.rows.every(r=>r[1]===100*(r[3]/data.rows[0][3]-1)))return [];
      }
      if(data.event&&data.marker!==-1)return [];
      slider.value=0;slider.dispatchEvent(new Event("input"));
      const first=q('.db-data [aria-current=true]')?.rowIndex===1;
      q('.db-data tr:last-child').click();
      const last=+slider.value===live.length-1;
      return [data.id, Object.keys(data.description).length,live.length===data.rows.length,
        JSON.stringify(live)===JSON.stringify(saved),csv.includes(data.range),copy.body.textContent.includes(data.range),
        first,last,data.rows.every((r,i)=>live[i].startsWith(String(r[0]))),
        !data.timed||!q('#db-end')||data.rows.length===(+q('#db-end').value- +q('#db-start').value+1)];
    })()`);
    assert.deepEqual(checks,[id,11,true,true,true,true,true,true,true,true],"table and exports "+id);
    if(id===1)await verifyAcademy();
    if(id===8||id===9)assert.equal(await ev("document.querySelectorAll('#db-result [data-scale]').length"),2);
    if(id===8){
      await until("q('#section-fact').textContent.includes('TW-2330') && q('#section-fact').textContent.includes('3 筆')");
      await ev("q('.db-inspect').focus()");
      for(const type of ["keyDown","keyUp"])await call("Input.dispatchKeyEvent",{type,key:"ArrowLeft",code:"ArrowLeft",windowsVirtualKeyCode:37});
      assert.equal(await ev("q('.db-data [aria-current=true]').rowIndex"),2);
      const {x,y}=await ev(`(()=>{const p=new DOMPoint(75,80).matrixTransform(q('.db-frame svg').getScreenCTM());return {x:p.x,y:p.y}})()`);
      await call("Input.dispatchMouseEvent",{type:"mouseMoved",x,y});
      await until("q('.db-data [aria-current=true]').rowIndex===1");
    }
    await layout();
  }
  const choose=async(name,value)=>{
    await ev(`q('#db-${name}').value='${value}';q('#db-${name}').onchange()`);
    await until("q('#db-result article')||q('#db-result .quality-warn')");
  };
  await choose("chart","10");
  await choose("window","20");
  await choose("heat","200");
  await choose("proxy","TW-0050");
  const event=await ev("downloadChart('json').then(JSON.parse)");
  assert.deepEqual([event.event.proxy.key,event.event.width,event.event.heat,event.rows.length],["TW-0050",20,200,41]);
  await ev("q('#db-link').click()");
  await until("q('#ev-results .db-data') && !q('#ev-run').disabled");
  assert.deepEqual(await ev("['proxy','width','heat'].map(k=>q('#ev-'+k).value)"),["TW-0050","20","200"]);
  const selected=await ev("q('#ev-export').click();downloaded.text().then(JSON.parse)");
  assert.deepEqual(selected.selectedEvent.rows,event.rows);
  assert.deepEqual(selected.selectedEvent.headers,event.headers);
  assert.equal(selected.selectedEvent.id,event.event.id);
  assert.equal(selected.studyVersion,event.version);
  assert.equal(selected.selectedEvent.postCAR,event.rows.at(-1)[4]);
  assert.equal(selected.selectedEvent.windowCAR,event.rows.at(-1)[2]);
  assert.match(await ev("q('.ev-controls').textContent"),/雙控制.*重疊排除.*10 筆/s);
  await ev("q('.ev-sampling').open=true;q('.ev-sampling select').value='未採樣';q('.ev-sampling select').onchange()");
  assert.match(await ev("q('.ev-sampling td:nth-child(2)').textContent"),/未採樣/);
  assert.equal(await ev("document.querySelectorAll('.ev-quarters tr').length"),4);
  await layout();
  await ev(`(()=>{const opt=q('#ev-results select[aria-label^="複核 "]');opt.value="中性";opt.onchange();
    Array.from(q('#ev-results').querySelectorAll('button')).find(b=>b.textContent.startsWith("儲存複核")).click()})()`);
  await until("!q('#ev-run').disabled && q('.ev-evidence').textContent.includes('人工複核 1 筆')");
  const reviewed=await ev("q('#ev-export').click();downloaded.text().then(JSON.parse)");
  assert.deepEqual(reviewed.selectedEvent.rows,event.rows);
  assert.equal(reviewed.model.reviewed,1);
  await ev("q('#ev-width').value='5';q('#ev-width').onchange();location.hash='dashboard'");
  await until("!q('#dashboard').hidden && q('#db-window')?.value==='5' && !!q('#db-result article')");
  assert.equal(await ev("q('#db-proxy').value"),"TW-0050");
  await choose("chart","11");
  await choose("term","sessions-20");
  await choose("basis","close");
  await ev("q('#db-model').selectedIndex=0;q('#db-model').onchange()");
  await until("!!q('#db-result article')");
  const model=await ev("q('#db-model').value");
  await ev("q('#db-link').click()");
  await until("!q('#tracking').hidden && !q('#ft-preview').disabled && q('#ft-study .ft-stats [aria-pressed=true]')");
  assert.equal(await ev("q('#ft-study .ft-stats button').getAttribute('aria-pressed')"),"true");
  assert.deepEqual(await ev("[q('#ft-term').value,q('#ft-basis').value]"),["sessions-20","close"]);
  await ev("q('#ft-forward').click()");
  await until("!q('#ft-ledger').hidden && !!q('#ft-common')");
  assert.match(await ev("q('#ft-common').innerText"),/有效共同樣本 0／40/);
  assert.equal(await ev("q('#ft-common table')"),null);
  await ev("q('#ft-replay').click()");
  await ev("location.hash='dashboard'");
  await until("!q('#dashboard').hidden && !!q('#db-result article')");
  assert.equal(await ev("q('#db-model').value"),model);
  await choose("chart","2");
  await choose("strategy","ma");
  await ev("q('#db-link').click()");
  await until("!q('#backtest').hidden && !!q('#bt-result-strategy')");
  assert.equal(await ev("q('#bt-result-strategy').selectedOptions[0].dataset.strategy"),"ma");
  await ev("q('#bt-audit-open').click()");
  await until("q('#bt-audit')?.open && q('#bt-audit').textContent.includes('凍結版本') && q('#bt-audit').textContent.includes('雙邊換手率')");
  await ev("q('#bt-audit button').click()");
  await until("!q('#bt-audit')");
  await ev("q('#bt-result-strategy').selectedIndex=0;q('#bt-result-strategy').onchange();location.hash='dashboard'");
  await until("!q('#dashboard').hidden && q('#db-strategy')?.value==='hold' && !!q('#db-result article')");
  await ev("q('#db-linked').click()");
  await until("q('#lk-status').dataset.state==='ready' && document.querySelectorAll('.lk-input').length===6");
  await ev("q('#lk-period').value='1M';q('#lk-period').onchange({target:q('#lk-period')})");
  const start=await ev("q('#lk-from').value");
  await ev("q('#lk-engine').value='ec';q('#lk-engine').onchange()");
  await until("q('#lk-status').dataset.state==='ready'");
  assert.equal(await ev("q('#lk-from').value"),start);
  await ev("q('#lk-back').click()");
  await until("q('#linked').hidden && !!q('#db-result article')");
}
async function verifyDisclosures(){
  await ev(`q('#imp-card').open=true;q('#imp-kind').value='facts';q('#imp-kind').onchange();
    q('#imp-feed').value='sec_annual';q('#imp-feed').onchange();`);
  assert.match(await ev("q('#imp-fields').textContent"),/10-K\/A/);
  await ev(`q('#imp-feed').value='tw_monthly';q('#imp-feed').onchange();
    q('#imp-ticker').value='9999';q('#imp-from').value='2025-06';q('#imp-to').value='2025-07';
    q('#imp-check').click()`);
  await until("q('#imp-summary').textContent.includes('缺 2 期')");
  await ev("window.downloaded=null;q('#imp-missing').click()");
  await until("window.downloaded?.type.startsWith('text/csv')");
  assert.match(await ev("downloaded.text()"),/9999.*2025-06.*2025-07/s);
  await ev(`(()=>{const files=new DataTransfer();
    const row={公司代號:"9999",資料年月:"11406","營業收入-當月營收":100,unit:"千元",
      url:"https://openapi.twse.com.tw/v1/opendata/t187ap05_L",file_id:"synthetic",version_id:"v1",
      published_at:"2025-07-08T10:00:00+08:00",available_at:"2025-07-08T11:00:00+08:00",obtained:"2025-07-09T10:00:00+08:00"};
    files.items.add(new File([JSON.stringify([row])],"synthetic.json"));
    q('#imp-file').files=files.files;q('#imp-file').onchange();})()`);
  await until("!q('#imp-preview').disabled");
  await ev("q('#imp-preview').click()");
  await until("q('#imp-error').textContent.includes('有權')");
  await ev("q('#imp-rights').click();q('#imp-preview').click()");
  await until("!q('#imp-confirm').disabled");
  await ev("q('#imp-confirm').click()");
  await until("q('#imp-summary').textContent.includes('缺 1 期') && !q('#imp-feed').disabled");
  assert.match(await ev("q('#imp-timeline').textContent"),/synthetic/);
  await ev("q('#imp-preview').click()");
  await until("!q('#imp-result').hidden && q('#imp-stats').textContent.includes('重複 1')");
  assert.ok(await ev("q('#imp-confirm').disabled"));
  await ev("q('#imp-card').open=false");
}
async function verifyInputs(){
  await ev("location.hash='data?key=TW-2454'");
  await until("!q('#data').hidden && q('#dh-key').value==='TW-2454' && !q('#dh-run').disabled");
  await ev(`q('#dh-period').value='custom';q('#dh-period').dispatchEvent(new Event("input",{bubbles:true}));
    q('#dh-start').value='2025-08-04';q('#dh-end').value='2025-08-29';
    q('#dh-types [value=actions]').checked=q('#dh-types [value=facts]').checked=true;q('#dh-run').click()`);
  await until("q('.input-actions') && q('.input-prices') && q('.input-facts summary')");
  assert.equal(await ev("!!q('.repair-panel input[type=file]')"),false);
  assert.match(await ev("q('.input-facts').textContent"),/1 ／ 1.*缺發布日/);
  await ev("window.downloaded=null;q('.input-actions').click()");
  await until("window.downloaded?.type.startsWith('text/csv')");
  assert.match(await ev("downloaded.text()"),/reviewed.*2454.*2025-08-05.*股息/s);
  await ev(`(()=>{const files=new DataTransfer();
    const data={market:"TW",symbol:"2454",date:"2025-08-05",kind:"股息",amount:2,currency:"TWD",payment_date:"2025-08-12",
      source:"合成驗收",url:"https://mops.twse.com.tw/fixture",file_id:"receipt-01",version_id:"v1",
      obtained:"2025-08-13T10:00:00+08:00",reviewed:"是"};
    files.items.add(new File([JSON.stringify([data])],"receipt.json"));
    q('#imp-file').files=files.files;q('#imp-file').onchange();})()`);
  await until("!q('#imp-preview').disabled");
  await ev("q('#imp-preview').click()");
  await until("!q('#imp-confirm').disabled");
  assert.match(await ev("q('#imp-note').textContent"),/原件核對 1 列/);
  await ev("q('#imp-confirm').click()");
  await until("q('#imp-history').options.length===5");
  await ev("q('#imp-card').open=false;q('.repair-local').click()");
  await until("q('.repair-open')");
  assert.match(await ev("q('.repair-result').textContent"),/股息缺入帳日1 → 0 日/);
  assert.match(await ev("q('.repair-result').textContent"),/receipt-01/);
  await ev("q('.input-evidence summary').click()");
  assert.match(await ev("q('.input-evidence').innerText"),/2025-08-13T10:00:00/);
  await ev("q('.input-evidence summary').click()");
  await ev("q('#imp-kind').value='nav';q('#imp-kind').onchange()");
  await until("!q('#imp-etf-proof').hidden");
  await ev("q('#imp-kind').value='news';q('#imp-kind').onchange()");
  await until("!q('#imp-event-proof').hidden && q('#imp-fields').textContent.includes('sample_status')");
  await verifyDisclosures();
  await ev("location.hash='overview?key=TW-0050'");
  await until("q('.etf-history select')?.options.length===2");
  await ev("q('[data-study=預測實驗室]').click()");
  await until("q('#forecast-lab select')?.options.length===5");
  await ev("q('#forecast-lab select').selectedIndex=4;q('#forecast-lab select').onchange()");
  assert.match(await ev("q('#forecast-lab').textContent"),/實際截至.*未來 36 個月.*估值情境缺少適用資料/);
  await ev("q('[data-study=組合風險]').click()");
  await until("!!q('#risk-freeze')");
  await ev("window.prevConfirm=window.confirm;window.confirm=()=>true;q('#risk-freeze').click();window.confirm=window.prevConfirm");
  await until("q('.analytics').textContent.includes('已凍結 ')");
  await ev("q('.analytics select[aria-label=已凍結組合]').nextElementSibling.click()");
  await until("q('.analytics').textContent.includes('唯讀 · ')");
  await ev("q('[data-study=蒙地卡羅]').click()");
  await until("q('.analytics').textContent.includes('虧損路徑占比')");
  assert.equal(await ev(`q('.profile-grid a[href^="#data"]').hash`),"#data?key=TW-0050");
  await ev("q('.etf-history').open=true");
  await until("q('.etf-rows')");
  assert.match(await ev("q('.etf-history').innerText"),/部分揭露.*未識別 55/);
  await ev("q('.etf-history select').selectedIndex=1;q('.etf-history select').onchange()");
  assert.match(await ev("q('.etf-history').innerText"),/完整揭露.*未識別 0/);
  assert.match(await ev("q('#overview').textContent"),/生效 2026-06-30.*60 筆同幣別含息日報酬/s);
  await layout();
}
async function layout(){
  const errors=await ev(`["html","#guide[open]","#release-panel:not([hidden])"].filter(selector=>{
    const el=document.querySelector(selector);
    return el && el.scrollWidth>el.clientWidth+1;
  })`);
  assert.deepEqual(errors,[]);
  assert.equal(await ev("q('#error').hidden"),true);
}
// DevToolsActivePort can appear before the disposable browser has a page.
// Only wait for the harness. Never retry navigation, API requests or measured actions.
async function debugPage(){
  const url="http://127.0.0.1:"+debug+"/json/list";
  for(let attempt=1;attempt<=10;attempt++){
    try{
      const response=await fetch(url,{signal:AbortSignal.timeout(1500)});
      if(!response.ok)throw Error("DevTools HTTP "+response.status);
      const page=(await response.json()).find(x=>x.type==="page");
      if(page?.webSocketDebuggerUrl)return page.webSocketDebuggerUrl;
    }catch(error){
      const code=error.cause?.code;
      if(!["ECONNREFUSED","ECONNRESET","UND_ERR_SOCKET"].includes(code)||attempt===10)
        throw Error("DevTools discovery: "+(code||error.cause?.message||error.message));
      console.error("DevTools pending",attempt,code);
    }
    await wait(150);
  }
  throw Error("DevTools page unavailable");
}

try {
  ws=new WebSocket(await debugPage());
  await new Promise((resolve,reject)=>{ws.onopen=resolve;ws.onerror=reject;});
  ws.addEventListener("message",e=>{
    const d=JSON.parse(e.data);
    if(d.method==="Fetch.requestPaused"){
      const {requestId,request}=d.params;
      const target=new URL(request.url);
      const local=[url,"http://127.0.0.1:"+chartPort].includes(target.origin);
      if(local)requests++;
      if(!local)blocked.push(target.protocol);
      call(local?"Fetch.continueRequest":"Fetch.failRequest",local?{requestId}:{requestId,errorReason:"BlockedByClient"})
        .catch(e=>{
          // A reload can cancel an already paused loopback request before Chromium resumes it.
          // Every external attempt still fails the release, even if it was also cancelled.
          if(local&&/^Invalid InterceptionId\.?$/.test(e.message))cancelledLocal++;
          else errs.push(e.message);
        });
    }
    if(d.method==="Runtime.exceptionThrown")errs.push(d.params.exceptionDetails.exception?.description||d.params.exceptionDetails.text);
  });
  await call("Fetch.enable",{patterns:[{urlPattern:"http://*"}, {urlPattern:"https://*"}]});
  await call("Runtime.enable");
  await call("Page.enable");
  await call("Emulation.setDeviceMetricsOverride",{width:1280,height:800,deviceScaleFactor:1,mobile:false});
  const modules={bench:"./ui_bench.mjs",linked:"./linked_bench.mjs",startup:"./candidate_bench.mjs",budget:"./candidate_bench.mjs"};
  for(const n of [1,5,20])modules["compare-"+n]="./comparison_bench.mjs";
  if(Object.hasOwn(modules,process.argv[6])){
    const {bench}=await import(modules[process.argv[6]]);
    const result=await bench({ev,call,until,hash,chartPort,capture,requests:()=>requests});
    assert.deepEqual(blocked,[]);
    assert.deepEqual(errs,[]);
    console.log(JSON.stringify({...result,ok:true,blocked:0,browser:(await call("Browser.getVersion")).product}));
  }else await acceptance();

  async function acceptance(){
  await verifyBoot();
  await verifyCharts();
  await verifyInputs();
  await ev("location.hash='lab'");
  await until("!q('#lab').hidden && q('#lab-profiles') && !q('#lab-profiles').disabled");
  await ev("q('#lab-profiles').click()");
  await until("q('#lab-results').textContent.includes('next_bar_open')");
  assert.match(await ev("q('#lab-results').textContent"),/nonoverlapping_round_trips/);
  await ev("q('#lab-source').value='demo';q('#lab-source').onchange();q('#lab-boundary').value='2025-03-07';q('#lab-start').click()");
  await until("q('#lab-results').textContent.includes('時間外測試')");
  assert.match(await ev("q('#lab-results').textContent"),/固定切分 v2.*2025-03-07/);
  await call("Page.navigate",{url:url+"/#overview"});
  await until("document.querySelectorAll('#instrument option').length===4&&!document.querySelector('#version').disabled");
  await ev("window.q=s=>document.querySelector(s);true");
  const keys=["TW-2330","US-AAPL","TW-0050","US-SPX"];
  // Desktop sidebar, context and local-only actions. Use real keys for focus handling.
  assert.equal(await ev("document.querySelectorAll('#nav a').length"),13);
  assert.equal(await ev("q('#menu-toggle')?.getAttribute('aria-expanded')"),"true");
  const keypress=async(key,code)=>{
    for(const type of ["keyDown","keyUp"])await call("Input.dispatchKeyEvent",{
      type,key,code:key,windowsVirtualKeyCode:code,text:type==="keyDown"&&key==="Enter"?"\r":""
    });
  };
  await ev("q('#instrument').value='TW-2330';q('#instrument').onchange();q('#menu-toggle').click()");
  assert.equal(await ev("q('#sidebar').hidden"),true);
  assert.equal(await ev("getComputedStyle(q('.bar')).position"),"sticky");
  await ev("window.beforeReload=true");
  await call("Page.reload");
  await until("!window.beforeReload && document.querySelector('#instrument')?.options.length===4");
  await ev("window.q=s=>document.querySelector(s);q('#menu-toggle').focus()");
  assert.equal(await ev("q('#menu-toggle').getAttribute('aria-expanded')"),"false");
  await keypress("Enter",13);
  await until("document.activeElement===q('#nav [aria-current=page]')");
  await keypress("Escape",27);
  assert.equal(await ev("q('#sidebar').hidden && document.activeElement===q('#menu-toggle')"),true);
  await ev("q('#menu-toggle').click()");
  assert.equal(await ev("getComputedStyle(q('#sidebar')).position"),"fixed");
  assert.deepEqual(await ev("Array.from(document.querySelectorAll('#nav a'),a=>a.hash.slice(1)).sort()"),
    await ev("Object.keys(pages).sort()"));
  for(const page of ["backtest","tracking","paper","data"]){
    assert.equal(await ev(`!!q('#nav a[href="#${page}"]').offsetHeight`),true);
    await ev(`q('#nav a[href="#${page}"]').click()`);
    await until(`!q('#${page}').hidden && q('#nav a[aria-current=page]').hash==='#${page}'`);
    assert.equal(await ev("document.activeElement.id"),"title");
    if(page==="backtest"){
      await until("!q('#bt-next').disabled");
      assert.equal(await ev("q('#bt-next').getBoundingClientRect().bottom<=innerHeight"),true);
    }
    assert.equal(await ev("q('#desk-asset').textContent.includes('2330')"),true);
    await layout();
  }
  await ev("q('#nav a[href=\"#tracking\"]').closest('details').open=false;history.back()");
  await until("!q('#paper').hidden && q('#nav a[aria-current=page]').closest('details').open");
  await ev("location.hash='backtest?key=TW-0050'");
  await until("q('#desk-asset').textContent.includes('0050') && !q('#bt-check').disabled");
  assert.equal(await ev("q('#desk-date').textContent===researchContext.current().latest.quoteDate"),true);
  assert.match(await ev("q('#desk-version').innerText"),/快照/);
  await ev("window.beforeHash=location.hash;q('#menu-toggle').click();q('#menu-toggle').click()");
  assert.equal(await ev("location.hash===beforeHash"),true);
  await ev(`window.savedFetch=window.fetch;window.requests=[];
    window.fetch=(path,options)=>{requests.push(path);return savedFetch(path,options)};
    window.savedConfirm=window.confirm;window.confirm=msg=>{window.onlinePrompt=msg;return false};
    q('#online-update').click();window.confirm=savedConfirm;q('#refresh').click()`);
  await until("requests.includes('/api/reports') && requests.includes('/api/watchlist')");
  assert.match(await ev("window.onlinePrompt"),/0050/);
  assert.equal(await ev("requests.some(p=>p==='/api/run'||p==='/api/batch')"),false);
  await ev("window.fetch=savedFetch;q('#version').click();q('#release-health').open=true;q('#release-transfer').click()");
  await until("!q('#guide').open && !q('#data').hidden && q('#tr-card').open");
  await ev("q('#tr-card').open=false;location.hash='overview'");
  await until("!q('#overview').hidden");
  // Reading positions belong to one snapshot. Explicit destinations override saved positions.
  await until("q('#section-jump')?.options.length>=6");
  await ev("q('#fact-toggle').click()");
  assert.match(await ev("q('#section-fact').innerText"),/2026-12-18.*來源/);
  await ev("q('#fact-toggle').click();q('#pin-page').click();q('#nav-search').value='回測';q('#nav-search').dispatchEvent(new Event('input'))");
  assert.equal(await ev("document.querySelectorAll('#nav a:not([hidden])').length"),1);
  await ev("q('#nav-search').value='';q('#nav-search').dispatchEvent(new Event('input'));q('#focus-reading').click()");
  assert.equal(await ev("q('#focus-reading').ariaPressed==='true'&&!q('#sidebar').offsetWidth"),true);
  await ev("q('#focus-reading').click();q('#section-jump').value='history';q('#section-jump').dispatchEvent(new Event('change'))");
  await until("scrollY>300&&!q('#to-top').hidden && q('#section-jump').value==='history'");
  await ev("location.hash='watch'");
  await until("!q('#watch').hidden");
  await ev("q('#pinned a').click()");
  await until("scrollY>300 && q('#section-jump').value==='history'");
  await ev("q('#instrument').value='TW-2330';q('#instrument').onchange()");
  await until("q('.overview-head')?.textContent.includes('TW-2330') && q('#section-jump').value==='summary' && scrollY<300");
  await ev("q('#instrument').value='TW-0050';q('#instrument').onchange()");
  await until("q('.overview-head')?.textContent.includes('TW-0050') && q('#section-jump').value==='history' && scrollY>300");
  // Wait for the restored chart's local request before jumping past it.
  await until("!!q('#overview .history-ref')");
  await ev("q('#section-jump').value='industry';q('#section-jump').dispatchEvent(new Event('change'))");
  await until("q('.board-fold').open && q('.board-fold').children.length>1 && q('#section-jump').value==='industry'");
  await ev("q('.board-fold summary').click()");
  await until("!q('.board-fold').open");
  await ev("q('#section-jump').value='analytics';q('#section-jump').dispatchEvent(new Event('change'))");
  await until("q('#section-jump').value==='analytics' && q('.analytics').getBoundingClientRect().top<innerHeight");
  await ev("q('#section-jump').value='history';q('#section-jump').dispatchEvent(new Event('change'))");
  await until("q('#section-jump').value==='history' && scrollY>300");
  await ev("q('#nav-search').focus()");
  await call("Input.dispatchKeyEvent",{type:"rawKeyDown",key:"t",code:"KeyT",modifiers:1,windowsVirtualKeyCode:84});
  assert.equal(await ev("scrollY>300 && document.activeElement===q('#nav-search')"),true);
  await ev("q('#nav-search').blur()");
  await ev("location.hash='overview?key=TW-0050&section=summary'");
  await until("q('#section-jump').value==='summary'&&scrollY<300");
  await ev("q('#pin-page').click();window.scrollTo(0,900)");
  await until("!q('#to-top').hidden && q('#read-progress').value>0");
  await call("Emulation.setEmulatedMedia",{features:[{name:'prefers-reduced-motion',value:'reduce'}]});
  await ev("q('#to-top').focus()");
  await keypress("Enter",13);
  await until("scrollY===0 && q('#to-top').hidden");
  await call("Emulation.setEmulatedMedia",{features:[]});
  await ev("location.hash='overview'");
  await until("location.hash==='#overview'");
  const views=[];
  for(const width of [1440]){
    await call("Emulation.setDeviceMetricsOverride",{width,height:960,deviceScaleFactor:1,mobile:false});
    for(const theme of ["light","dark"]){
      await ev(`if(document.documentElement.dataset.theme!=='${theme}')q('#theme').click();true`);
      await until(`document.documentElement.dataset.theme==='${theme}'`);
      for(const key of keys){
        await ev(`q('#instrument').value='${key}';q('#instrument').onchange();true`);
        await until(`q('.overview-head')?.innerText.includes('${key}')`);
        await layout();
      }
      await ev("q('#version').click();q('#version-check').open=true");
      await until("!q('#vc-export').disabled && q('#vc-local').textContent.includes('執行中 v')");
      await ev(`window.originalConfirm=window.confirm;
        window.confirm=()=>false;q('#vc-online').click();window.confirm=window.originalConfirm;
        window.loadVersion=value=>{
          const files=new DataTransfer();
          files.items.add(new File([JSON.stringify(value)],"version.json"));
          q('#vc-file').files=files.files;q('#vc-file').onchange();
        };
        window.demoVersion={format:"quantpilot.version.v1",app:"quantpilot.research.ui",version:"99.10.0",
          title:"合成新版",changes:["測試用摘要"]};
        loadVersion(demoVersion);true`);
      await until("q('#vc-result').textContent.includes('有較新版本')");
      assert.match(await ev("q('#vc-result').innerText"),/99.10.0.*合成新版/);
      await layout();
      if(!views.length)await capture("version-check");
      await ev("loadVersion({format:'bad'});true");
      await until("q('#vc-status').textContent.includes('版本清單 JSON')");
      assert.equal(await ev("q('#vc-result').children.length"),0);
      await ev("q('#version-check').open=false;q('#release-health').open=true");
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
      if(width>=1200){
        await ev("location.hash='data?key=TW-2330'");
        await until("!q('#data').hidden&&q('#dh-key').value==='TW-2330'");
        await ev("q('#dh-period').value='custom';q('#dh-period').dispatchEvent(new Event('input',{bubbles:true}));q('#dh-start').value='2025-01-01';q('#dh-end').value='2026-12-18';q('#dh-run').click()");
        await until("q('#dh-results').innerText.includes('連續樣本差 168 日')");
        assert.match(await ev("q('#dh-results').innerText"),/待查 1 日/);
        await ev("q('.dh-grid [data-state=缺漏]').click()");
        assert.match(await ev("q('#dh-results').innerText"),/2025-08-01/);
        await layout();
        await ev("q('#dh-scope').value='batch';q('#dh-scope').onchange();q('#dh-symbols').value='0050 2330 0050 NONE';q('#dh-all').click();q('#dh-run').click()");
        await until("q('#dh-status').innerText.includes('完成 2 檔')");
        assert.equal(await ev("document.querySelectorAll('#dh-results article').length"),2);
        assert.match(await ev("q('#dh-results').innerText"),/NONE/);
        const taskId=await ev("q('#task-id').textContent");
        assert.match(taskId,/^[a-f0-9]{32}$/);
        assert.match(await ev("q('#task-summary').innerText"),/失敗 1/);
        assert.equal(await ev("q('#task-progress').value"),3);
        await ev("q('#task-retry').click()");
        await until("q('#task-rows').innerText.includes('1 / 2') && q('#dh-status').innerText.includes('完成 2 檔')");
        await ev("window.previousPage=true");
        await call("Page.reload");
        await until("!window.previousPage && document.querySelector('#dh-status')?.innerText.includes('完成 2 檔')");
        await ev("window.q=s=>document.querySelector(s);true");
        assert.equal(await ev("q('#task-id').textContent"),taskId);
        await ev("q('#dh-all').click()");
        await layout();
        await ev("request('/api/watchlist',{action:'add',symbol:'0050'}).then(rows=>{watches=rows})");
        await ev("q('#dh-scope').value='watch';q('#dh-scope').onchange();q('#dh-run').click()");
        await until("q('#dh-status').innerText.includes('完成 1 檔')");
        assert.match(await ev("q('#dh-results').innerText"),/TW-0050/);
        await ev("q('#task-find').value='"+taskId+"';q('#task-lookup').requestSubmit()");
        await until("q('#dh-status').innerText.includes('完成 2 檔')");
        assert.equal(await ev("q('#task-id').textContent"),taskId);
        await ev("q('#dh-scope').value='one';q('#dh-scope').onchange();q('#dh-all').click();q('#dh-types input').click();location.hash='overview'");
        await until("!q('#overview').hidden");
        await ev("location.hash='backtest?key=TW-2330'");
        await until("q('#bt-asset').value==='TW-2330'&&!q('#bt-check').disabled");
        await ev("q('#bt-health').click()");
        await until("!q('#data').hidden&&q('#dh-period').value==='strategy'");
        await ev("q('#dh-run').click()");
        await until("q('#dh-results').textContent.includes('帶入策略')");
        await ev("location.hash='overview'");
        await until("!q('#overview').hidden");
      }
      await capture("overview-"+theme);
      views.push({width,theme});
    }
  }
  // A cached page must follow the active snapshot, even when the report list did not change.
  await ev("q('#instrument').value='TW-2330';q('#instrument').onchange();location.hash='backtest'");
  await until("q('#bt-asset').value==='TW-2330' && !q('#bt-check').disabled");
  await ev("q('#bt-initial').value='123456';q('#bt-initial').dispatchEvent(new Event('input',{bubbles:true}));location.hash='dashboard'");
  await until("q('#db-key').value==='TW-2330'");
  await ev("location.hash='overview'");
  await until("!q('#overview').hidden");
  await ev("q('#instrument').value='TW-0050';q('#instrument').onchange();location.hash='dashboard'");
  await until("!q('#dashboard').hidden");
  assert.equal(await ev("q('#db-key').value"),"TW-0050");
  await ev("q('#db-chart').value='2';q('#db-chart').onchange()");
  await until("q('#db-link').hash.startsWith('#backtest?key=TW-0050')");
  await ev("q('#db-link').click()");
  await until("q('#bt-asset').value==='TW-0050' && !q('#bt-check').disabled");
  assert.equal(await ev("q('#bt-fields [value=growth]').disabled"),true);
  await ev("q('#bt-check').click()");
  await until("q('#bt-preflight').innerText.includes('ETF 不適用')");
  assert.doesNotMatch(await ev("q('#bt-preflight').innerText"),/淨利/);
  await ev("location.hash='decision'");
  await until("q('#dc-key')?.value==='TW-0050'");
  await ev("history.back()");
  await until("!q('#backtest').hidden && q('#bt-asset').value==='TW-0050'");
  await ev("location.hash='backtest?key=TW-2330'");
  await until("q('#bt-asset').value==='TW-2330' && !q('#bt-check').disabled");
  assert.equal(await ev("q('#bt-initial').value"),"123456");
  await ev("window.previousPage=true");
  await call("Page.reload");
  await until("!window.previousPage && document.querySelector('#bt-asset')?.value==='TW-2330' && !document.querySelector('#bt-check').disabled");
  await ev("window.q=s=>document.querySelector(s);true");
  await until("!q('#bt-run').disabled && q('#bt-form').checkValidity()");
  assert.equal(await ev("q('#bt-steps [aria-current=step]').dataset.step"),"1");
  await ev("q('#bt-next').click();q('#bt-preset').value='income';q('#bt-apply').click()");
  assert.equal(await ev("q('#bt-fast').disabled && q('#bt-fields [value=drip]').checked"),true);
  const formSnapshot="JSON.stringify([location.hash,history.state,Array.from(new FormData(q('#bt-form'))),q('#bt-initial').value])";
  const priorForm=await ev(formSnapshot);
  await ev("q('#bt-fields [value=drip]').closest('.ac-strategy').querySelector('button').click()");
  assert.equal(await ev("q('#ac-name').textContent"),"股息再投入");
  await ev("q('#ac-volume').value=0;q('#ac-run').click()");
  await until("!q('#ac-run').disabled && q('.ac-lab').innerText.includes('拒單')");
  await ev("q('#ac-close').click()");
  assert.equal(await ev(formSnapshot),priorForm);
  await ev("q('#bt-preset').value='oscillator';q('#bt-apply').click();q('#bt-rsiDays').value='0'");
  await ev("q('#bt-preset').value='basic';q('#bt-apply').click();q('#bt-fast').value='30';q('#bt-next').click()");
  assert.equal(await ev("q('#bt-rsiDays').disabled"),true);
  assert.equal(await ev("document.activeElement.id"),"bt-fast");
  await ev("q('#bt-fast').value='5';q('#bt-next').click()");
  assert.match(await ev("q('#bt-review').innerText"),/TW-2330.*歷史探索[\s\S]*成本[\s\S]*保留/);
  await ev("q('#bt-mode').value='rolling';q('#bt-mode').dispatchEvent(new Event('input',{bubbles:true}))");
  assert.match(await ev("q('#bt-review').innerText"),/最終保留 40 日/);
  await ev("q('#bt-mode').value='explore';q('#bt-mode').dispatchEvent(new Event('input',{bubbles:true}))");
  await ev("window.beforeConfirm=window.confirm;window.confirm=msg=>{window.runPrompt=msg;return false};q('#bt-run').click()");
  await until("!!window.runPrompt && !q('#bt-run').disabled");
  assert.match(await ev("window.runPrompt"),/買進持有[\s\S]*定期定額/);
  assert.equal(await ev("q('#bt-result').children.length"),0);
  await ev("window.confirm=()=>true");
  // Six prior sessions after the August gap. A mixed selection must stop for a choice.
  await ev("q('#bt-start').value='2025-08-12';q('#bt-run').click()");
  await until("q('#bt-common') && q('#bt-ready') && !q('#bt-run').disabled");
  assert.match(await ev("q('#bt-preflight').innerText"),/6／19 日.*13 日/);
  assert.equal(await ev("q('#bt-result').children.length"),0);
  await layout();
  await ev("window.oldConfirm=window.confirm;window.confirm=()=>false;q('#bt-common').click()");
  assert.equal(await ev("q('#bt-start').value"),"2025-08-12");
  await ev("window.confirm=()=>true;q('#bt-common').click();window.confirm=window.oldConfirm");
  await until("!q('#bt-check').disabled && q('#bt-preflight').innerText.includes('3／3')");
  assert.equal(await ev("q('#bt-start').value"),"2025-08-29");
  await ev("q('#bt-start').value='2025-08-12';q('#bt-start').dispatchEvent(new Event('input',{bubbles:true}))");
  assert.equal(await ev("q('#bt-preflight').children.length"),0);
  await ev("q('#bt-check').click()");
  await until("q('#bt-ready') && !q('#bt-check').disabled");
  // A real local run carries its frozen version all the way to the trace.
  await ev("q('#bt-ready').click()");
  await until("q('#bt-result').children.length>0 && !!history.state?.research?.run");
  assert.equal(await ev("q('#bt-start').value"),"2025-08-12");
  assert.deepEqual(await ev("Array.from(document.querySelectorAll('#bt-fields [name=strategy]:checked'),b=>b.value)"),["hold","dca"]);
  assert.equal(await ev("q('#bt-steps [aria-current=step]').dataset.step"),"4");
  const ctx=await ev("history.state.research");
  assert.equal(await ev("q('#desk-version').textContent"),"凍結 "+ctx.version.slice(0,10));
  await ev("location.hash='dashboard'");
  await until("q('#db-run')?.value===history.state.research.run && !!q('#db-result svg')");
  assert.equal(await ev("history.state.research.version"),ctx.version);
  await ev("location.hash='decision'");
  await until("q('#dc-run')?.value===history.state.research.run");
  assert.equal(await ev("q('#dc-run').value"),ctx.run);
  const originalTrace=await traceEvidence(ctx);
  assert.equal(await ev("q('#dc-term').value"),"12");
  for(const m of [1,3,6,12,36]){
    await ev(`q('#dc-term').value='${m}';q('#dc-term').onchange()`);
    assert.equal(await ev("document.querySelectorAll('.dc-scenarios article').length"),3);
    assert.match(await ev("q('.dc-scenarios').innerText"),/發生機率 —/);
  }
  assert.match(await ev("q('.dc-brief').innerText"),/證據差異/);
  assert.equal(await ev("document.documentElement.scrollWidth>innerWidth+1"),false);
  // Hold a single status response to force navigation before the worker finishes.
  await ev("location.hash='backtest'");
  await until("!q('#backtest').hidden && !q('#bt-run').disabled");
  await ev(`window.originalFetch=window.fetch;
    window.fetch=async (path,options)=>{
      const response=await originalFetch(path,options);
      if(path==='/api/backtest' && JSON.parse(options.body).op==='status'){
        window.fetch=originalFetch;
        await new Promise(r=>window.finishPoll=r);
      }
      return response;
    };
    q('#bt-steps [data-step="3"]').click();q('#bt-run').click()`);
  await until("!!window.finishPoll");
  await ev("location.hash='backtest?key=TW-0050'");
  await until("q('#context-label').textContent.includes('TW-0050') && q('#bt-form').hidden");
  await ev("window.confirm=window.beforeConfirm;window.finishPoll()");
  await until("!q('#bt-form').hidden && q('#bt-asset').value==='TW-0050' && !q('#bt-run').disabled");
  assert.equal(await ev("q('#bt-result').children.length"),0);
  await ev("location.hash='tracking?key=TW-0050&basis=close'");
  await until("q('#ft-key').value==='TW-0050' && !q('#ft-preview').disabled");
  assert.equal(await ev("q('#ft-basis').value"),"close");
  await until("q('#ft-study').textContent.includes('延伸模型實證')");
  assert.match(await ev("q('#ft-study').textContent"),/簡單基準/);
  await ev(`q('#ft-pool').open=true;
    const form={format:'quantpilot.universe.v1',pool:'示範',market:'TW',currency:'TWD',basis:'total_return_pct',
      periods:[{start:'2025-01-02',end:'2025-03-31',known:'2024-12-27',selectedAt:'2024-12-30',settled:'2025-04-01',
      version:'test-1',rosterSource:'https://example.org/members',outcomeSource:'https://example.org/results',
      expected:2,complete:true,delistingsChecked:true,
      members:[{id:'A',symbol:'1111',selected:true},{id:'B',symbol:'2222',selected:false}],
      outcomes:[{id:'A',pct:20,delisted:null},{id:'B',pct:-80,delisted:'2025-02-10'}]}]};
    const input=new DataTransfer();
    input.items.add(new File([JSON.stringify(form)],'cohorts.json'));
    q('#ft-cohorts').files=input.files;q('#ft-cohorts').onchange();q('#ft-assess').click()`);
  await until("q('#ft-pool-result').innerText.includes('各期算術平均')");
  assert.match(await ev("q('#ft-pool-result').innerText"),/-30%.*20%.*50/);
  await ev("q('#ft-pool').scrollIntoView({block:'start',behavior:'instant'})");
  await layout();
  await capture("universe");
  await ev("q('#ft-pool').open=false");
  await ev("location.hash='paper'");
  await until("q('#pt-key').value==='TW-0050'");
  await ev("location.hash='events'");
  await until("q('#ev-key').value==='TW-0050'");
  await ev("location.hash='dashboard?key=US-SPX'");
  await until("!q('#context-notice').hidden && q('#dashboard').hidden");
  await ev("location.hash='decision?key=TW-2330&stamp=missing'");
  await until("q('#context-notice').innerText.includes('找不到指定')");
  assert.equal(await ev("q('#online-update').disabled && q('#desk-date').textContent==='—'"),true);
  // Desktop-only, disposable profile. Capture the downloaded file without touching user Downloads.
  await call("Emulation.setDeviceMetricsOverride",{width:1440,height:960,deviceScaleFactor:1,mobile:false});
  await ev("location.hash='data?key=TW-2330'");
  await until("!q('#data').hidden&&q('#tr-root').textContent.includes('原環境')&&!q('#tr-controls').disabled");
  await ev("q('#tr-card summary').click()");
  await ev(`window.confirm=()=>true;
    const normal=HTMLAnchorElement.prototype.click,create=URL.createObjectURL;
    URL.createObjectURL=function(blob){window.savedFile=blob;return create.call(this,blob);};
    HTMLAnchorElement.prototype.click=function(){if(!this.download)normal.call(this);};
    q('#tr-exchange').click()`);
  await until("window.savedFile?.type==='application/json'");
  assert.equal(await ev("savedFile.text().then(s=>JSON.parse(s).restorable)"),false);
  await ev(`const inputs=new DataTransfer();
    inputs.items.add(new File([savedFile],'same.json',{type:'application/json'}));
    inputs.items.add(new File(['{'],'bad.json',{type:'application/json'}));
    q('#task-files').files=inputs.files;q('#task-import').click();true`);
  await until("q('#task-status').textContent.includes('交換檔比對 · 已結束')");
  assert.match(await ev("q('#task-summary').textContent"),/略過 1.*失敗 1/);
  await ev("window.savedFile=null;q('#task-log').click()");
  await until("window.savedFile?.type==='application/json'");
  assert.equal(await ev("savedFile.text().then(s=>JSON.parse(s).items.length)"),2);
  await layout();
  // Exercise mapping, isolation and explicit confirmation in a disposable import library.
  await ev("q('#imp-card').open=true");
  await until("q('#imp-kind').options.length===9");
  const csvRows=[
    '市場,外部碼,來源,檔案識別碼,交易日,商品類型,開盤價,最高價,最低價,收盤價,幣別,價格口徑,成交量,量單位',
    'TW,0050,測試,A,2025-08-01,ETF,100,102,99,101,TWD,原始,800,股',
    'TW,0050,測試,A,2025-02-30,ETF,100,102,99,101,TWD,原始,800,股'
  ].join("\n");
  const chooseCsv=`(()=>{const files=new DataTransfer();
    files.items.add(new File([${JSON.stringify(csvRows)}],'demo.csv',{type:'text/csv'}));
    q('#imp-file').files=files.files;q('#imp-file').onchange();})()`;
  await ev(chooseCsv);
  await until("!q('#imp-map').hidden&&!q('#imp-preview').disabled");
  await ev("document.querySelectorAll('#imp-mapping select')[1].value='symbol';q('#imp-save').click()");
  await ev(chooseCsv);
  await until("q('#imp-status').textContent.includes('已套用儲存的對應')");
  await ev("q('#imp-preview').click()");
  await until("!q('#imp-result').hidden");
  assert.match(await ev("q('#imp-stats').innerText"),/可新增 1.*拒收 1/);
  assert.match(await ev("q('#imp-issues').innerText"),/2025-02-30/);
  assert.equal(await ev("q('#imp-history').options.length"),0);
  await ev("q('#imp-errors').click()");
  assert.match(await ev("savedFile.text()"),/交易日.*2025-02-30/);
  await layout();
  await ev("q('#imp-confirm').click()");
  await until("q('#imp-history').options.length===1");
  await ev("window.savedFile=null;q('#imp-export').click()");
  await until("window.savedFile?.type==='application/json'");
  assert.deepEqual(await ev("savedFile.text().then(s=>JSON.parse(s).rows.map(r=>r.symbol))"),["0050"]);
  await ev("q('#imp-card').open=false");
  // Offline sources require preview and explicit activation. Do not contact a real website.
  await ev("q('#src-card').open=true");
  await until("q('#src-type').options.length===6&&!q('#src-controls').disabled");
  await ev("q('#src-name').value='本機淨值';q('#src-purpose').value='單元驗收';q('#src-kind').value='nav';q('#src-symbol').value='0050';q('#src-save').click()");
  await until("!q('#src-test').disabled&&!q('#src-controls').disabled");
  const sampleCsv=`(()=>{const files=new DataTransfer();
    files.items.add(new File(["日期,外部淨值,幣別,報酬口徑\\n2025-08-01,101,TWD,價格"],"nav.csv"));
    q('#src-file').files=files.files;q('#src-file').onchange();q('#src-test').click();})()`;
  await ev(sampleCsv);
  await until("!q('#src-preview').hidden&&!q('#src-controls').disabled");
  assert.match(await ev("q('#src-counts').innerText"),/拒收 1/);
  assert.ok(await ev("q('#src-enable').disabled"));
  await ev("document.querySelectorAll('#src-mapping select')[1].value='value';q('#src-map').click()");
  await until("!q('#src-enable').disabled&&!q('#src-controls').disabled");
  assert.match(await ev("q('#src-normalized').innerText"),/0050/);
  await layout();
  await ev("q('#src-enable').click()");
  await until("!q('#src-confirm').disabled&&!q('#src-controls').disabled");
  assert.match(await ev("q('#src-list').innerText"),/首選/);
  await ev("q('#src-confirm').click()");
  await until("q('#src-status').textContent.includes('已另存')&&!q('#src-controls').disabled");
  assert.equal(await ev("q('#imp-history').options.length"),2);
  await ev("q('#mt-card').open=true");
  await until("q('#mt-body').innerText.includes('本機淨值')");
  assert.match(await ev("q('#mt-body').innerText"),/擷取 100%/);
  await ev("q('#mt-body button[value=diagnostics]').click()");
  await until("!!q('#health-download')");
  await ev("window.previousSave=transferDesk.save;transferDesk.save=blob=>window.healthBlob=blob;q('#health-download').click();transferDesk.save=window.previousSave;true");
  const diagnostic=await ev("healthBlob.text()");
  assert.doesNotMatch(diagnostic,/本機淨值|TW-0050|https?:|[a-f0-9]{32}/i);
  assert.ok(JSON.parse(diagnostic).sources.length);
  await ev("window.oldHealthConfirm=window.confirm;window.confirm=()=>true;q('#health-clear').click();window.confirm=oldHealthConfirm");
  await until("q('#mt-body').innerText.includes('尚無請求樣本')");
  await ev("q('#mt-body button[value=imports]').click();q('#mt-body details').open=true");
  assert.match(await ev("q('#mt-body').innerText"),/下載匯入原件/);
  await ev("q('#mt-body button[value=history]').click()");
  assert.ok(await ev("q('#mt-body a').href.includes('/report/')"));
  await ev("q('#mt-body button[value=space]').click()");
  assert.match(await ev("q('#mt-body').innerText"),/任務與暫存/);
  await ev("q('#mt-preview').click()");
  await until("q('#mt-review').innerText.includes('目前沒有')");
  assert.equal(await ev("!!q('#mt-clean')"),false);
  await ev("q('#mt-verify').click()");
  await until("q('#mt-status').innerText.includes('份目錄備份')");
  await ev("q('#mt-card').open=false;q('#src-disable').click()");
  await until("q('#src-list').innerText.includes('已停用')&&!q('#src-controls').disabled");
  await ev("q('#src-new').click();q('#src-type').value='api';q('#src-type').dispatchEvent(new Event('input',{bubbles:true}));q('#src-name').value='公開資料';q('#src-purpose').value='離線設定';q('#src-url').value='https://example.org/public';q('#src-save').click()");
  await until("q('#src-choice').options.length===3&&!q('#src-controls').disabled");
  await ev("q('#src-test').click()");
  await until("q('#src-error').textContent.includes('條款')");
  await layout();
  await ev("q('#src-card').open=false");
  // Start with the original strategy dates and use a user-selected synthetic bar only.
  await ev("location.hash='backtest?key=TW-2330'");
  await until("!q('#backtest').hidden&&!q('#bt-repair').disabled&&q('#bt-asset').value==='TW-2330'");
  await ev("q('#bt-start').value='2025-07-31';q('#bt-end').value='2025-08-04';q('#bt-fields [value=growth]').checked=true;q('#bt-check').click()");
  await until("q('#bt-fill') && !q('#bt-check').disabled");
  await ev("q('#bt-fill').click()");
  await until("!q('#data').hidden&&q('.repair-local')&&q('#dh-results').innerText.includes('帶入策略')");
  assert.equal(await ev("q('#dh-types [value=facts]').checked"),true);
  await ev("window.savedFile=null;q('.imp-gap').click()");
  await until("window.savedFile?.type.startsWith('text/csv')");
  assert.match(await ev("savedFile.text()"),/2330.*2025-08-01/);
  assert.equal(await ev("q('#imp-symbol').value"),"2330");
  await ev("q('#imp-card').open=false;q('.repair-local').click()");
  await until("q('.repair-result')&&q('.repair-template')");
  assert.match(await ev("q('.repair-result').innerText"),/查無可核對日線/);
  await ev("window.savedFile=null;q('.repair-template').click()");
  await until("window.savedFile?.type==='application/json'");
  await ev("q('.repair-return').click()");
  await until("q('.repair-local')&&!q('#dh-run').disabled");
  await ev(`savedFile.text().then(s=>{
    const doc=JSON.parse(s), files=new DataTransfer();
    Object.assign(doc.data.prices[0],{open:100,close:100,high:101,low:99,adjusted:100,volume:10});
    doc.priceEvidence={source:"測試",url:"https://example.org",obtained:"2025-08-01T12:00:00Z",actions:[]};
    files.items.add(new File([JSON.stringify(doc)],"test.json",{type:"application/json"}));
    q('.repair-panel input').files=files.files;q('.repair-local').click();
  })`);
  await until("q('.repair-open')");
  assert.match(await ev("q('.repair-result').innerText"),/缺漏 1 日 → 0 日/);
  await layout();
  await ev("q('.repair-open').click()");
  await until("!q('#backtest').hidden&&!q('#bt-check').disabled&&q('#bt-version').value.length===64");
  assert.equal(await ev("q('#bt-start').value"),"2025-07-31");
  await ev("location.hash='data?key=TW-2330'");
  await until("!q('#data').hidden&&!q('#tr-controls').disabled");
  await ev("q('#tr-include').click();q('#tr-export').click()");
  await until("window.savedFile?.type==='application/zip'");
  const backupDigest=await ev("savedFile.arrayBuffer().then(b=>crypto.subtle.digest('SHA-256',b)).then(b=>Array.from(new Uint8Array(b),x=>x.toString(16).padStart(2,'0')).join(''))");
  assert.match(backupDigest,/^[a-f0-9]{64}$/);
  await ev(`const dt=new DataTransfer();
    dt.items.add(new File([savedFile],'test.zip',{type:'application/zip'}));
    q('#tr-file').files=dt.files;q('#tr-file').onchange();true`);
  await until("!q('#tr-trial').disabled&&!q('#tr-controls').disabled");
  await layout();
  await ev("q('#tr-trial').click()");
  await until("!q('#tr-switch').disabled&&!q('#tr-controls').disabled&&q('#tr-target').value!=='original'");
  assert.match(await ev("q('#tr-message').textContent"),/試還原成功/);
  await ev("q('#tr-apply').click();q('#tr-switch').click()");
  await until("typeof transferDesk!=='undefined'&&document.querySelector('#tr-root')?.textContent.includes('已還原環境')");
  await ev("window.q=s=>document.querySelector(s);window.confirm=()=>true;true");
  assert.ok(await ev("request('/api/backtest',{op:'list'}).then(rows=>rows.length>0)"));
  assert.equal(await ev("reportItems.length"),4);
  assert.ok(await ev("localStorage.getItem(storageKey('qp:theme'))"));
  assert.ok(await ev("!q('#active-environment').hidden&&q('#tr-card').open"));
  assert.equal(await ev("request('/api/data-tasks',{op:'list'}).then(r=>r.jobs.length)"),0);
  assert.equal(await ev("request('/api/imports',{op:'history'}).then(r=>r.length)"),0);
  assert.equal(await ev("request('/api/sources',{op:'list'}).then(r=>r.sources.length)"),0);
  const restored=await ev("environmentId");
  assert.notEqual(restored,"original");
  await ev("location.hash="+JSON.stringify("decision?"+new URLSearchParams({key:ctx.key,stamp:ctx.stamp,version:ctx.version,run:ctx.run})));
  await until("q('#dc-run')?.value==="+JSON.stringify(ctx.run));
  const restoredTrace=await traceEvidence(ctx);
  assert.deepEqual(restoredTrace,originalTrace);
  await capture("restored-trade");
  await ev("location.hash='data?key=TW-2330'");
  await until("!q('#data').hidden&&!q('#tr-controls').disabled");
  await ev("q('#tr-target').value='original';q('#tr-target').onchange();q('#tr-switch').click()");
  await until("document.querySelector('#tr-root')?.textContent.includes('原環境')");
  await layout();
  assert.deepEqual(errs,[]);
  assert.deepEqual(blocked,[]);
  console.log(JSON.stringify({ok:true,browser:(await call("Browser.getVersion")).product,views,keys,chartViews:19,
    blocked:blocked.length,cancelledLocal,backupDigest,restored,originalTrace,restoredTrace,captures}));
  }
} catch(e) {
  console.error(e.stack,errs);
  if(ws?.readyState===1)console.error(await ev("[location.hash,document.activeElement?.id,document.querySelector('#menu-toggle')?.ariaExpanded,document.querySelector('#bt-range')?.textContent,document.querySelector('#bt-status')?.textContent,document.querySelector('#bt-form :invalid')?.id,history.state]").catch(()=>""));
  if(ws?.readyState===1)console.error(await ev("['error','service-message','overview-content','bt-status','db-result','dc-body','context-notice'].map(id=>document.getElementById(id)?.innerText.slice(0,115))").catch(()=>""));
  process.exitCode=1;
} finally {
  if(ws?.readyState===1)ws.send(JSON.stringify({id:++id,method:"Browser.close"}));
  setTimeout(()=>process.exit(process.exitCode||0),500);
}
