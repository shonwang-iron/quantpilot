// Runs in the disposable, network-restricted CDP profile only.
import assert from "node:assert/strict";
import {fixture,summary} from "./ui_bench.mjs";

export function setup(series){
  const select=(id,value)=>{const el=$(id);el.value=value;el.dispatchEvent(new Event("change"));};
  const wait=ms=>new Promise(r=>setTimeout(r,ms));
  const paint=()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r())));
  const status=()=>$("lk-status").dataset.state;
  const figures=()=>Array.from(document.querySelectorAll("#lk-grid output"),n=>n.textContent);
  const check=(v,label)=>{if(!v)throw Error(label+" "+$("lk-status").textContent+" "+figures().join("|"));};
  const input=()=>document.querySelector(".lk-input");
  let calls=0,mode="fixed";
  const original=window.fetch;
  window.fetch=async(path,opts)=>{
    if(path!=="/api/v2/market/query")return original(path,opts);
    const {symbols:[key],versions,rev}=JSON.parse(opts.body);
    calls++;
    // Intentionally ignore cancellation so the first symbol can finish last.
    if(mode==="slow")await wait({"TW-2330":820,"TW-0050":420,"US-AAPL":10}[key]);
    if(mode==="failed")return Response.json({error:{message:"離線失敗測試"}},{status:503});
    const bars=mode==="empty"?[]:series.bars?.map(b=>({...b,symbol:key}))??series[0].map(([day,v],i)=>{
      const close=120+v;
      return {symbol:key,row:[day,close-1,close+2,close-2,close,60+series[1][i][1]],
        linked:{macd:series[2][i][1],rsi:50+series[3][i][1]/2,
          mood:day==="2023-03-02"?null:series[4][i][1],benchmark:100+series[5][i][1]}};
    });
    return Response.json({rev,version:versions,data:{bars},warnings:[],meta:{sources:{[key]:{
      unit:key==="US-AAPL"?"USD":"TWD",date:series.bars?.at(-1).row[0]??series[0].at(-1)[0],source:"合成重播 "+key,
      benchmark:"合成指數",benchmarkSource:"合成重播",zone:"測試日曆"}}}});
  };
  async function ready(state="ready"){
    for(let i=0;i<200&&status()==="loading";i++)await wait(25);
    check(status()===state,state);
    await paint();
  }
  function fire(type,index){
    const el=input(),box=el.getBoundingClientRect(),n=Number(el.getAttribute("aria-valuemax"))+1;
    el.dispatchEvent(new PointerEvent(type,{clientX:box.left+box.width*(index+.5)/n}));
  }
  async function replay(name){
    $("lk-engine").value=name;
    const tasks=[],gaps=[];
    const observer=new PerformanceObserver(list=>tasks.push(...list.getEntries()));
    observer.observe({type:"longtask"});
    let last=performance.now(),frame;
    function tick(now){gaps.push(now-last);last=now;frame=requestAnimationFrame(tick);}
    frame=requestAnimationFrame(tick);
    const before=calls,t=performance.now();
    $("db-linked").click();
    await ready();
    const mount=performance.now()-t,cursor=[],brush=[];
    check(calls===before+1,"single query");
    check(document.querySelectorAll("#lk-grid .lk-canvas canvas").length>=6,"renderers");
    const independent=document.querySelectorAll("#lk-grid .lk-row select")[5];
    independent.value="benchmark";independent.onchange();
    const previous=figures()[5];
    const dates=series[0].slice(-365).map(row=>row[0]);
    const from=dates.indexOf("2023-03-01"),to=dates.indexOf("2023-04-30");
    for(let run=0;run<3;run++){
      const start=performance.now();
      fire("pointerdown",from);fire("pointermove",to);fire("pointerup",to);await paint();
      brush.push(performance.now()-start);
      check($("lk-from").value==="2023-03-01"&&$("lk-to").value==="2023-04-30"&&
        figures().slice(0,5).every(v=>v.startsWith("2023-04-30"))&&figures()[5]===previous,"DASH-001");
      for(let j=0;j<5;j++){
        const s=performance.now();
        fire("pointermove",10);fire("pointermove",j);await paint();
        cursor.push(performance.now()-s);
        for(const pane of document.querySelectorAll("#lk-grid article:not(:last-child)")){
          const box=pane.querySelector(".lk-input").getBoundingClientRect();
          const x=pane.querySelector("i").getBoundingClientRect().left-box.x;
          check(Math.abs(x-box.width*(j+.5)/61)<2,"axis "+x+" of "+box.width);
        }
        check(figures().slice(0,5).every(v=>v.startsWith(dates[from+j]))&&
          figures()[4].includes("N/A")===(j===1)&&figures()[5]===previous,"DASH-002");
      }
      fire("pointerleave",0);await paint();
      check(!document.querySelector(".lk-input i:not([hidden])"),"leave");
      $("lk-undo").click();check($("lk-from").value===dates[0],"undo");
      $("lk-redo").click();check($("lk-to").value==="2023-04-30","redo");
      $("lk-reset").click();check($("lk-from").value===dates[0],"reset");
      await paint();
    }
    check(calls===before+1,"cached zoom");
    cancelAnimationFrame(frame);
    tasks.push(...observer.takeRecords());observer.disconnect();
    return {mount,cursor,brush,longTasks:tasks.map(t=>t.duration),maxFrame:Math.max(...gaps)};
  }
  async function race(){
    mode="slow";const n=calls;
    $("lk-refresh").click();await wait(165);
    select("lk-key","TW-0050");await wait(165);
    select("lk-key","US-AAPL");check(status()==="loading"&&!figures().length,"pending");
    await ready();await wait(640);
    check(calls===n+3&&$("lk-status").textContent.startsWith("US-AAPL")&&
      !$("lk-grid").textContent.includes("TWD")&&$("lk-base").options.length===1,"DASH-005");
    for(const state of ["empty","failed"]){
      mode=state;$("lk-refresh").click();await ready(state==="empty"?"empty":"error");
      check(!figures().length,"stale chart");
    }
    return true;
  }
  window.demo={replay,race,fire,paint,ready,figures,queries:()=>calls};
}

