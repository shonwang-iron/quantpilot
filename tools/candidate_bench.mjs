// Disposable desktop CDP only. Keep the real local API timings separate from UI stress.
import assert from "node:assert/strict";
import os from "node:os";
import {writeFileSync} from "node:fs";
import {join} from "node:path";
import {setup} from "./linked_bench.mjs";
import {summary} from "./ui_bench.mjs";

function fixture(count){
  // The dashboard displays daily bars. Aggregate minute stress data before display.
  const bars=[],minutes=count===100000?200:1;
  for(let i=0;i<count;i++){
    const day=new Date(Date.UTC(2025,0,1-Math.ceil(count/minutes)+Math.floor(i/minutes))).toISOString().slice(0,10);
    const close=100+i*17%103;
    if(i%minutes===0)bars.push({row:[day,close-1,close+1,close-2,close,0]});
    const bar=bars.at(-1),r=bar.row;
    r[2]=Math.max(r[2],close+1);r[3]=Math.min(r[3],close-2);r[4]=close;r[5]+=60+i%71;
    bar.linked={macd:i%61-30,rsi:i%99,mood:i%101-50,benchmark:100+i%73};
  }
  return {bars};
}

async function local(){
  const stamp=latestItems().find(i=>i.key==="TW-2330").stamp;
  const path="/api/series/TW-2330/"+stamp+"?months=60&basis=adjusted";
  const api=[];
  let rows;
  for(let i=0;i<100;i++){
    const start=performance.mark("read");
    const response=await fetch(path,{cache:"no-store"});
    const data=await response.json();
    api.push(performance.now()-start.startTime);
    if(!response.ok||!data.rows?.length||(rows&&rows!==data.rows.length))throw Error("local daily API");
    rows=data.rows.length;
  }
  return {api,rows};
}

async function interact(){
  const {fire,paint,ready,figures,queries}=window.demo;
  const tasks=[],cursor=[],zoom=[];
  const watch=new PerformanceObserver(list=>tasks.push(...list.getEntries()));
  watch.observe({type:"longtask"});
  let frame,last=performance.now(),maxFrame=0,dom=0,heap=0;
  function tick(now){
    maxFrame=Math.max(maxFrame,now-last);last=now;frame=requestAnimationFrame(tick);
  }
  async function measure(action){
    const start=performance.mark("action");
    action();await paint();
    const elapsed=performance.now()-start.startTime;
    dom=Math.max(dom,document.getElementsByTagName("*").length);
    heap=Math.max(heap,performance.memory?.usedJSHeapSize||0);
    return elapsed;
  }
  frame=requestAnimationFrame(tick);
  $("lk-engine").value="lw";
  const start=performance.now();
  $("db-linked").click();await ready();
  const mount=performance.now()-start;
  if(document.querySelectorAll("#lk-grid .lk-canvas canvas").length<6||queries()!==1)throw Error("six charts");
  const first=$("lk-from").value;
  for(let j=0;j<5;j++){
    zoom.push(await measure(()=>{fire("pointerdown",10);fire("pointermove",90);fire("pointerup",90);}));
    if(first===$("lk-from").value)throw Error("zoom");
    for(let i=0;i<8;i++){
      const before=figures()[0];
      cursor.push(await measure(()=>fire("pointermove",i*7)));
      if(before===figures()[0]||new Set(figures().map(v=>v.slice(0,10))).size!==1)throw Error("cursor sync");
    }
    zoom.push(await measure(()=>$("lk-reset").click()));
    if(first!==$("lk-from").value)throw Error("reset");
  }
  cancelAnimationFrame(frame);
  tasks.push(...watch.takeRecords());watch.disconnect();
  return {mount,cursor,zoom,maxFrame,dom,heap,queries:queries(),longTasks:tasks.map(t=>t.duration)};
}

export async function bench({call,ev,until,chartPort,hash}){
  const url="http://127.0.0.1:"+chartPort+"/#dashboard?key=TW-2330";
  const rounds=[],probes=[],folder=process.argv[5];
  const checkpoint=stage=>{
    if(folder)writeFileSync(join(folder,"progress.json"),JSON.stringify({stage,rounds,probes}));
  };
  const open=async label=>{
    checkpoint(label);
    await call("Page.navigate",{url:"about:blank"});
    await until("location.href==='about:blank'");
    await call("Page.navigate",{url});
    try{
      await until("!!document.querySelector('#db-result article') && ['key','start','end'].every(k=>{const e=document.getElementById('db-'+k);return e&&!e.disabled&&e.options.length>1})");
    }finally{
      const probe=await ev("typeof qpService==='undefined'?null:qpService.probe").catch(()=>null);
      probes.push({label,probe});
      checkpoint(label);
    }
    return ev("new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r(performance.now()))))");
  };
  if(process.argv[6]==="startup")return {cold:await open("cold"),warm:await open("warm"),probes};
  for(const count of [1260,5000,50000,100000]){
    const data=fixture(count),payload=JSON.stringify(data),digest=hash(payload);
    for(let round=1;round<=3;round++){
      const label=count+"-"+round;
      await open(label+"-open");
      checkpoint(label+"-api");
      const {api,rows}=await ev("("+local.toString()+")()");
      checkpoint(label+"-charts");
      await ev("("+setup.toString()+")("+payload+")");
      const {zoom,cursor,...stats}=await ev("("+interact.toString()+")()");
      assert.equal(stats.queries,1);
      rounds.push({count,round,digest,displayRows:data.bars.length,apiRows:rows,...stats,
        api:summary(api),cursor:summary(cursor),zoom:summary(zoom)});
      checkpoint(label+'-complete');
    }
  }
  return {rounds,probes,cpu:os.cpus()[0].model,ram:os.totalmem(),dpi:96,gpu:"disabled",viewport:"1280x800"};
}
