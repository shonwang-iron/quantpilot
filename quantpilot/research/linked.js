"use strict";

const linkedLab=(()=>{
  const field=name=>$("lk-"+name),cache=chartCore.queries(),modules=new Map();
  const panels={price:"日 K",volume:"成交量",macd:"MACD 柱",rsi:"RSI 14",mood:"7 日情緒",benchmark:"基準收盤"};
  const periods={"1D":"1 日","5D":"5 日","1W":"1 週","1M":"1 個月","3M":"3 個月",
    "6M":"半年","1Y":"一年","3Y":"三年","5Y":"五年",YTD:"今年至今",MAX:"載入全期",custom:"自訂"};
  const fmt=n=>Number.isFinite(n)?n.toLocaleString("zh-TW",{maximumFractionDigits:4}):"N/A";
  const iso=chartCore.iso;
  let generation=0,controller,timer,desk,observer;
  function engine(name){
    const dir=name==="ec"?"echarts":"lightweight-charts";
    const file=name==="ec"?"echarts.min.js":"lightweight-charts.standalone.production.js";
    const credit=field("credit");
    credit.textContent=name==="ec"?"Apache ECharts 5.6.0 © The Apache Software Foundation":
      "TradingView Lightweight Charts™ 5.0.9 Copyright (с) 2025 TradingView, Inc.";
    function link(title,href){
      const a=element("a",title);
      a.href=href;a.target="_blank";a.rel="noopener noreferrer";credit.append(a);
    }
    if(name==="lw")link("TradingView","https://www.tradingview.com/");
    for(const doc of ["LICENSE","NOTICE"])link(doc,"/vendor/"+dir+"/"+doc+".txt");
    if(name==="ec")link("D3 授權","/vendor/echarts/LICENSE-d3.txt");
    if(!modules.has(name)){
      modules.set(name,new Promise((resolve,reject)=>{
        const script=element("script"),info=$("linked").dataset;
        script.src="/vendor/"+dir+"/"+file+"?v="+info.build;
        script.integrity=info[name];
        script.onload=()=>resolve();
        script.onerror=()=>{modules.delete(name);reject(Error("無法載入本機圖表引擎，請重試或返回單圖。"));};
        document.head.append(script);
      }));
    }
    return modules.get(name);
  }

  // Both renderers use a half-slot inset and the exact same exchange-session axis.
  function render(host,name,type,dates,values){
    const css=getComputedStyle(host),color=k=>css.getPropertyValue("--"+k).trim();
    const up=color("rising"),down=color("falling"),blue=color("series");
    const candle=type==="price",line=type.startsWith("rsi")||["benchmark","close","relative","dif","signal"].includes(type);
    const numbers=values.flat().filter(Number.isFinite);
    if(!numbers.length){
      host.append(element("span","N/A · 區間無有效資料","lk-empty"));
      return {destroy:()=>host.replaceChildren()};
    }
    if(name==="ec"){
      const chart=echarts.init(host,null,{renderer:"canvas"});
      chart.setOption({animation:false,grid:{top:5,bottom:5,left:0,right:0},
        xAxis:{type:"category",data:dates,boundaryGap:true,show:false},
        yAxis:{type:"value",scale:candle||line,show:false},
        series:[{silent:true,type:candle?"candlestick":line?"line":"bar",
          data:values.map(v=>candle?(v?[v[0],v[3],v[2],v[1]]:"-"):v),
          showSymbol:dates.length===1,symbolSize:5,barMaxWidth:24,
          lineStyle:{color:blue,width:2},itemStyle:candle?{color:up,color0:down,borderColor:up,borderColor0:down}:
            {color:line?blue:p=>p.value<0?down:blue}}]});
      return {image:()=>chart.renderToCanvas({pixelRatio:2}),destroy:()=>chart.dispose(),x:i=>chart.convertToPixel({xAxisIndex:0},i),
        y:v=>chart.convertToPixel({yAxisIndex:0},v)};
    }
    const lib=LightweightCharts;
    const chart=lib.createChart(host,{width:host.clientWidth,height:host.clientHeight,
      layout:{background:{color:color("card")},attributionLogo:false},
      grid:{vertLines:{visible:false},horzLines:{visible:false}},handleScroll:false,handleScale:false,
      rightPriceScale:{visible:false,scaleMargins:{top:.05,bottom:.05}},
      timeScale:{visible:false,minBarSpacing:.001},kineticScroll:{mouse:false,touch:false}});
    const series=chart.addSeries(candle?lib.CandlestickSeries:line?lib.LineSeries:lib.HistogramSeries,
      {color:blue,lineWidth:2,upColor:up,downColor:down,borderVisible:false,wickUpColor:up,wickDownColor:down,
        lastValueVisible:false,priceLineVisible:false,pointMarkersVisible:dates.length===1});
    let single=dates.length===1;
    function update(dates,values){
      if(single!==(dates.length===1)){
        single=dates.length===1;
        series.applyOptions({pointMarkersVisible:single});
      }
      series.setData(dates.map((time,i)=>{
        const v=values[i];
        if(v==null)return {time};
        if(candle)return {time,open:v[0],high:v[1],low:v[2],close:v[3]};
        // Lightweight Charts joins whitespace by default. Hide the outgoing segment at each gap.
        const gap=line&&i+1<values.length&&values[i+1]==null;
        return {time,value:v,color:gap?"transparent":v<0&&!line?down:blue};
      }));
      chart.timeScale().setVisibleLogicalRange({from:0,to:dates.length-1});
    }
    update(dates,values);
    return {update,image:()=>chart.takeScreenshot(),destroy:()=>chart.remove(),x:i=>chart.timeScale().logicalToCoordinate(i),
      y:v=>series.priceToCoordinate(v)};
  }

  async function fetchRows(body,signal){
    const key=body.symbols[0],rows=[],warnings=new Set();
    let source,cursor;
    do{
      const page=await request("/api/v2/market/query",{...body,cursor},signal);
      signal.throwIfAborted();
      const meta=page.meta.sources[key];
      if(page.rev!==body.rev||page.version[key]!==body.versions[key]||!meta||
          (source&&source.sha256!==meta.sha256)||page.data.bars.some(r=>r.symbol!==key))
        throw Error("回應版本或標的不符，請重讀快照。");
      if(source&&source.projection!==meta.projection)throw Error("研究證據已變動，請重讀快照。");
      source??=meta;
      for(const item of page.data.bars){
        const [day,open,high,low,close,volume]=item.row,ohlc=[open,high,low,close];
        rows.push({day,price:ohlc.every(Number.isFinite)?ohlc:null,close,volume,...item.linked});
      }
      page.warnings.forEach(w=>warnings.add(w));
      cursor=page.meta.nextCursor;
    }while(cursor);
    return {source,rows,warnings:[...warnings]};
  }
  function read(item,range,signal,rev,workspace=true){
    const key=item.key,zone=key.startsWith("TW-")?"Asia/Taipei":"America/New_York";
    const body={symbols:[key],versions:{[key]:item.stamp},range:{...range,exchangeZone:zone},
      interval:"1d",basis:item.latest.type==="指數"?"raw":"adjusted",linked:true,workspace,limit:2000};
    const environment=document.querySelector('meta[name="quantpilot-environment"]').content;
    return cache.read({environment,body},signal,s=>fetchRows({...body,rev},s));
  }
  function widgetCsv(metadata,rows,values,mode){
    const cell=v=>{
      let s=String(v??"");
      if(typeof v==="string"&&/^\s*[=+@-]/.test(s))s="'"+s;
      return '"'+s.replaceAll('"','""')+'"';
    };
    const fields=mode==="price"?["開","高","低","收"]:["數值"];
    const data=[["日期",...fields,...Object.keys(metadata)]];
    rows.forEach(({day},i)=>data.push([day,...(mode==="price"?values[i]??[null,null,null,null]:[values[i]]),
      ...Object.values(metadata)]));
    return new Blob(["\ufeff",data.map(r=>r.map(cell).join(",")).join("\r\n")+"\r\n"],{type:"text/csv;charset=utf-8"});
  }
  function widgetImage(meta,plot,limits,file,failed){
    const canvas=element("canvas"),c=canvas.getContext("2d"),css=getComputedStyle($("linked"));
    canvas.width=Math.max(1200,plot.width);
    const h=Math.min(1600,Math.max(360,Math.round(plot.height*canvas.width/plot.width)));
    canvas.height=h+246;
    c.fillStyle=css.getPropertyValue("--card");c.fillRect(0,0,canvas.width,canvas.height);
    c.fillStyle=css.getPropertyValue("--ink");
    const write=(s,y)=>c.fillText(s,26,y,canvas.width-52);
    c.font="bold 30px sans-serif";write(meta.標的+"   "+meta.圖表+"（"+meta.單位+"）",42);
    c.font="22px sans-serif";write(meta.區間+"   "+meta.時區+"   "+meta.口徑+"   "+meta.觀測狀態,80);
    c.drawImage(plot,24,100,canvas.width-48,h);
    write(limits,h+130);
    write("來源　"+meta.來源+"　快照 "+meta.快照+"　"+meta.快照版本,h+162);
    write("基準　"+meta.比較基準+"　"+meta.行情時效,h+194);
    write("QuantPilot   ·   "+meta.實例+"   ·   "+field("credit").textContent,h+226);
    canvas.toBlob(blob=>{if(blob)transferDesk.save(blob,file);else failed();},"image/png");
  }

  function chart(panel,unit,name,store,apply,context){
    const card=element("article"),title=element("div",undefined,"lk-row"),group=element("select");
    const heading=element("h3");
    setOptions(group,[["A","A 組"],["B","B 組"],[panel,"獨立"]],"A");
    group.onchange=()=>store.send("GROUP_CHANGED",{panel,group:group.value},panel);
    title.append(heading,group);
    const out=element("output"),box=element("div",undefined,"lk-box"),host=element("div",undefined,"lk-canvas");
    const input=element("div",undefined,"lk-input"),line=element("i"),cross=element("em"),brush=element("b");
    const axis=element("small"),limits=element("small");
    input.tabIndex=0;input.setAttribute("role","slider");
    const actions=element("div",undefined,"ws-actions ws-tools"),info=element("details",undefined,"ws-source");
    const summary=element("summary","資料來源"),details=element("div");
    info.append(summary,details);
    line.hidden=cross.hidden=brush.hidden=true;
    input.append(brush,line,cross);box.append(host,input);card.append(title,out,box,axis,limits);
    card.append(actions,info);
    field("grid").append(card);
    let rows=[],plot,drag,index=-1,currentRange,mode,option,values,metadata;
    const full=button("全螢幕",async()=>{
      if(document.fullscreenElement===card){await document.exitFullscreen();return;}
      if(card.classList.contains("ws-expanded")){expand(false);return;}
      try{await card.requestFullscreen();}
      catch{expand(true);}
    },"secondary ws-full");
    function expand(on){
      card.classList.toggle("ws-expanded",on);
      full.textContent=on?"退出全螢幕":"全螢幕";
      full.setAttribute("aria-pressed",on);
      if(on)full.focus();
    }
    card.onfullscreenchange=()=>expand(document.fullscreenElement===card);
    card.onkeydown=e=>{if(e.key==="Escape"&&card.classList.contains("ws-expanded")&&!document.fullscreenElement)expand(false);};
    const error=element("span",undefined,"quality-warn");
    error.setAttribute("role","status");
    function download(ext){
      error.textContent="";
      try{
        const file=context.key+"-"+panel+"-"+option+"-"+currentRange.join("_")+"."+ext;
        if(ext==="csv")transferDesk.save(widgetCsv(metadata,rows,values,mode),file);
        else widgetImage(metadata,plot.image(),limits.textContent,file,()=>{error.textContent="圖片匯出失敗。";});
      }catch{error.textContent="無法匯出，請檢查圖表資料。";}
    }
    const image=button("PNG",()=>download("png"),"secondary ws-png");
    actions.append(full,button("CSV",()=>download("csv"),"secondary ws-csv"),image,error);
    function point(i){
      index=i;
      const row=rows[i]||rows.at(-1),value=values[i<0?rows.length-1:i];
      const label=Array.isArray(value)?value.map((v,i)=>"開高低收"[i]+" "+fmt(v)).join(" · "):fmt(value);
      line.hidden=i<0;
      const price=Array.isArray(value)?value[3]:value;
      const y=i>=0&&Number.isFinite(price)?plot?.y?.(price):null;
      cross.hidden=!Number.isFinite(y);
      if(!cross.hidden)cross.style.top=y+"px";
      if(i>=0)line.style.left=(plot?.x?.(i)??input.clientWidth*(i+.5)/rows.length)+"px";
      out.textContent=row.day+"　"+(mode==="close"?"收盤 ":"")+label;
      input.setAttribute("aria-valuenow",i<0?rows.length-1:i);
      input.setAttribute("aria-valuetext",out.textContent);
    }
    function cancel(){drag=null;brush.hidden=true;}
    function draw(all,force){
      group.value=store.state.groups[panel];
      const range=store.state.ranges[group.value];
      cancel();
      const widget=store.state.widgets.find(w=>w.id===panel);
      if(!force&&currentRange===range&&option===widget.option){point(-1);return;}
      currentRange=range;
      option=widget.option;
      const days=desk.days,previous=mode;
      rows=all.slice(chartCore.bound(days,range[0]),chartCore.bound(days,range[1],true));
      const dates=rows.map(r=>r.day),caption=chartCore.caption(widget);
      mode=option==="price"&&!rows.some(r=>r.price)?"close":option;
      const anchor=mode==="relative"?rows.find(r=>Number.isFinite(r.benchmark)&&r.benchmark>0):null;
      const basis=anchor?.benchmark;
      values=rows.map(r=>{
        if(mode==="relative")return basis&&Number.isFinite(r.benchmark)?100*r.benchmark/basis:null;
        if(mode==="thousands")return Number.isFinite(r.volume)?r.volume/1000:null;
        return r[mode]??null;
      });
      const nums=values.flat().filter(Number.isFinite);
      const units=({relative:"點",thousands:"千股",count:"筆"})[mode]||unit;
      heading.textContent=caption+" · "+units;
      group.setAttribute("aria-label",caption+"連動群組");
      input.setAttribute("aria-label",caption+"，左右鍵逐日查值");
      const last=dates[values.findLastIndex(v=>v!=null)];
      const stamp=last?"最近觀測 "+last+(last<dates.at(-1)?" · 末日缺值":""):"區間無觀測";
      const benchmark=widget.type==="benchmark",mood=widget.type==="mood";
      const origin=benchmark?context.benchmark:mood?"研究快照 · 新聞情緒統計":context.source;
      const quote=benchmark?context.baseBasis+(anchor?" · "+anchor.day+" = 100":""):mood?"近 7 日快照樣本":widget.type==="volume"?"日成交量":context.basis;
      metadata={標的:context.key,圖表:option==="price"&&mode==="close"?caption+"（僅收盤）":caption,單位:units,區間:currentRange.join(" 至 "),來源:origin,
        比較基準:context.benchmark,快照:context.date,口徑:quote,時區:context.zone,
        觀測狀態:stamp,實例:panel,快照版本:context.version,基準版本:context.baseVersion,行情時效:context.age};
      summary.textContent="來源 · "+stamp;
      details.replaceChildren(...Object.entries(metadata).map(([k,v])=>element("p",k+"　"+v)));
      image.disabled=!nums.length;
      error.textContent="";
      axis.replaceChildren(element("span",dates[0]),element("span",dates.at(-1)));
      limits.textContent=(mode==="close"&&option==="price"?"缺完整開高低，顯示收盤線 · ":"")+
        (nums.length?"觀測範圍 "+fmt(Math.min(...nums))+" ～ "+fmt(Math.max(...nums)):"無觀測")+
        " · "+values.filter(v=>v!=null).length+" / "+rows.length+" 日";
      input.setAttribute("aria-valuemin","0");input.setAttribute("aria-valuemax",rows.length-1);
      point(-1);
      // Reuse a compatible canvas on range changes. Force a fresh one on theme,
      // size, engine or series-type changes and when entering/leaving an empty state.
      if(!force&&plot?.update&&previous===mode&&nums.length)plot.update(dates,values);
      else{
        plot?.destroy();
        plot=render(host,name,mode,dates,values);
      }
    }
    const at=x=>Math.max(0,Math.min(rows.length-1,Math.floor((x-input.getBoundingClientRect().left)*rows.length/input.clientWidth)));
    const move=i=>store.cursor(group.value,rows[i]?.day,panel);
    input.onpointerdown=e=>{
      if(e.button!==0)return;
      input.focus({preventScroll:true});
      if(e.isTrusted)input.setPointerCapture(e.pointerId);
      drag={x:e.clientX,i:at(e.clientX)};
    };
    input.onpointermove=e=>{
      const i=at(e.clientX);
      if(drag){
        brush.hidden=Math.abs(e.clientX-drag.x)<=5;
        brush.style.left=100*Math.min(i,drag.i)/rows.length+"%";
        brush.style.width=100*(Math.abs(i-drag.i)+1)/rows.length+"%";
      }
      move(i);
    };
    input.onpointerup=e=>{
      if(!drag)return;
      const {x,i}=drag,j=at(e.clientX);cancel();
      if(Math.abs(e.clientX-x)>5&&$("ws-pan").checked){
        const step=Math.round((x-e.clientX)*rows.length/input.clientWidth);
        desk.tools.shift(step,group.value);
      }else if(Math.abs(e.clientX-x)>5)apply(group.value,rows[Math.min(i,j)].day,rows[Math.max(i,j)].day,panel);
      else move(j);
    };
    input.onpointerleave=()=>{if(!drag)move(-1);};
    input.onblur=input.onpointercancel=()=>{cancel();move(-1);};
    input.onkeydown=e=>{
      const i=index<0?rows.length-1:index;
      const keys={ArrowLeft:Math.max(0,i-1),ArrowRight:Math.min(rows.length-1,i+1),Home:0,End:rows.length-1,Escape:-1};
      if(Object.hasOwn(keys,e.key)){
        e.preventDefault();cancel();move(keys[e.key]);
      }else if(["+","=","-"].includes(e.key)&&!e.ctrlKey&&!e.metaKey){
        e.preventDefault();
        const count=rows.length,delta=e.key==="-"?-Math.ceil(count/2):Math.floor(count/4);
        const offset=e.key==="-"?delta:Math.min(delta,Math.floor((count-1)/2));
        const days=desk.days,start=days.indexOf(rows[0].day);
        apply(group.value,days[Math.max(0,start+offset)],days[Math.min(days.length-1,start+count-1-offset)],panel);
      }
    };
    return {draw,host,card,title,box,cursor:day=>point(rows.findIndex(r=>r.day===day)),
      switchTo(next,all){name=next;if(store.state.groups[panel])draw(all,true);else currentRange=null;},destroy:()=>{plot?.destroy();card.remove();}};
  }

  function mount(rows,source,key,base,name,context){
    const days=rows.map(r=>r.day),views={};
    let tools,comparison;
    const store=chartCore.store(days,key,base,Object.keys(panels),(state,event)=>{
      if(event.kind==="CROSSHAIR_MOVED"){
        const day=event.at==null?null:iso(event.at);
        for(const {id} of state.widgets)if(state.groups[id]===event.group)views[id].cursor(day);
        tools.inspect(day,event.group);
      }else{
        reconcile();
        sync(event.kind==="LAYOUT"?event.payload.active:null);
        for(const view of Object.values(views))view.draw(rows,false);
      }
    });
    const units={price:source.unit,volume:"股",macd:source.unit,rsi:"點",mood:"指數",benchmark:base?(key.startsWith("TW-")?"TWD":"USD"):"點"};
    function sync(active){
      const scope=field("group"),pairs=[["A","A 組"],["B","B 組"]];
      for(const w of store.state.widgets)if(store.state.groups[w.id]===w.id)pairs.push([w.id,chartCore.caption(w)+"（獨立）"]);
      setOptions(scope,pairs,typeof active==="string"?active:scope.value);
      const [from,to]=store.state.ranges[scope.value];
      field("from").value=from;field("to").value=to;
      field("period").value=["1Y",...Object.keys(periods)].find(k=>k!=="custom"&&
        chartCore.windowFor(days,k).join()===from+","+to)||"custom";
      field("note").textContent=key+" · "+scope.selectedOptions[0].text+" · "+from+" 至 "+to+
        " · 基準 "+context.benchmark+" · "+context.age;
      tools?.sync();
      comparison?.sync(from,to);
      field("undo").disabled=!store.undo;field("redo").disabled=!store.redo;
    }
    function apply(group,from,to,origin){
      field("group").value=group;
      if(!from||!to||from>to||chartCore.bound(days,from)>=chartCore.bound(days,to,true)){
        field("note").textContent="請輸入包含有效交易日的起迄日期。";return;
      }
      if(!store.send("RANGE_CHANGED",{group,from,to},origin))sync();
    }
    function period(k){
      if(k==="custom"){field("from").focus();return;}
      apply(field("group").value,...chartCore.windowFor(days,k));
      field("period").value=k;
    }
    field("group").onchange=sync;
    field("period").onchange=e=>period(e.target.value);
    field("reset").onclick=()=>period("1Y");
    field("apply").onclick=()=>apply(field("group").value,field("from").value,field("to").value);
    field("undo").onclick=()=>store.send("UNDO");
    field("redo").onclick=()=>store.send("REDO");
    field("group").replaceChildren();
    field("tools").disabled=false;
    sync();
    const widths=new WeakMap(),resize=new ResizeObserver(entries=>{
      for(const {target} of entries)if(target.clientWidth&&target.clientWidth+"x"+target.clientHeight!==widths.get(target)){
        widths.set(target,target.clientWidth+"x"+target.clientHeight);
        const view=views[target.dataset.panel];
        if(view?.host===target)view.draw(rows,true);
      }
      tools?.markers();
    });
    observer=new MutationObserver(()=>{for(const v of Object.values(views))v.draw(rows,true);});
    observer.observe(document.documentElement,{attributes:true,attributeFilter:["data-theme"]});
    desk={days,key,selection:()=>comparison?.selection(),switchTo(next){
      name=next;
      for(const v of Object.values(views))v.switchTo(next,rows);
    },destroy(){
      comparison?.destroy();tools?.destroy();resize.disconnect();observer.disconnect();store.destroy();
      for(const view of Object.values(views))view.destroy();
      for(const el of field("tools").querySelectorAll("button,select"))el.onclick=el.onchange=null;
    }};
    function reconcile(){
      for(const [id,view] of Object.entries(views))if(!store.state.groups[id]){
        resize.unobserve(view.host);
        view.destroy();
        delete views[id];
      }
      for(const {id,type} of store.state.widgets)if(!views[id]){
        const view=views[id]=chart(id,units[type],name,store,apply,context);
        view.host.dataset.panel=id;
        widths.set(view.host,view.host.clientWidth+"x"+view.host.clientHeight);
        resize.observe(view.host);
      }
    }
    reconcile();
    for(const view of Object.values(views))view.draw(rows,true);
    tools=desk.tools=chartWorkspace({views,store,days,rows,panels,apply,fmt,source});
    tools.sync();
    comparison=marketComparison.mount(key,latestItems(),cache,context.selection);
    comparison?.sync(field("from").value,field("to").value);
  }
  function clear(){
    desk?.destroy();desk=null;
    field("tools").disabled=true;
    field("grid").replaceChildren();field("note").textContent="";
    for(const k of ["from","to","group","period"])field(k).value="";
  }
  function status(state,text){
    field("status").dataset.state=state;
    field("status").textContent=text;
    field("grid").setAttribute("aria-busy",state==="loading");
  }
  function refresh(){
    const rev=++generation;
    const layout=desk?.key===field("key").value?desk.tools.documentLayout():null;
    const selection=layout?desk.selection():null;
    clearTimeout(timer);controller?.abort();clear();
    const item=latestItems().find(i=>i.key===field("key").value);
    if(!item){status("empty","請先建立本機股票或 ETF 研究。");return;}
    controller=new AbortController();
    const {signal}=controller,base=latestItems().find(i=>i.key===field("base").value),name=field("engine").value;
    status("loading","載入 "+item.key+" 本機快照中…");
    timer=setTimeout(async()=>{
      try{
        const last=item.latest.quoteDate||item.stamp.slice(0,8).replace(/(....)(..)(..)/,"$1-$2-$3");
        const end=new Date(last);
        const range={from:iso(end.setUTCFullYear(end.getUTCFullYear()-5)),toExclusive:iso(Date.parse(last)+86400000)};
        const [,data,other]=await Promise.all([engine(name),read(item,range,signal,rev),base&&read(base,range,signal,rev,false)]);
        if(signal.aborted||rev!==generation)return;
        const {rows,source,warnings}=data;
        if(!rows.length){status("empty",item.key+" · 快照中沒有可用的日線。");return;}
        const label=other?base.key+"（"+other.source.source+" · "+other.source.date+"）":
          source.benchmark+"（"+source.benchmarkSource+"）";
        const lastDay=rows.at(-1).day;
        const today=new Intl.DateTimeFormat("sv-SE",{timeZone:item.key.startsWith("TW-")?"Asia/Taipei":"America/New_York"}).format(new Date());
        const lag=Math.round((Date.parse(today)-Date.parse(lastDay))/86400000);
        const age="行情至 "+lastDay+"（"+(lag<0?"晚於本機日期":lag===0?"今日":"距今 "+lag+" 個日曆日")+"）";
        const context={key:item.key,benchmark:label,selection,age,date:source.date,source:source.source,zone:source.zone,
          version:item.stamp,baseVersion:base?.stamp??item.stamp,baseBasis:other?"還原日線":"快照指數收盤",basis:item.latest.type==="指數"?"原始點位":"還原日線"};
        if(other){
          const prices=new Map(other.rows.map(r=>[r.day,r.close]));
          mount(rows.map(r=>({...r,benchmark:prices.get(r.day)??null})),source,item.key,base.key,name,context);
        }else mount(rows,source,item.key,null,name,context);
        if(layout)desk.tools.restore(layout);
        desk.summary=item.key+" · "+source.source+" · 快照 "+source.date+" · "+source.zone+
          " · "+age+" · 基準 "+label+" · 同日比對 · 漲紅跌綠"+
          (warnings.includes("MISSING_SESSIONS")?" · 有缺漏交易日，僅列有效行情":"")+
          (warnings.includes("UNKNOWN_CALENDAR")?" · 部分年度休市日未核對":"");
        status("ready",desk.summary);
      }catch(error){
        if(signal.aborted||rev!==generation)return;
        controller.abort();clear();status("error","讀取失敗 · "+error.message);
      }
    },100);
  }
  async function switchEngine(){
    if(!desk){refresh();return;}
    const rev=++generation,name=field("engine").value;
    const summary=desk.summary;
    status("loading","切換本機圖表引擎…");
    try{
      await engine(name);
      if(rev!==generation)return;
      desk.switchTo(name);status("ready",summary);
    }catch(error){
      if(rev!==generation)return;
      clear();status("error",error.message);
    }
  }
  function close(){
    generation++;clearTimeout(timer);controller?.abort();
    if($("linked").hidden)return;
    clear();cache.clear();$("linked").hidden=true;$("db-single").hidden=false;
  }
  function bind(pause,resume){
    close();
    $("db-linked").onclick=()=>{
      pause();$("db-single").hidden=true;$("linked").hidden=false;
      const items=latestItems().filter(i=>["股票","ETF","指數"].includes(i.latest.type));
      setOptions(field("period"),Object.entries(periods),"1Y");
      setOptions(field("key"),items.map(i=>[i.key,symbolName(i)]),researchContext.current()?.key||$("db-key").value);
      field("key").onchange=()=>{
        const key=field("key").value;
        researchContext.choose(key,{run:"",version:"",basis:""});
        const bases=items.filter(i=>i.latest.type!=="指數"&&i.key!==key&&i.key.slice(0,2)===key.slice(0,2));
        setOptions(field("base"),[["","快照大盤指數"],...bases.map(i=>[i.key,symbolName(i)])],"");
        refresh();
      };
      field("base").onchange=refresh;
      field("engine").onchange=switchEngine;
      field("refresh").onclick=()=>{cache.clear();refresh();};
      field("back").onclick=()=>{
        if(researchContext.current()?.latest?.type==="指數"&&$("db-key").value)
          researchContext.choose($("db-key").value);
        close();resume();$("db-linked").focus();
      };
      field("key").onchange();field("key").focus();
    };
  }
  return {bind,close};
})();
