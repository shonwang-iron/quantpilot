"use strict";

const dashboardPage=(()=>{
  const field=k=>$("db-"+k);
  const fmt=v=>typeof v==="number"?v.toLocaleString("zh-TW",{maximumFractionDigits:4}):v??"—";
  const detail=(d,row)=>row.map((v,i)=>v===""?"":i?d.headers[i]+" "+fmt(v):v).filter(Boolean).join(" · ");
  const label=i=>(i===19?"＋":String.fromCodePoint(0x245f+i))+" "+chartData.titles[i];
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
    const {svg,add,text}=canvasFor(d,300),rows=d.rows;
    const values=rows.flatMap(r=>r.slice(1,d.count+1)).filter(Number.isFinite);
    const low=Math.min(0,...values),high=Math.max(0,...values),gap=(high-low||1)*.05;
    const x=i=>rows.length===1?425:75+705*i/(rows.length-1);
    const y=v=>252-220*(v-low+gap)/(high-low+2*gap);
    for(let j=0;j<=4;j++){
      const v=low-gap+(high-low+2*gap)*j/4;
      add("path",{d:"M75 "+y(v)+"H780",stroke:"var(--line)"});
      text(68,y(v)+4,num(v),"end");
    }
    add("path",{d:"M75 "+y(0)+"H780",stroke:"currentColor",opacity:.4});
    text(75,282,rows[0][0]);
    if(rows.length>1)text(780,282,rows.at(-1)[0],"end");
    const fan=d.kind==="fan",forecast=d.kind==="forecast";
    if(fan){
      const points=k=>rows.map((r,i)=>x(i)+","+y(r[k]));
      for(const k of [1,2])add("polygon",{points:[...points(k),...points(6-k).reverse()].join(" "),
        fill:"var(--forecast)",opacity:k===1?.14:.3});
    }
    for(const k of fan?[3]:Array.from({length:d.count},(_,i)=>i+1)){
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
          fill:band?"var(--forecast)":b<0?"var(--red)":"var(--accent)"});
      }
      text(790,y+4,band?num(a)+" ～ "+num(b):rank?fmt(b):"未排名","end");
      const hit=add("rect",{x:0,y:y-21,width:800,height:43,fill:"transparent","data-row":i});
      svgNode(hit,"title",{},detail(d,r));
    });
    return svg;
  }

  function plot(d,lo){
    if(d.kind==="heat")return validationUI.heat(d.headers,d.rows);
    if(d.kind==="hist")return validationUI.bars(d.rows.map(r=>r[1]));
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

  function inspect(d,node,container){
    if(["heat","hist"].includes(d.kind))return;
    const range=element("input"),value=element("div",undefined,"db-value");
    range.type="range";range.min=0;range.max=d.rows.length-1;
    range.setAttribute("aria-label","逐筆查看"+d.title);
    const ledger=d.kind==="ledger",n=d.rows.length;
    const cursor=d.timed?svgNode(node,"path",{stroke:"currentColor","stroke-dasharray":"2 4","pointer-events":"none"}):null;
    function focus(i){
      range.value=i;value.textContent=detail(d,d.rows[i]);
      if(cursor){
        const x=ledger?63+719*(i+.5)/n:n===1?425:75+705*i/(n-1);
        cursor.setAttribute("d","M"+x+" 26V253");
      }
    }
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
    focus(d.timed?n-1:0);
    container.append(range,value);
  }

  function exportFile(d,article,type){
    let content,mime;
    if(type==="html"){
      const clone=article.cloneNode(true);
      clone.querySelectorAll("details").forEach(el=>el.open=true);
      clone.querySelectorAll("input,.db-value").forEach(el=>el.remove());
      const css=":root{--line:#ccd6df;--accent:#087871;--risk:#b45b13;--red:#a53333;--forecast:#8058cb}body{max-width:1000px;margin:auto;padding:20px;font:16px/1.6 system-ui;color:#172d43;overflow-wrap:anywhere}svg{width:100%;fill:currentColor}table{border-collapse:collapse}td,th{border:1px solid #ccd6df;padding:6px}dt{font-weight:bold}.bt-bin{display:grid;grid-template-columns:170px 1fr 70px}.model-table{overflow:auto}";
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
    function show(lo,hi){
      const rows=data.rows.slice(lo,hi+1);
      if(data.rebase)for(let i=0;i<rows.length;i++){
        rows[i]=[...rows[i]];rows[i][1]=100*(rows[i][3]/rows[0][3]-1);
      }
      const count=rows.length+(data.id===19?" 種模型":data.id===18?" 種策略":" 筆");
      const d={...data,rows,range:(data.timed?rows[0][0]+" ～ "+rows.at(-1)[0]+" · ":"")+count};
      if(data.marker!=null)d.marker=data.marker>=lo&&data.marker<=hi?data.marker-lo:-1;
      if(d.rebase&&!rows.some(r=>Number.isFinite(r[2])))d.warning="選取區間沒有可比指標，請擴大範圍。";
      if(d.kind==="rank"&&!rows.some(r=>r[2]!=null))d.warning=[d.warning,"目前無可排名項目，請查看未排名原因。"].filter(Boolean).join(" ");
      const source=d.key+" · "+d.source+(d.run?" · 執行 ID "+d.run:"")+(d.version?" · 版本 "+d.version:"");
      const frame=element("div",undefined,"db-frame"),node=plot(d,lo);
      frame.append(node);
      body.replaceChildren(element("h2",label(d.id)),element("p",d.scope,"db-scope"),
        element("p",d.range+" · "+d.legend,"muted"));
      if(d.warning)body.append(element("p",d.warning,"quality-warn"));
      body.append(frame);
      inspect(d,node,body);
      if(d.kind==="rank"||d.kind==="bands")body.append(modelTable(d.headers,rows.map(r=>r.map(fmt))));
      if(d.kind==="heat")body.append(element("small","青綠為正、紅色為負。破折號表示無資料。"));
      body.append(element("p","資料期 "+d.asof+" · "+source,"db-source"));
      const primary=d.primary||1;
      const trend=d.timed?chartObservation(rows.map(r=>({date:r[0],value:r[primary]}))):{};
      const latest=d.kind==="rank"?rows.filter(r=>r[2]===1).map(r=>r[0]+" · "+d.headers[1]+" "+fmt(r[1])).join("、")||"無有效名次":
        d.timed?detail(d,rows.at(-1)):null;
      const brief=chartBrief(body,d.title,{...trend,latest,scope:d.scope+" · "+d.range+" · "+d.legend,asof:d.asof,source,limit:d.limit});
      d.description=Object.fromEntries([...brief.querySelectorAll("dt")].map(t=>[t.textContent,t.nextSibling.textContent]));
      d.limit=d.description["分析限制"];
      if(!["rank","bands","heat"].includes(d.kind)){
        const table=element("details");
        table.append(element("summary","查看圖表資料 · "+rows.length+" 筆"),modelTable(d.headers,rows.map(r=>r.map(fmt))));
        body.append(table);
      }
      downloads.replaceChildren(...["csv","json","html"].map(t=>button("匯出 "+t.toUpperCase(),()=>exportFile(d,body,t))));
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
    field("result").replaceChildren(tools,body,downloads);
  }

  const state={},cache=new Map();
  let id=1,sequence=0;
  async function load(){
    const token=++sequence,item=researchContext.current();
    const controls=field("options"),result=field("result");
    const category=chartData.categories[id];
    controls.replaceChildren();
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
      setOptions(control,options,state[key]??fallback);
      state[key]=control.value;
      control.onchange=()=>{
        state[key]=control.value;
        if(key==="run")researchContext.select(item,{run:control.value,version:""});
        if(key==="basis"||key==="study")researchContext.select(item,{[key]:control.value});
        if(key==="kind"||key==="window")delete state.event;load();};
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
      const data=await chartData.get(id,item,pick,read,researchContext.value);
      if(token!==sequence||pageKey()!=="dashboard"||researchContext.current()!==item)return;
      if(category==="backtest"){
        researchContext.select(item,{run:data.run||"",version:data.run?data.version:""});
        destination(data.run?"backtest":"overview");
      }
      present(data);
    }catch(e){
      if(token!==sequence)return;
      if(id===1&&!state.run)destination("overview");
      result.replaceChildren(element("h2",label(id)),element("p",e.message,"quality-warn"));
    }
  }

  return function(){
    const items=latestItems().filter(r=>["股票","ETF"].includes(r.latest.type));
    const key=field("key"),list=field("list"),mobile=field("chart");
    const context=researchContext.value;
    setOptions(key,items.map(i=>[i.key,symbolName(i)]),context.key);
    Object.assign(state,{run:context.run||undefined,study:context.study||"",basis:context.basis||"adjusted"});
    delete state.event;
    key.onchange=()=>{
      researchContext.choose(key.value);
      for(const k of Object.keys(state))delete state[k];
      cache.clear();load();
    };

    const options=chartData.titles.slice(1).map((_,i)=>[String(i+1),label(i+1)]);
    setOptions(mobile,options,String(id));
    mobile.onchange=()=>{id=+mobile.value;load();};
    list.replaceChildren();
    for(const [k,title] of options){
      const group={1:"行情與回測",8:"事件與產業",11:"預測與情境",15:"驗證與風險",18:"同條件排名"}[k];
      if(group)list.append(element("strong",group));
      const b=button(title,()=>{mobile.value=k;mobile.onchange();},"quiet");
      b.dataset.id=k;list.append(b);
    }
    cache.clear();return load();
  };
})();
