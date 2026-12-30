"use strict";

// Exchange-local day labels are encoded as UTC midnight, never browser-local dates.
const chartCore=(()=>{
  const iso=time=>new Date(time).toISOString().slice(0,10);
  // Sorted session labels. The upper bound is exclusive, including on market holidays.
  function bound(days,day,upper=false){
    let lo=0,hi=days.length;
    while(lo<hi){
      const mid=Math.floor((lo+hi)/2);
      if(days[mid]<day||(upper&&days[mid]===day))lo=mid+1;
      else hi=mid;
    }
    return lo;
  }
  function windowFor(days,period){
    const end=days.at(-1),date=new Date(end);
    if(period==="MAX")return [days[0],end];
    if(period.endsWith("D")&&period!=="YTD")return [days.at(-parseInt(period))||days[0],end];
    if(period==="YTD")date.setUTCMonth(0,1);
    else if(period==="1W")date.setUTCDate(date.getUTCDate()-6);
    else{
      const day=date.getUTCDate(),months=parseInt(period)*(period.endsWith("Y")?12:1);
      date.setUTCMonth(date.getUTCMonth()-months+1,0);
      date.setUTCDate(Math.min(date.getUTCDate(),day)+1);
    }
    const start=iso(date);
    return [days[bound(days,start)],end];
  }

  const limit=12;
  const options={
    price:{price:"日 K",close:"收盤線"},volume:{volume:"成交量",thousands:"成交量（千股）"},
    macd:{macd:"MACD 柱",dif:"DIF 線",signal:"訊號線"},
    rsi:{rsi:"RSI 14",rsi6:"RSI 6",rsi7:"RSI 7",rsi9:"RSI 9",rsi21:"RSI 21",rsi28:"RSI 28",rsi30:"RSI 30"},
    mood:{mood:"7 日情緒",count:"7 日可評分筆數"},benchmark:{benchmark:"基準收盤",relative:"基準首值為 100"}
  };
  const widget=({type,id=type,option=type,width=1,height=1})=>({id,type,option,width,height});
  function nextId(widgets,type){
    for(let n=1;n<=limit;n++){
      const id=n===1?type:type+"-"+n;
      if(!widgets.some(w=>w.id===id))return id;
    }
  }
  function caption({type,id,option}){
    return options[type][option]+(id===type?"":" · #"+id.split("-")[1]);
  }
  function store(days,symbol,benchmark,panels,notify,frame=requestAnimationFrame){
    const initial=windowFor(days,"1Y"),past=[],future=[],seen=new Set();
    const groups=Object.fromEntries(panels.map(p=>[p,"A"]));
    let state={symbol,benchmark,groups,ranges:{A:initial,B:initial},
      widgets:panels.map(type=>widget({type})),window:30};
    let rev=0,seq=0,busy=false,closed=false,scheduled=false;
    const pending=new Map();
    function cursor(group,day,origin){
      if(closed||busy)return;
      pending.set(group,{day,origin});
      if(scheduled)return;
      scheduled=true;
      frame(()=>{
        scheduled=false;
        if(closed)return;
        busy=true;
        try{
          for(const [group,{day,origin}] of pending){
            notify(state,{id:"cursor:"+ ++seq,seq,rev,origin,group,kind:"CROSSHAIR_MOVED",
              at:day==null?null:Date.parse(day)});
          }
        }finally{pending.clear();busy=false;}
      });
    }
    function send(kind,payload={},origin="toolbar",id,expected=rev){
      if(closed||busy||expected!==rev||seen.has(id))return false;
      const {group,from,to,panel}=payload;
      let next;
      if(kind==="UNDO"||kind==="REDO"){
        const undo=kind==="UNDO",source=undo?past:future;
        if(!source.length)return false;
        (undo?future:past).push(state);
        next=source.pop();
      }else{
        if(kind==="LAYOUT"){
          const {widgets,ranges,window}=payload;
          const groups=Object.fromEntries(widgets.map(w=>[w.id??w.type,w.group]));
          next={...state,widgets:widgets.map(widget),groups,ranges,window};
        }else if(kind==="GROUP_CHANGED"&&Object.hasOwn(state.groups,panel)&&["A","B",panel].includes(group)){
          if(state.groups[panel]===group)return false;
          const ranges={...state.ranges};
          if(group===panel)ranges[group]=ranges[state.groups[panel]];
          else delete ranges[panel];
          next={...state,groups:{...state.groups,[panel]:group},ranges};
        }else if(kind==="RANGE_CHANGED"&&Object.hasOwn(state.ranges,group)){
          if(!from||!to)return false;
          const first=days[bound(days,from)],last=days[bound(days,to,true)-1];
          if(!first||!last||first>last)return false;
          const old=state.ranges[group];
          if(old[0]===first&&old[1]===last)return false;
          next={...state,ranges:{...state.ranges,[group]:[first,last]}};
        }else return false;
        past.push(state);
        if(past.length>50)past.shift();
        future.length=0;
      }
      state=next;
      pending.clear();
      busy=true;
      try{
        seq++;
        id??=origin+":"+seq;
        seen.add(id);
        if(seen.size>256)seen.delete(seen.values().next().value);
        notify(state,{id,origin,seq,rev:++rev,kind,group,payload});
      }finally{busy=false;}
      return true;
    }
    return {send,cursor,get state(){return state;},get rev(){return rev;},
      get undo(){return !!past.length;},get redo(){return !!future.length;},
      destroy(){closed=true;pending.clear();}};
  }

  function stable(value){
    if(Array.isArray(value))return value.map(stable);
    if(value&&typeof value==="object")
      return Object.fromEntries(Object.keys(value).sort().map(k=>[k,stable(value[k])]));
    return value;
  }
  // Only settled results enter the byte-bounded LRU. Leases share in-flight work.
  function queries(maxBytes=8*1024*1024){
    const cache=new Map(),pending=new Map();
    let bytes=0;
    function read(key,signal,fetcher){
      const k=JSON.stringify(stable(key));
      if(signal.aborted)return Promise.reject(signal.reason);
      if(cache.has(k)){
        const hit=cache.get(k);
        cache.delete(k);cache.set(k,hit);
        return Promise.resolve(hit.value);
      }
      let job=pending.get(k);
      if(!job){
        job={controller:new AbortController(),refs:0};
        pending.set(k,job);
        job.promise=Promise.resolve().then(()=>fetcher(job.controller.signal)).then(value=>{
          job.controller.signal.throwIfAborted();
          const size=2*(k.length+JSON.stringify(value).length);
          if(size<=maxBytes){
            while(bytes+size>maxBytes){
              const oldest=cache.keys().next().value;
              bytes-=cache.get(oldest).size;
              cache.delete(oldest);
            }
            cache.set(k,{value,size});bytes+=size;
          }
          return value;
        }).finally(()=>{if(pending.get(k)===job)pending.delete(k);});
      }
      job.refs++;
      function release(){
        // Let synchronous replacement subscribers attach before aborting.
        if(--job.refs===0)queueMicrotask(()=>{
          if(!job.refs&&pending.get(k)===job){pending.delete(k);job.controller.abort();}
        });
      }
      signal.addEventListener("abort",release,{once:true});
      return job.promise.finally(()=>{
        if(!signal.aborted){signal.removeEventListener("abort",release);release();}
      }).then(value=>{signal.throwIfAborted();return value;});
    }
    function clear(){
      for(const job of pending.values())job.controller.abort();
      pending.clear();cache.clear();bytes=0;
    }
    return {read,clear};
  }
  // Limit the miniature's SVG work to two extrema per horizontal unit.
  // Return original indices so pointer hit tests and event markers stay on the full axis.
  function miniature(values,width=1000){
    const n=values.length;
    if(n<=width*2)return values.map((_,i)=>i);
    const points=[0];
    for(let x=0;x<width;x++){
      const start=Math.floor(x*n/width),end=Math.floor((x+1)*n/width);
      let low=start,high=start;
      for(let i=start+1;i<end;i++){
        if(values[i]<values[low])low=i;
        if(values[i]>values[high])high=i;
      }
      for(const index of [Math.min(low,high),Math.max(low,high)]){
        if(index!==points.at(-1))points.push(index);
      }
    }
    if(points.at(-1)!==n-1)points.push(n-1);
    return points;
  }
  return {limit,options,widget,nextId,caption,store,windowFor,queries,iso,bound,miniature};
})();
