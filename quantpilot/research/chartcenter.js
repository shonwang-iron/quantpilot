"use strict";

const chartReader=(()=>{
  const fmt=v=>typeof v==="number"?v.toLocaleString("zh-TW",{maximumFractionDigits:4}):v??"—";
  const signed=(d,i)=>i>0&&(d.kind==="heat"||d.headers[i]==="MACD 柱"||
    [3,5,7,10,14].includes(d.id)||[8,9,11,13].includes(d.id)&&i<=2||
    d.id===12&&i===1||d.id===18&&[1,3].includes(i));
  const display=(d,v,i)=>i===0?String(v):(signed(d,i)&&v>0?"+":"")+fmt(v);
  const detail=(d,row)=>row.map((v,i)=>v===""?"":i?d.headers[i]+" "+display(d,v,i):v).filter(Boolean).join(" · ");
  const label=i=>String.fromCodePoint(0x245f+i)+" "+chartData.titles[i];
  const svgNode=(parent,tag,attrs,text)=>{
    const n=document.createElementNS("http://www.w3.org/2000/svg",tag);
    for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);
    if(text!=null)n.textContent=text;
    parent?.append(n);
    return n;
  };
  function canvasFor(d,h){
    const svg=svgNode(null,"svg",{viewBox:"0 0 800 "+h,role:"img","aria-label":d.title});
    const add=(tag,a,t)=>svgNode(svg,tag,a,t);
    const text=(x,y,t,anchor="start")=>add("text",{x,y,fill:"currentColor","text-anchor":anchor,"font-size":15},t);
    return {svg,add,text};
  }

  function timeline(d){
    const {svg,add,text}=canvasFor(d,d.rebase?400:300),rows=d.rows;
    const x=i=>rows.length===1?425:75+705*i/(rows.length-1);
    function scale(column,top,bottom){
      const values=rows.flatMap(r=>column?[r[column]]:r.slice(1,d.count+1)).filter(Number.isFinite);
      const low=Math.min(0,...values),high=Math.max(0,...values),gap=(high-low||1)*.05;
      const y=v=>bottom-(bottom-top)*(v-low+gap)/(high-low+2*gap);
      if(column){
        text(75,top-10,d.headers[column]+(values.length?"":" · 無觀測")).dataset.scale=column;
        if(!values.length)return y;
      }
      const ticks=column?2:4;
      for(let j=0;j<=ticks;j++){
        const v=low-gap+(high-low+2*gap)*j/ticks;
        add("path",{d:"M75 "+y(v)+"H780",stroke:"var(--line)"});
        text(68,y(v)+4,(v>0?"+":"")+num(v),"end");
      }
      add("path",{d:"M75 "+y(0)+"H780",stroke:"currentColor",opacity:.4});
      return y;
    }
    const scales=d.rebase?[scale(1,32,172),scale(2,215,355)]:[scale(0,32,252)];
    const bottom=d.rebase?387:282;
    text(75,bottom,rows[0][0]);
    if(rows.length>1)text(780,bottom,rows.at(-1)[0],"end");
    const fan=d.kind==="fan",forecast=d.kind==="forecast";
    if(fan){
      const points=k=>rows.map((r,i)=>x(i)+","+scales[0](r[k]));
      for(const k of [1,2])add("polygon",{points:[...points(k),...points(6-k).reverse()].join(" "),
        fill:"var(--forecast)",opacity:k===1?.14:.3});
    }
    for(const k of fan?[3]:Array.from({length:d.count},(_,i)=>i+1)){
      const y=scales[d.rebase?k-1:0];
      const color=fan||forecast&&k===1?"var(--forecast)":k===2&&!forecast?"var(--risk)":"var(--accent)";
      let path="",live=false;
      rows.forEach((r,i)=>{
        if(!Number.isFinite(r[k])){live=false;return;}
        path+=(live?"L":"M")+x(i)+" "+y(r[k]);
        if(rows.length<25||!live&&!Number.isFinite(rows[i+1]?.[k]))add("circle",{cx:x(i),cy:y(r[k]),r:3,fill:color});
        live=true;
      });
      if(path)add("path",{d:path,stroke:color,fill:"none","stroke-width":2.5,"stroke-dasharray":forecast&&k===1?"6 4":"none"});
    }
    const ix=d.marker;
    if(ix>=0&&ix<rows.length){
      add("path",{d:"M"+x(ix)+" 25V252",stroke:"var(--red)","stroke-dasharray":"5 3"});
      text(x(ix),19,d.mark,x(ix)>640?"end":"start");
    }
    return svg;
  }

  function bars(d){
    const band=d.kind==="bands",rows=d.rows;
    const {svg,add,text}=canvasFor(d,rows.length*48+40);
    const vals=rows.flatMap(r=>band?r.slice(1,3):[r[1]]).filter(Number.isFinite);
    const min=Math.min(...vals,0),max=Math.max(...vals,0);
    const x=v=>270+380*(v-min)/(max-min||1);
    add("path",{d:"M"+x(0)+" 5v"+rows.length*48,stroke:"currentColor",opacity:.45});
    text(x(0),rows.length*48+25,"0","middle");
    rows.forEach((r,i)=>{
      const y=29+i*48,rank=r[2],a=band?r[1]:0,b=band?r[2]:r[1];
      const title=(band?"":(rank?"#"+rank:"—")+"  ")+r[0];
      text(5,y+4,title.length>19?title.slice(0,18)+"…":title);
      if(Number.isFinite(b)&&(band||rank!=null)){
        add("rect",{x:x(Math.min(a,b)),y:y-11,width:Math.max(1,Math.abs(x(a)-x(b))),height:22,rx:4,
          fill:band?"var(--forecast)":d.id===19?"var(--accent)":{red:"var(--red)",green:"var(--accent)",neutral:"currentColor"}[validationUI.direction(d.key,b)]});
      }
      text(790,y+4,band?display(d,a,1)+" ～ "+display(d,b,2):rank?display(d,b,1):"未排名","end");
      const hit=add("rect",{x:0,y:y-21,width:800,height:43,fill:"transparent","data-row":i});
      svgNode(hit,"title",{},detail(d,r));
    });
    return svg;
  }

  function plot(d,lo){
    if(d.kind==="heat")return validationUI.heat(d.headers,d.rows,d.key);
    if(d.kind==="hist")return validationUI.bars(d.rows.map(r=>r[1]),d.key);
    if(d.kind==="ledger")return d.draw(lo,lo+d.rows.length-1);
    if(d.kind==="bands"||d.kind==="rank")return bars(d);
    if(d.kind==="radar"){
      const root=element("div"),axes=Object.fromEntries(d.rows.map(r=>[r[0],{score:r[1]}]));
      ratingRadar(root,axes,Object.fromEntries(d.rows.map(r=>[r[0],r[0]])),d.title);
      const svg=root.querySelector("svg");
      [...svg.querySelectorAll("text")].forEach((t,i)=>{
        t.dataset.row=i;
        svgNode(t,"title",{},detail(d,d.rows[i]));
      });
      return svg;
    }
    return timeline(d);
  }

  function inspect(d,node,table,container){
    const range=element("input",undefined,"db-inspect"),value=element("div",undefined,"db-value");
    range.type="range";range.min=0;range.max=d.rows.length-1;
    range.setAttribute("aria-label","逐筆查看"+d.title);
    const slider=element("label","逐筆讀值 · ← →","db-slide");
    slider.append(range);
    const ledger=d.kind==="ledger",n=d.rows.length;
    const cursor=d.timed&&d.kind!=="hist"?svgNode(node,"path",{
      class:"db-cursor",stroke:"currentColor","stroke-dasharray":"3 4","pointer-events":"none"
    }):null;
    const records=[...table.querySelectorAll("tr")].slice(1);
    const marks=node.querySelectorAll(d.kind==="hist"?".bt-bin":"[data-row]");
    let index=-1;
    function focus(i){
      if(i===index||!records[i])return;
      records[index]?.removeAttribute("aria-current");
      marks[node.bins?.[index]??index]?.removeAttribute("aria-current");
      index=i;
      const tr=records[i];
      tr.setAttribute("aria-current","true");
      marks[node.bins?.[i]??i]?.setAttribute("aria-current","true");
      const y=tr.offsetTop,h=table.querySelector("tr").offsetHeight;
      if(y<table.scrollTop+h||y+tr.offsetHeight>table.scrollTop+table.clientHeight)
        table.scrollTop=Math.max(0,y-table.clientHeight/2);
      range.value=i;value.textContent=detail(d,d.rows[i]);
      range.setAttribute("aria-valuetext",value.textContent);
      if(cursor){
        const x=ledger?63+719*(i+.5)/n:n===1?425:75+705*i/(n-1);
        cursor.setAttribute("d","M"+x+" 26V"+(d.rebase?355:253));
      }
    }
    table.onclick=e=>{
      const row=e.target.closest("tr");
      if(row?.rowIndex)focus(row.rowIndex-1);
    };
    node.onpointermove=node.onclick=e=>{
      if(!cursor){
        const i=e.target.closest("[data-row]")?.dataset.row;
        if(i!=null)focus(+i);
        return;
      }
      const x=new DOMPoint(e.clientX,e.clientY).matrixTransform(node.getScreenCTM().inverse()).x;
      const pos=ledger?Math.floor((x-63)/719*n):Math.round((x-75)/705*(n-1));
      focus(Math.max(0,Math.min(n-1,pos)));
    };
    range.oninput=()=>focus(+range.value);
    container.append(slider,value);
    focus(d.timed?n-1:0);
  }

  function draw(body,d,lo=0){
    const {rows}=d;
    body.classList.add("db-reader");
    const frame=element("div",undefined,"db-frame"),node=plot(d,lo);
    frame.append(node);
    const pair=element("div",undefined,"db-pair");
    const table=modelTable(d.headers,rows.map(row=>row.map((v,i)=>display(d,v,i))));
    table.classList.add("db-data");
    table.tabIndex=0;table.setAttribute("aria-label",d.title+" 資料表");
    table.querySelectorAll("tr").forEach((tr,j)=>{
      if(j)rows[j-1].forEach((v,i)=>{
        if(signed(d,i)&&Number.isFinite(v))tr.cells[i].dataset.color=validationUI.direction(d.key,v);
      });
    });
    pair.append(frame,table);body.append(pair);
    inspect(d,node,table,body);
  }

  function event(root,doc,id,series){
    const title=chartData.titles[id],box=element("div");
    const d=chartData.slice({...series,id,title,key:doc.key});
    box.append(element("h3",title),element("small",d.range+" · "+d.legend+" · "+validationUI.marketLegend(doc.key)));
    root.append(box);
    draw(box,d);
    chartBrief(box,title,{...chartObservation(d.rows.map(r=>({date:r[0],value:r[1]}))),
      latest:detail(d,d.rows.at(-1)),scope:d.range+" · "+d.legend,source:doc.key+" · "+doc.market+" · "+doc.stamp,
      asof:doc.end,limit:d.limit});
  }
  return {draw,event,detail,display,label,signed};
})();

