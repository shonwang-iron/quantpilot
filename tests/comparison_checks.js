const assert=require("node:assert/strict");
const items=["TW-2330","TW-0050"].map(key=>({key,stamp:"v1",latest:{type:key==="TW-2330"?"股票":"ETF"}}));
const body=marketComparison.plan(items,"2026-01-02","2026-01-06");
assert.equal(body.range.toExclusive,"2026-01-07");
assert.throws(()=>marketComparison.plan([...items,items[0]],"2026-01-01","2026-01-02"));
assert.throws(()=>marketComparison.plan([...items,{...items[0],key:"US-DEMO"}],"2026-01-01","2026-01-02"));
const [a,b]=body.symbols;
const days=["2026-01-02","2026-01-05","2026-01-06"];
const batch={days,series:{[a]:[10,12,15],[b]:[100,null,80]},sources:{}};
const result=marketComparison.project(body,batch);
assert.equal(result.count,2);
assert.deepEqual(result.lines[0].points,[100,null,150]);
assert.deepEqual(result.lines[1].points,[100,null,80]);
assert.equal(result.lines[1].change,-20);
assert.ok(result.lines[1].missing.has(days[1]));
assert.ok(!result.lines[0].missing.has(days[1]));
for(const [values,expected] of [[[null,null,null],0],[[null,10,null],1]]){
  const model=marketComparison.project(body,{...batch,series:{[a]:[4,3,2],[b]:values}});
  assert.equal(model.count,expected);
  assert.ok(model.lines.every(r=>r.change===null));
}
const source={sha256:"fixture",zone:"Asia/Taipei",unit:"TWD"};
function page(day,cursor){
  return {rev:2,version:body.versions,warnings:[],meta:{sources:{[a]:source,[b]:source},
    basis:"adjusted",calendar:"v1",nextCursor:cursor},
    data:{sessions:[[day,a],[day,b]],bars:[{symbol:a,row:[day,1,1,1,1]}]}};
}
async function verify(){
  const read=(post,ctrl=new AbortController())=>marketComparison.pages(body,2,ctrl.signal,post);
  for(const mutate of [
    p=>{p.rev=3;},p=>{p.version={...p.version,[a]:"late"};},p=>{p.meta.calendar="v2";},
    p=>{p.meta.sources[b]={...source,sha256:"late"};},p=>{p.meta.nextCursor="next";},
    p=>{p.data.sessions[0][0]=days[0];},p=>{p.data.bars[0].row[4]=0;}
  ]){
    let calls=0;
    await assert.rejects(read(async()=>{
      if(!calls++)return page(days[0],"next");
      const p=page(days[1],null);mutate(p);return p;
    }));
    assert.equal(calls,2);
  }
  const controller=new AbortController();
  let calls=0;
  await assert.rejects(read(async()=>{calls++;controller.abort();return page(days[0],"next");},controller),
    {name:"AbortError"});
  assert.equal(calls,1);
}
verify().catch(e=>{console.error(e);process.exitCode=1;});
