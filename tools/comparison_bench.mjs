// Real loopback HTTP against disposable synthetic reports. No mocked response or quota override.
import assert from "node:assert/strict";
import os from "node:os";
import {summary} from "./ui_bench.mjs";

async function measure(count){
  const keys=["TW-2330",...Array.from({length:count-1},(_,i)=>"TW-"+(9001+i))];
  const items=keys.map(key=>latestItems().find(i=>i.key===key));
  if(items.some(i=>!i))throw Error("missing local comparison fixture");
  const body=marketComparison.plan(items,"2026-01-01","2026-06-30");
  const rounds=[],target=$("cmp-result");
  $("cmp-panel").open=true;
  await new Promise(r=>setTimeout(r,50));
  let duplicates=0;
  for(let n=0;n<10;n++){
    await request("/api/v2/health",{op:"clear",confirm:true});
    for(const phase of ["cold","warm"]){
      const cache=chartCore.queries(),unique=new Set(),controller=new AbortController();
      const post=(url,query,signal)=>{
        if(unique.has(query.cursor))duplicates++;
        unique.add(query.cursor);
        return request(url,query,signal);
      };
      const read=()=>marketComparison.read(body,rounds.length+1,controller.signal,cache,post);
      const start=performance.now();
      const [batch,second]=await Promise.all([read(),read()]);
      const loaded=performance.now();
      if(second!==batch||await read()!==batch||unique.size!==batch.pageMs.length)throw Error("duplicate batch");
      const before=performance.now(),model=marketComparison.project(body,batch);
      const projected=performance.now();
      if(!model.count||model.count!==model.days.length-(count>1?1:0))throw Error("unexpected date intersection "+model.count+"/"+model.days.length);
      if(model.lines.some(l=>l.points[model.first]!==100||l.points.filter(p=>p===null).length!==model.days.length-model.count))
        throw Error("normalization or missing value");
      marketComparison.paint(target,model);
      await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
      rounds.push({phase,query:loaded-start,projection:projected-before,render:performance.now()-projected,
        pageMs:batch.pageMs,common:model.count,days:model.days.length});
    }
  }
  return {rounds,duplicates};
}

async function verify(ev,until){
  await ev(`(async()=>{
    const item=latestItems().find(i=>i.key==="TW-2330");
    const body={...marketComparison.plan([item],"2026-01-01","2026-06-30"),linked:true,workspace:true,rev:99,limit:100};
    delete body.comparison;
    const q="/api/v2/market/query",first=await request(q,body);
    const second=await request(q,{...body,cursor:first.meta.nextCursor});
    const a=first.meta.sources[item.key],b=second.meta.sources[item.key];
    if(!first.meta.nextCursor||!a.projection||a.projection!==b.projection||!a.workspace?.events?.length||b.workspace||
       a.sha256!==b.sha256||second.version[item.key]!==item.stamp)throw Error("missing evidence projection");
    const changed=await fetch(q,{method:"POST",headers:{"Content-Type":"application/json","X-Quantpilot-Token":token},
       body:JSON.stringify({...body,cursor:first.meta.nextCursor,rev:100})});
    if(changed.status!==409||(await changed.json()).error.code!=="SNAPSHOT_CHANGED")throw Error("stale page accepted");
    $("cmp-clear").click();
    $("cmp-panel").scrollIntoView({block:"center"});
    // Cancel on the first real dispatch and immediately replace the selected peer.
    const original=window.fetch;
    window.comparisonCancelled=false;
    window.fetch=(path,options)=>{
      const sent=original(path,options);
      if(path===q&&JSON.parse(options.body).comparison){
        window.fetch=original;
        options.signal.addEventListener("abort",()=>{window.comparisonCancelled=true;},{once:true});
        queueMicrotask(()=>{
          $("cmp-clear").click();
          document.querySelector('#cmp-list [value="TW-9002"]').click();
        });
      }
      return sent;
    };
    document.querySelector('#cmp-list [value="TW-9001"]').click();
  })()`);
  await until("window.comparisonCancelled && $('cmp-result').textContent.includes('TW-9002')");
  assert.equal(await ev("$('cmp-result').textContent.includes('TW-9001')"),false);
  assert.equal(await ev("!!document.querySelector('#cmp-list [value=\"US-AAPL\"],#cmp-list [value=\"TW-IDX.TWII\"]')"),false);
  await ev(`document.querySelector('#cmp-list [value="TW-9001"]').click()`);
  await until("$('cmp-status').textContent.includes('已核對 3 檔')");
  await ev("$('cmp-result').querySelector('details').open=true");
  await until("$('cmp-result').querySelector('details').textContent.includes('TW-9001')");
  await ev("$('lk-base').value='TW-0050';$('lk-base').onchange();true");
  await until("$('cmp-panel').open && $('cmp-status').textContent.includes('已核對 3 檔')");
  await ev("$('cmp-clear').click()");
  assert.equal(await ev("$('cmp-result').childElementCount"),0);
  return true;
}

export async function bench({ev,call,until,chartPort,capture}){
  const count=Number(process.argv[6].split("-")[1]);
  await call("Page.navigate",{url:"http://127.0.0.1:"+chartPort+"/#dashboard?key=TW-2330"});
  await until("!!document.querySelector('#db-result article')");
  await ev("$('db-linked').click()");
  await until("$('lk-status').dataset.state==='ready' && !$('cmp-panel').hidden");
  const {rounds,duplicates}=await ev("("+measure.toString()+")("+count+")");
  const stats=phase=>{
    const samples=rounds.filter(r=>r.phase===phase);
    return Object.fromEntries(["query","projection","render"].map(k=>[k,summary(samples.map(r=>r[k]))]));
  };
  assert.ok(rounds.every(r=>r.pageMs.length===(count===20?2:1)&&r.common===rounds[0].common));
  const projectionAndCancel=count===1?await verify(ev,until):false;
  if(count===5){
    await ev(`$("lk-from").value="2026-01-01";$("lk-to").value="2026-06-30";$("lk-apply").click();
      for(const k of ["TW-9001","TW-9002","TW-9003","TW-9004"])
        document.querySelector('#cmp-list [value="'+k+'"]').click();`);
    await until("$('cmp-status').textContent.includes('已核對 5 檔')");
    await ev("$('cmp-result').scrollIntoView({block:'center'})");
    await capture("comparison-five");
  }
  return {count,fixture:"local-v2-2026-h1",cpu:os.cpus()[0].model,duplicates,projectionAndCancel,
    common:rounds[0].common,pages:rounds[0].pageMs.length,cold:stats("cold"),warm:stats("warm"),rounds};
}