export async function bench({ev,call,until,hash,chartPort,capture}){
  const payload=JSON.stringify(fixture()),results={};
  const size=width=>call("Emulation.setDeviceMetricsOverride",{width,height:900,deviceScaleFactor:1,mobile:false});
  const go=async()=>{
    await call("Page.navigate",{url:"about:blank"});
    await until("location.href==='about:blank'");
    await call("Network.clearBrowserCache");
    await call("Page.navigate",{url:"http://127.0.0.1:"+chartPort+"/#dashboard?key=TW-2330"});
    await until("!!document.querySelector('#db-result article')");
  };
  const press=async(key,code)=>{
    for(const type of ["keyDown","keyUp"])await call("Input.dispatchKeyEvent",{type,key,code:key,windowsVirtualKeyCode:code,
      text:type==="keyDown"&&key==="Enter"?"\r":""});
  };
  await size(1280);await go();
  await ev("$('db-linked').click()");
  await until("$('lk-status').dataset.state!=='loading'");
  assert.equal(await ev("$('lk-status').dataset.state"),"ready",await ev("$('lk-status').textContent"));
  assert.equal(await ev("document.querySelectorAll('.lk-input').length"),6);
  await capture("linked-local");
  const {dashboard}=await import("./dashboard_check.mjs");
  const checks=await dashboard({ev,call,until,press,capture});
  for(const name of ["ec","lw"]){
    const rounds=[];
    for(let round=1;round<=3;round++){
      await go();
      await ev("("+setup.toString()+")("+payload+")");
      for(const cache of ["cold","warm"]){
        rounds.push({round,cache,...await ev("demo.replay('"+name+"')")});
        if(cache==="cold")await ev("$('lk-back').click()");
      }
    }
    await ev("document.querySelector('.lk-input').focus()");
    await press("Home",36);
    await until("document.querySelector('.lk-input').getAttribute('aria-valuenow')==='0'");
    assert.ok(await ev("Math.abs(document.querySelector('.lk-input i').getBoundingClientRect().left-document.querySelector('.lk-input').getBoundingClientRect().left)<3"));
    await press("ArrowRight",39);
    await until("document.querySelector('.lk-input').getAttribute('aria-valuenow')==='1'");
    await press("End",35);
    await until("document.querySelector('.lk-input').getAttribute('aria-valuenow')==='364'");
    assert.ok(await ev("Math.abs(document.querySelector('.lk-input i').getBoundingClientRect().left-document.querySelector('.lk-input').getBoundingClientRect().right)<3"));
    for(const width of [1280,640]){
      await size(width);
      for(const theme of ["dark","light"]){
        await ev("document.documentElement.dataset.theme='"+theme+"';$('lk-key').focus();true");
        await press("Tab",9);
        const metrics=await ev(`(()=>{
          const root=$("linked"),s=getComputedStyle(document.activeElement);
          const controls=[...root.querySelectorAll("button,select,input")];
          const luminance=color=>color.match(/[0-9]+/g).slice(0,3).reduce((sum,c,i)=>{
            const n=c/255;
            return sum+[.2126,.7152,.0722][i]*(n<=.04045?n/12.92:((n+.055)/1.055)**2.4);
          },0);
          const ratio=(a,b)=>Math.max(a+.05,b+.05)/Math.min(a+.05,b+.05);
          const bg=luminance(getComputedStyle(root).backgroundColor);
          const fg=luminance(getComputedStyle($("lk-status")).color);
          return [document.activeElement.id,s.outlineStyle,root.scrollWidth-root.clientWidth,
            controls.every(e=>e.getBoundingClientRect().right<=innerWidth+1),
            ratio(bg,fg)>=4.5&&ratio(bg,luminance(s.outlineColor))>=3,
            controls.filter(e=>e.closest(".lk-row")&&!e.closest("article")).every(e=>{
              e.scrollIntoView({block:"center"});
              const r=e.getBoundingClientRect();
              return document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)===e;
            })];
        })()`);
        assert.deepEqual(metrics,["lk-base","solid",0,true,true,true],name+" "+width+" "+theme+" "+metrics);
        if(theme==="dark")await capture("linked-"+name+"-"+width);
      }
    }
    await size(1280);
    await ev("$('lk-key').focus()");
    if(await ev("$('lk-key').selectedIndex>0"))await press("Home",36);
    else await press("End",35);
    await until("$('lk-key').value!== 'TW-2330'&&$('lk-status').dataset.state==='ready'");
    await ev("$('lk-key').value='TW-2330';$('lk-key').onchange()");
    await until("$('lk-status').dataset.state==='ready'");
    assert.equal(await ev("demo.race()"),true);
    await ev("$('lk-back').focus()");await press("Enter",13);
    await until("document.activeElement.id==='db-linked'&&document.querySelectorAll('#db-list button').length===19");
    const stats={};
    for(const cache of ["cold","warm"]){
      const samples=rounds.filter(r=>r.cache===cache);
      stats[cache]=Object.fromEntries(["mount","cursor","brush"].map(k=>[k,summary(samples.flatMap(r=>r[k]))]));
    }
    results[name]={stats,rounds};
  }
  return {fixture:hash(payload),checks,results};
}
