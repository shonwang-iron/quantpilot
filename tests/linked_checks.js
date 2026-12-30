const assert=require("node:assert/strict");
const days=Array.from({length:800},(_,i)=>chartCore.iso(Date.UTC(2022,1,i+1)));
const sessions=["2025-01-03","2025-01-06","2025-01-07"];
for(const [day,lo,hi] of [["2024-12-31",0,0],["2025-01-03",0,1],["2025-01-04",1,1],
                          ["2025-01-06",1,2],["2025-01-07",2,3],["2025-01-08",3,3]]){
  assert.equal(chartCore.bound(sessions,day),lo);
  assert.equal(chartCore.bound(sessions,day,true),hi);
}
const close=Array(50000).fill(10);
close[22]=25;close[23]=1;close[78]=2;close[79]=17;
const reduced=chartCore.miniature(Object.freeze(close));
assert.ok(reduced.length<=2002);
assert.deepEqual(reduced.slice(0,5),[0,22,23,78,79]);
assert.equal(reduced.at(-1),49999);
assert.deepEqual(chartCore.miniature([1,2,3]),[0,1,2]);
const events=[],frames=[];
const store=chartCore.store(days,"TW-2330","TW-0050",["k","v","macd","rsi"],(_,event)=>{
  events.push(event);
  assert.equal(store.send("UNDO"),false); // re-entrant observer
},fn=>frames.push(fn));
const change=(group,from,to,id,rev)=>store.send("RANGE_CHANGED",{group,from,to},"k",id,rev);
const initial=store.state.ranges.A;
for(const panel of ["macd","rsi"])store.send("GROUP_CHANGED",{panel,group:"B"});
assert.ok(change("A","2023-03-01","2023-04-30","zoom"));
assert.equal(store.state.ranges.B,initial);
assert.equal(change("B",days[0],days[5],"zoom"),false);
assert.equal(change("B",days[0],days[5],"late",0),false);
assert.ok(store.send("UNDO"));
assert.equal(store.state.ranges.A,initial);
store.send("REDO");
assert.deepEqual(store.state.ranges.A,["2023-03-01","2023-04-30"]);
store.send("GROUP_CHANGED",{panel:"v",group:"v"});
change("A",days[0],days[1]);
assert.deepEqual(store.state.ranges.v,["2023-03-01","2023-04-30"]);
store.send("UNDO");change("B",days[0],days[4]);
assert.equal(store.redo,false);
for(let i=0;i<60;i++)change("A",days[i],days[i+10]);
for(let i=0;i<50;i++)assert.ok(store.send("UNDO"));
assert.equal(store.undo,false);
const before=events.length;
for(let i=0;i<4;i++)store.cursor("A",days[i],"k");
assert.equal(frames.length,1);
frames.shift()();
assert.equal(events.length,before+1);
assert.equal(events.at(-1).at,Date.parse(days[3]));
store.cursor("A",null,"k");store.destroy();frames.shift()();
assert.equal(events.length,before+1);
assert.deepEqual(chartCore.windowFor(["2024-02-29","2024-03-01","2024-03-31"],"1M"),["2024-03-01","2024-03-31"]);

const widgets=chartCore.store(days,"TW-2330",null,["rsi"],()=>{},fn=>frames.push(fn));
const id=chartCore.nextId(widgets.state.widgets,"rsi");
assert.equal(id,"rsi-2");
const original=widgets.state.widgets[0],baseRange=widgets.state.ranges.A;
widgets.send("LAYOUT",{widgets:[{...original,group:"A"},{...original,id,option:"rsi7",group:id}],
  ranges:{...widgets.state.ranges,[id]:initial},window:7});
widgets.send("RANGE_CHANGED",{group:id,from:days[1],to:days[5]});
assert.equal(widgets.state.ranges.A,baseRange);
assert.deepEqual(widgets.state.ranges[id],[days[1],days[5]]);
widgets.send("GROUP_CHANGED",{panel:id,group:"B"});
assert.equal(widgets.state.ranges[id],undefined);
widgets.send("UNDO");
assert.equal(widgets.state.groups[id],id);
assert.deepEqual(widgets.state.widgets.map(w=>w.option),["rsi","rsi7"]);
widgets.send("UNDO");widgets.send("UNDO");
assert.deepEqual(widgets.state.widgets,[original]);
widgets.send("REDO");assert.equal(widgets.state.widgets[1].id,id);
widgets.destroy();

async function leases(){
  let count=0,resolve,active;
  const start=signal=>new Promise(done=>{count++;resolve=done;active=signal;});
  const q=chartCore.queries(),a=new AbortController(),b=new AbortController();
  const one=q.read({a:1,b:2},a.signal,start);
  const two=q.read({b:2,a:1},b.signal,start);
  await Promise.resolve();a.abort();await Promise.resolve();
  assert.equal(active.aborted,false);assert.equal(count,1);
  resolve("value");
  await assert.rejects(one,{name:"AbortError"});assert.equal(await two,"value");
  assert.equal(await q.read({a:1,b:2},b.signal,start),"value");
  assert.equal(count,1);
  const late=q.read("late",b.signal,start);
  await Promise.resolve();b.abort();await Promise.resolve();
  assert.ok(active.aborted);
  const next=q.read("late",new AbortController().signal,async()=>"new");
  resolve("stale");await assert.rejects(late,{name:"AbortError"});
  assert.equal(await next,"new");
  const read=fn=>q.read("fail",new AbortController().signal,fn);
  await assert.rejects(read(async()=>{throw Error("failed");}));
  assert.equal(await read(async()=>"retry"),"retry");
}
leases().catch(e=>{console.error(e);process.exitCode=1;});