const dashboardPage=(()=>{
  const field=k=>$("db-"+k);
  const {detail,display,label,signed}=chartReader;

  function exportFile(d,article,type){
    let content,mime;
    if(type==="html"){
      const clone=article.cloneNode(true);
      clone.querySelectorAll("details").forEach(el=>el.open=true);
      clone.querySelectorAll(".db-slide,.db-value,.db-cursor").forEach(el=>el.remove());
      const css=":root{--line:#ccd6df;--accent:#087871;--risk:#b45b13;--red:#a53333;--forecast:#8058cb}body{max-width:1000px;margin:auto;padding:20px;font:16px/1.6 system-ui;color:#172d43;overflow-wrap:anywhere}svg{width:100%;fill:currentColor}table{border-collapse:collapse}td,th{border:1px solid #ccd6df;padding:6px}dt{font-weight:bold}.bt-bin{display:grid;grid-template-columns:170px 1fr 70px}.model-table{overflow:auto}td[data-color=red]{color:var(--red)}td[data-color=green]{color:var(--accent)}";
      content='<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><title>QuantPilot · '+d.title+'</title><style>'+css+'</style><body>'+clone.outerHTML+'</body></html>';
      mime="text/html";
    }else if(type==="json"){
      content=JSON.stringify(d,null,2);mime="application/json";
    }else{
      const quote=v=>{
        let t=String(v??"");
        if(typeof v==="string"&&/^\s*[=+@-]/.test(t))t="'"+t;
        return '"'+t.replaceAll('"','""')+'"';
      };
      const meta={"標的":d.key,"圖表":d.title,"顯示範圍":d.range,"資料期":d.asof,"來源":d.source,"執行 ID":d.run,
        "版本":d.version,"口徑":d.scope,"圖例":d.legend,"限制":d.limit,"警示":d.warning};
      content="\ufeff"+[[...d.headers,...Object.keys(meta)],...d.rows.map(r=>[...r,...Object.values(meta)])]
        .map(row=>row.map(quote).join(",")).join("\r\n");
      mime="text/csv";
    }
    const a=element("a");
    a.href=URL.createObjectURL(new Blob([content],{type:mime+";charset=utf-8"}));
    a.download=d.key+"-"+d.title+"-"+(d.run||d.version||d.asof).slice(0,10).replace(/[^a-z0-9]/gi,"")+"."+type;
    a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000);
  }

  function present(data){
    const tools=element("div",undefined,"row db-tools"),downloads=element("div",undefined,"row");
    const body=element("article"),n=data.rows.length;
    const start=element("select"),end=element("select");
    start.id="db-start";end.id="db-end";
    body.dataset.chart=data.id;
    field("result").replaceChildren(tools,body,downloads);
    function show(lo,hi){
      const d=chartData.slice(data,lo,hi),rows=d.rows;
      if(d.id===1||d.headers.some((_,i)=>signed(d,i)))d.legend+=" · "+validationUI.marketLegend(d.key);
      if(d.kind==="hist")d.legend+=" · 跨零區間灰色";
      const source=d.key+" · "+d.source+(d.run?" · 執行 ID "+d.run:"")+(d.version?" · 版本 "+d.version:"");

      body.replaceChildren(element("h2",label(d.id)),element("p",d.scope,"db-scope"),
        element("p",d.range+" · "+d.legend,"muted"));
      if(d.warning)body.append(element("p",d.warning,"quality-warn"));
      chartReader.draw(body,d,lo);
      body.append(element("p","資料期 "+d.asof+" · "+source,"db-source"));
      const primary=d.primary||1;
      const trend=d.timed?chartObservation(rows.map(r=>({date:r[0],value:r[primary]}))):{};
      const latest=d.kind==="rank"?rows.filter(r=>r[2]===1).map(r=>r[0]+" · "+d.headers[1]+" "+display(d,r[1],1)).join("、")||"無有效名次":
        d.timed?detail(d,rows.at(-1)):null;
      body.querySelector("h2").readingFact=[d.key,d.scope,d.range,latest,d.source,d.asof].filter(Boolean).join(" · ");
      const brief=chartBrief(body,d.title,{...trend,latest,scope:d.scope+" · "+d.range+" · "+d.legend,asof:d.asof,source,limit:d.limit});
      d.description=Object.fromEntries([...brief.querySelectorAll("dt")].map(t=>[t.textContent,t.nextSibling.textContent]));
      d.limit=d.description["分析限制"];
      const note=body.querySelector(".chart-takeaway")||element("p","","chart-takeaway");
      const observation=trend.change?d.headers[primary]+" · "+trend.change:latest||d.description["分析目的"];
      note.textContent=observation+"。"+d.description["潛在風險"]+"。";
      brief.before(note);
      downloads.replaceChildren(...["csv","json","html"].map(t=>{
        const b=button("匯出 "+t.toUpperCase(),()=>exportFile(d,body,t));
        b.dataset.export=t;return b;
      }));
      start.value=lo;end.value=hi;
    }
    if(data.timed&&n>1){
      const options=data.rows.map((r,i)=>[String(i),r[0]]);
      for(const [name,control] of [["起點",start],["終點",end]]){
        const wrap=element("label",name);
        setOptions(control,options,"0");wrap.append(control);tools.append(wrap);
        control.onchange=()=>show(Math.min(+start.value,+end.value),Math.max(+start.value,+end.value));
      }
      for(const k of [30,90,250])if(k<n)tools.append(button("近 "+k+" 筆",()=>show(n-k,n-1)));
      tools.append(button("全部",()=>show(0,n-1)));
    }
    show(0,n-1);
  }

  const state={},cache=new Map();
  let id=1,sequence=0;
  async function load(){
    const token=++sequence,item=researchContext.current();
    const controls=field("options"),result=field("result");
    const category=chartData.categories[id];
    controls.replaceChildren();
    result.setAttribute("aria-busy","true");
    function destination(page){
      field("link").href=researchContext.href(page);
      field("link").textContent="前往"+pages[page]+" ↗";
    }
    destination(item?category:"overview");
    field("list").querySelectorAll("button").forEach(b=>b.setAttribute("aria-pressed",+b.dataset.id===id));
    result.replaceChildren(element("p","正在讀取本機資料…","muted"));
    function pick(key,title,options,fallback){
      if(token!==sequence)throw Error("已切換");
      const label=element("label",title),control=element("select");
      control.id="db-"+key;
      const wanted=state[key]??fallback;
      if(["proxy","study"].includes(key)&&wanted&&!options.some(([k])=>k===wanted))
        options.unshift([wanted,"已不可用，請重新選擇"]);
      setOptions(control,options,wanted);
      state[key]=control.value;
      control.onchange=()=>{
        if(token!==sequence)return;
        state[key]=control.value;
        if(key==="run"){
          delete state.strategy;
          researchContext.select(item,{run:control.value,version:"",strategy:""});
        }
        if(["study","basis","term","extra","model","strategy","kind","window","threshold","heat","proxy","event"].includes(key))
          researchContext.select(item,{[key]:control.value});
        if(["kind","window","threshold","heat","proxy"].includes(key))delete state.event;
        load();
      };
      label.append(control);controls.append(label);
      return control.value;
    }
    async function read(path,body){
      const key=JSON.stringify([path,body]);
      if(!cache.has(key)){
        if(cache.size>=8)cache.delete(cache.keys().next().value);
        cache.set(key,request(path,body));
      }
      const pending=cache.get(key);
      try{return await pending;}
      catch(e){if(cache.get(key)===pending)cache.delete(key);throw e;}
    }
    try{
      if(!item)throw Error("請先新增股票或 ETF 研究。");
      const proxies=latestItems().filter(i=>["股票","ETF"].includes(i.latest.type)).map(({key,stamp})=>({key,stamp}));
      const data=await chartData.get(id,item,pick,read,{...researchContext.value,proxies});
      if(token!==sequence||pageKey()!=="dashboard"||researchContext.current()!==item)return;
      if(category==="backtest"){
        researchContext.select(item,{run:data.run||"",version:data.run?data.version:"",strategy:data.run?state.strategy:""});
        destination(data.run?"backtest":"overview");
      }else{
        if(data.forecast){
          Object.assign(state,data.forecast);
          researchContext.select(item,{...data.forecast,study:data.run});
        }
        if(data.event)researchContext.select(item,{kind:state.kind,window:state.window,proxy:state.proxy,
          threshold:state.threshold,heat:state.heat,event:state.event});
        destination(category);
      }
      present(data);
    }catch(e){
      if(token!==sequence)return;
      if(id===1&&!state.run)destination("overview");
      result.replaceChildren(element("h2",label(id)),element("p",e.message,"quality-warn"));
      field("advanced").open=true;
    }finally{
      if(token===sequence){
        result.setAttribute("aria-busy","false");
        field("advanced").hidden=field("adjust").hidden=!controls.childElementCount;
      }
    }
  }

  return function(){
    const items=latestItems().filter(r=>["股票","ETF"].includes(r.latest.type));
    const key=field("key"),list=field("list"),selector=field("chart");
    const context=researchContext.value;
    setOptions(key,items.map(i=>[i.key,symbolName(i)]),context.key);
    for(const k of Object.keys(state))delete state[k];
    Object.assign(state,context);
    field("adjust").onclick=()=>{
      field("advanced").open=true;
      field("options").querySelector("select")?.focus();
    };
    key.onchange=()=>{
      researchContext.choose(key.value);
      for(const k of Object.keys(state))delete state[k];
      cache.clear();load();
    };

    const options=chartData.titles.slice(1).map((_,i)=>[String(i+1),label(i+1)]);
    setOptions(selector,options,String(id));
    selector.onchange=()=>{id=+selector.value;load();};
    list.replaceChildren();
    for(const [k,title] of options){
      const group={1:"行情與回測",8:"事件與產業",11:"預測與情境",15:"驗證與風險",18:"同條件排名"}[k];
      if(group)list.append(element("strong",group));
      const b=button(title,()=>{selector.value=k;selector.onchange();field("catalog").open=false;selector.focus();},"quiet");
      b.dataset.id=k;list.append(b);
    }
    cache.clear();return load();
  };
})();
