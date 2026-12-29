// Only runs in release_check's disposable profile with loopback-only interception.
import os from "node:os";
import assert from "node:assert/strict";

async function replay(series){
  const tasks=[];
  const observer=new PerformanceObserver(list=>tasks.push(...list.getEntries()));
  observer.observe({type:"longtask"});
  const paint=()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve())));
  const grid=document.createElement("main");
  grid.style.cssText="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));width:100%;max-width:none";
  document.getElementById("bench-grid")?.remove();
  grid.id="bench-grid";
  grid.style.cssText+=";position:fixed;inset:0;z-index:9999;overflow:auto;background:white";
  document.body.append(grid);
  const panes=series.map(()=>grid.appendChild(document.createElement("article")));
  function draw(offset){
    panes.forEach((pane,i)=>{
      pane.replaceChildren();
      chartReader.draw(pane,{key:"TW-2330",id:3,count:1,timed:true,title:"合成序列 "+i,
        headers:["日期","變動"],rows:series[i].slice(offset,offset+60)},offset);
    });
  }
  const start=performance.now();
  draw(0);
  await paint();
  const mount=performance.now()-start;
  const cursor=[],pan=[];
  for(let step=0;step<50;step++){
    const t=performance.now();
    for(const pane of panes){
      const input=pane.querySelector(".db-inspect");
      input.value=(step*13)%60;
      input.dispatchEvent(new Event("input"));
    }
    await paint();
    cursor.push(performance.now()-t);
    if(step%5===0){
      const shift=performance.now();
      draw((step+5)*24);
      await paint();
      pan.push(performance.now()-shift);
    }
  }
  tasks.push(...observer.takeRecords());
  observer.disconnect();
  return {mount,cursor,pan,charts:grid.querySelectorAll(".db-frame svg").length,
    longTasks:tasks.map(t=>t.duration)};
}

export function summary(samples){
  const sorted=samples.slice().sort((a,b)=>a-b);
  const at=p=>sorted[Math.ceil(sorted.length*p)-1]??null;
  return {n:sorted.length,p50:at(.5),p95:at(.95)};
}

export function fixture(){
  return Array.from({length:6},(_,k)=>Array.from({length:1260},(_,i)=>
    [new Date(Date.UTC(2020,0,i+1)).toISOString().slice(0,10),((i+7)*(k+31)%113)-56]));
}

export async function bench({ev,call,until,hash,chartPort,requests}){
  const payload=JSON.stringify(fixture()),rounds=[];
  await call("Emulation.setDeviceMetricsOverride",{width:1440,height:960,deviceScaleFactor:1,mobile:false});
  for(let round=1;round<=3;round++){
    await call("Page.navigate",{url:"about:blank"});
    await until("location.href==='about:blank'");
    await call("Network.clearBrowserCache");
    for(const cache of ["cold","warm"]){
      const before=requests();
      if(cache==="cold"){
        await call("Page.navigate",{url:"http://127.0.0.1:"+chartPort+"/#dashboard?key=TW-2330"});
        await until("!!document.querySelector('#db-result article')");
      }
      const ready=requests();
      const sample=await ev("("+replay.toString()+")("+payload+")");
      assert.equal(sample.charts,6);
      rounds.push({round,cache,requests:requests()-before,interactionRequests:requests()-ready,...sample});
    }
  }
  const stats={};
  for(const cache of ["cold","warm"]){
    const rows=rounds.filter(r=>r.cache===cache);
    stats[cache]=Object.fromEntries(["mount","cursor","pan","longTasks"].map(k=>[k,summary(rows.flatMap(r=>r[k]))]));
  }
  return {fixture:"six-svg-v1",inputDigest:hash(payload),unit:"ms",rounds,stats,
    host:{os:os.platform(),release:os.release(),arch:os.arch(),cpu:os.cpus()[0].model,
      cores:os.cpus().length,ramBytes:os.totalmem(),viewport:[1440,960],gpu:false}};
}
