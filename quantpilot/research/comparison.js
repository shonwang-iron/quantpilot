"use strict";

// One version-pinned batch per selection, shared by the chart and coverage table.
const marketComparison=(()=>{
  const el=id=>$("cmp-"+id);
  const colours=["#1976d2","#d97706","#108477","#b354b8","#cc405b","#7463bf","#1687aa","#77883c",
    "#b45024","#81726b","#478ddd","#d5a10a","#359a47","#e05792","#9763d5","#6285ae","#b07832",
    "#179893","#a96573","#737b8a"];

  function plan(items,from,to){
    const selected=[items[0],...items.slice(1).sort((a,b)=>a.key.localeCompare(b.key))];
    const region=selected[0]?.key.slice(0,2);
    if(!region||selected.length>20||new Set(selected.map(i=>i.key)).size!==selected.length||
        selected.some(i=>i.key.slice(0,2)!==region||!["股票","ETF"].includes(i.latest.type)))
      throw Error("請選擇同市場的股票或 ETF，含主標的最多 20 檔。");
    return {symbols:selected.map(i=>i.key),versions:Object.fromEntries(selected.map(i=>[i.key,i.stamp])),
      range:{from,toExclusive:chartCore.iso(Date.parse(to)+86400000),exchangeZone:region==="TW"?"Asia/Taipei":"America/New_York"},
      basis:"adjusted",interval:"1d",comparison:true,limit:2000};
  }

  async function pages(body,rev,signal,post){
    const {symbols,versions,range}=body,series=new Map(symbols.map(k=>[k,new Map()]));
    const dates=new Set(),seen=new Set(),warnings=new Set(),pageMs=[];
    let cursor,sources,calendar;
    do{
      signal.throwIfAborted();
      const start=performance.now();
      const page=await post("/api/v2/market/query",{...body,rev,cursor},signal);
      pageMs.push(performance.now()-start);
      signal.throwIfAborted();
      const meta=page.meta;
      sources??=meta.sources;calendar??=meta.calendar;
      if(page.rev!==rev||meta.basis!==body.basis||calendar!==meta.calendar||symbols.some(key=>{
        const info=meta.sources[key];
        return !info?.sha256||info.sha256!==sources[key].sha256||page.version[key]!==versions[key]||
          info.zone!==range.exchangeZone||info.unit!==(key.startsWith("TW-")?"TWD":"USD");
      }))throw Error("比較快照、曆法或幣別已變更，請重讀快照。");
      for(const [day,key] of page.data.sessions){
        if(!series.has(key)||day<range.from||day>=range.toExclusive||series.get(key).has(day))
          throw Error("分頁的標的或交易日重複、超出查詢範圍。");
        dates.add(day);
        series.get(key).set(day,null);
      }
      for(const {symbol,row} of page.data.bars){
        const values=series.get(symbol),day=row[0],price=row[4];
        if(values?.get(day)!==null||!Number.isFinite(price)||price<=0)throw Error("還原收盤價或交易日無法核對。");
        values.set(day,price);
      }
      page.warnings.forEach(w=>warnings.add(w));
      cursor=meta.nextCursor;
      if(cursor&&seen.has(cursor))throw Error("比較分頁重複，請重讀快照。");
      seen.add(cursor);
    }while(cursor);
    const days=[...dates].sort();
    return {days,sources,series:Object.fromEntries(symbols.map(key=>[key,days.map(day=>series.get(key).get(day)??null)])),
      warnings:[...warnings],pageMs};
  }

  function read(body,rev,signal,cache,post=request){
    const environment=document.querySelector('meta[name="quantpilot-environment"]').content;
    return cache.read({environment,body},signal,s=>pages(body,rev,s,post));
  }

  function project(body,batch){
    const {days,sources,series,warnings}=batch;
    const shared=days.map((_,i)=>body.symbols.every(k=>Number.isFinite(series[k][i])));
    const first=shared.indexOf(true),last=shared.lastIndexOf(true),count=shared.filter(Boolean).length;
    const lines=body.symbols.map((key,i)=>{
      const prices=series[key],base=prices[first],valid=prices.filter(Number.isFinite).length;
      const points=prices.map((v,j)=>shared[j]?v/base*100:null);
      const missing=new Set(days.filter((_,j)=>!Number.isFinite(prices[j])));
      return {key,stamp:body.versions[key],source:sources[key],colour:colours[i],valid,points,missing,
        change:count>1?points[last]-100:null};
    });
    return {lines,days,count,first,last,warnings};
  }

  function graph({lines,days,first,last},target){
    const svg=(tag,attrs={})=>{
      const node=document.createElementNS("http://www.w3.org/2000/svg",tag);
      for(const [key,value] of Object.entries(attrs))node.setAttribute(key,value);
      return node;
    };
    const root=svg("svg",{viewBox:"0 0 920 270",role:"img","aria-label":"共同交易日還原收盤走勢，首日為 100"});
    let low=100,high=100;
    for(const line of lines)for(const v of line.points)if(v!==null){low=Math.min(low,v);high=Math.max(high,v);}
    if(low===high){low--;high++;}
    const x=i=>70+830*(i-first)/(last-first),y=v=>230-210*(v-low)/(high-low);
    const label=(a,b,text,anchor)=>{
      const n=svg("text",{x:a,y:b,"text-anchor":anchor,fill:"currentColor","font-size":13});
      n.textContent=text;root.append(n);
    };
    if(low<100&&high>100)root.append(svg("line",{x1:70,x2:900,y1:y(100),y2:y(100),
      stroke:"currentColor",opacity:.5,"stroke-dasharray":"5 5"}));
    for(const v of [low,(low+high)/2,high]){
      root.append(svg("line",{x1:70,x2:900,y1:y(v),y2:y(v),stroke:"currentColor",opacity:.15}));
      label(62,y(v)+4,v.toFixed(2),"end");
    }
    label(70,258,days[first],"start");label(900,258,days[last],"end");
    const traces=lines.map(({points,colour},index)=>{
      const g=svg("g",{stroke:colour,fill:colour,"stroke-width":index?1.8:3});
      let path="";
      for(let i=first;i<=last;i++){
        const v=points[i];
        if(v===null)continue;
        path+=(points[i-1]==null?"M":"L")+x(i)+" "+y(v);
        if(points[i-1]==null&&points[i+1]==null)g.append(svg("circle",{cx:x(i),cy:y(v),r:2}));
      }
      g.append(svg("path",{d:path,fill:"none"}));root.append(g);
      return g;
    });
    const ruler=svg("line",{y1:12,y2:235,stroke:"currentColor","stroke-dasharray":"4 4"});
    root.append(ruler);
    const slider=element("input"),readout=element("output");
    slider.type="range";slider.min=first;slider.max=last;slider.value=last;
    slider.setAttribute("aria-label","比較日期，左右鍵逐日查值");
    function inspect(i){
      slider.value=i;ruler.setAttribute("x1",x(i));ruler.setAttribute("x2",x(i));
      readout.textContent=days[i]+"　"+(lines[0].points[i]===null?"非共同交易日，未補值":
        lines.map(r=>r.key+" "+r.points[i].toFixed(2)).join("　"));
      slider.setAttribute("aria-valuetext",readout.textContent);
    }
    root.onpointermove=e=>{
      const p=new DOMPoint(e.clientX,e.clientY).matrixTransform(root.getScreenCTM().inverse());
      inspect(Math.max(first,Math.min(last,Math.round(first+(p.x-70)*(last-first)/830))));
    };
    slider.oninput=()=>inspect(Number(slider.value));
    inspect(last);target.append(root,slider,readout);
    return index=>traces.forEach((n,i)=>n.setAttribute("opacity",index==null||i===index?1:.13));
  }

  function paint(target,model){
    const {lines,count,days,first,last,warnings}=model;
    target.replaceChildren();
    const interval=count?days[first]+" 至 "+days[last]:"無共同交易日";
    target.append(element("strong",interval+" · 共同 "+count+" / "+days.length+" 日 · 排除 "+(days.length-count)+" 日"));
    if(warnings.includes("UNKNOWN_CALENDAR"))target.append(element("p","部分年度休市日未核對，分母僅含已知交易日與快照日期。","quality-warn"));
    let focus;
    if(count>1)focus=graph(model,target);
    else target.append(element("p","共同觀測不足兩日，無法比較漲跌。請放寬區間、移除缺資料標的或到資料管理中心補件。","quality-warn"));
    const table=element("table"),head=table.createTHead().insertRow(),tbody=table.createTBody();
    for(const name of ["標的","有效日","缺日","共同期漲跌","來源與快照日","版本"])head.append(element("th",name));
    lines.forEach(({key,valid,source,stamp,change,colour},i)=>{
      const row=tbody.insertRow(),name=element("span",key+(i?"":" · 主標的"));
      name.style.borderLeft="5px solid "+colour;name.style.paddingLeft="7px";
      row.insertCell().append(name);
      for(const value of [valid,days.length-valid,change===null?"N/A":change.toFixed(2)+"%",
        source.source+" · "+source.date,stamp])row.insertCell().textContent=value;
      if(focus){
        row.tabIndex=0;
        row.onfocus=row.onpointerenter=()=>focus(i);
        row.onblur=row.onpointerleave=()=>focus(null);
      }
    });
    const wrap=element("div",undefined,"cmp-scroll");wrap.append(table);target.append(wrap);
    if(count<days.length){
      const missing=element("details");
      missing.append(element("summary","查看排除日期與缺資料標的"));
      missing.ontoggle=()=>{
        if(!missing.open||missing.childElementCount>1)return;
        const list=element("div",undefined,"cmp-scroll");
        days.forEach((day,i)=>{
          if(lines[0].points[i]===null)list.append(element("p",day+"　"+lines.filter(l=>l.missing.has(day)).map(l=>l.key).join("、")));
        });
        missing.append(list);
      };
      target.append(missing);
    }
  }

  function mount(key,items,cache,saved){
    const candidates=items.filter(i=>i.key.slice(0,2)===key.slice(0,2)&&["股票","ETF"].includes(i.latest.type));
    const main=candidates.find(i=>i.key===key);
    if(!main)return;
    const panel=el("panel"),list=el("list"),status=el("status"),result=el("result"),search=el("search");
    let from,to,timer,controller,generation=0,closed=false;
    panel.hidden=false;
    search.value="";
    const checks=[main,...candidates.filter(i=>i!==main)].map(item=>{
      const label=element("label"),box=element("input");
      box.type="checkbox";box.value=item.key;box.disabled=item===main;
      box.checked=box.disabled||!!saved?.keys.includes(item.key);
      label.append(box,document.createTextNode(symbolName(item)));
      return {box,item,label};
    });
    list.replaceChildren(...checks.map(r=>r.label));
    search.oninput=()=>{
      for(const {label,item} of checks)label.hidden=item!==main&&!label.textContent.toLowerCase().includes(search.value.toLowerCase().trim());
    };
    function cancel(){
      clearTimeout(timer);controller?.abort();generation++;
      result.replaceChildren();status.textContent="";el("cancel").disabled=true;
    }
    function run(delay=160){
      cancel();
      const selected=checks.filter(r=>r.box.checked).map(r=>r.item);
      el("count").textContent="已選 "+selected.length+" / 20 檔";
      for(const {box,item} of checks)box.disabled=item===main||(!box.checked&&selected.length>=20);
      el("run").disabled=selected.length<2;
      if(!panel.open||closed)return;
      if(selected.length<2){
        status.textContent=checks.length<2?"尚無其他同市場股票或 ETF 快照。":"請勾選至少一檔同市場標的。";
        return;
      }
      const rev=generation;
      status.textContent="正在讀取本機快照…";el("cancel").disabled=false;
      timer=setTimeout(async()=>{
        controller=new AbortController();
        try{
          const body=plan(selected,from,to),batch=await read(body,rev,controller.signal,cache);
          if(rev!==generation||closed)return;
          paint(result,project(body,batch));
          status.textContent="已核對 "+selected.length+" 檔 · "+batch.pageMs.length+" 頁 · 表格聚焦可突顯單一走勢";
        }catch(error){
          if(rev===generation&&!closed){result.replaceChildren();status.textContent="無法比較 · "+error.message;}
        }finally{if(rev===generation)el("cancel").disabled=true;}
      },delay);
    }
    panel.open=!!saved?.open;
    panel.ontoggle=()=>run();
    list.onchange=()=>run();
    el("clear").onclick=()=>{for(const r of checks)r.box.checked=r.item===main;run();};
    el("run").onclick=()=>run(0);
    el("cancel").onclick=()=>{cancel();status.textContent="已取消比較。";};
    return {selection:()=>({open:panel.open,keys:checks.filter(r=>r.box.checked).map(r=>r.item.key)}),sync(a,b){
      if(from===a&&to===b)return;
      from=a;to=b;
      el("note").textContent=key+" · "+a+" 至 "+b+" · 依操作群組區間，僅比較各檔均有還原收盤價的日期。首個共同日各設為 100，缺日斷線，不補零。";
      run();
    },destroy(){
      closed=true;cancel();panel.ontoggle=search.oninput=list.onchange=null;
      for(const k of ["clear","run","cancel"])el(k).onclick=null;
      list.replaceChildren();panel.open=false;panel.hidden=true;
      el("note").textContent=el("count").textContent=search.value="";
    }};
  }
  return {mount,plan,pages,read,project,paint};
})();
