"use strict";

function chartWorkspace({views,store,days,rows,panels,apply,fmt,source}){
  const el=id=>$("ws-"+id),scope=$("lk-group"),grid=$("lk-grid");
  const data=source.workspace||{type:"股票",events:[],notes:[]};
  const api=body=>request("/api/v2/layouts",body);
  let closed=false,editing=false,items={},preview,serial=0,dragged,lastWidgets,focusDay;
  const names=Object.keys(panels);
  const message=text=>{el("message").textContent=text;};
  const current=()=>store.state.ranges[scope.value];
  // Scoping the review never mutates a saved layout or a source snapshot.
  el("mode").value="asof";
  const review=()=>el("mode").value==="review";
  const cutoff=()=>review()?data.asOf:current()[1];
  const originalsAt=(group,end)=>group.originals.filter(item=>item.ready<=end);
  function coverage(end,n){
    if(review())return data.coverage?.[n];
    const dates=Array.from({length:n},(_,i)=>chartCore.iso(Date.parse(end)-86400000*i));
    const first=dates.at(-1),leads=[],raw=[];
    for(const g of data.events){
      if(g.type!=="新聞"||g.day>end)continue;
      const available=originalsAt(g,end);
      if(g.day>=first&&available.length)leads.push(available[0]);
      for(const item of available)if(item.ready>=first)raw.push(item);
    }
    const scored=leads.filter(r=>Number.isFinite(r.score));
    const seen=new Set([...(data.sampled||[]),...raw.map(r=>r.published.slice(0,10))]);
    return {count:leads.length,raw:raw.length,scored:scored.length,
      index:scored.length>=5?100*scored.reduce((sum,r)=>sum+r.score,0)/scored.length:null,
      sources:Array.from(new Set(raw.map(r=>r.source))).sort(),missing:dates.reverse().filter(d=>!seen.has(d))};
  }
  function documentLayout(){
    const {widgets,groups,ranges,window}=store.state;
    return {schemaVersion:3,active:scope.value,ranges,window,
      widgets:widgets.map(w=>({...w,group:groups[w.id]}))};
  }
  function replace(layout){
    const ranges={};
    for(const [group,[from,to]] of Object.entries(layout.ranges)){
      const a=chartCore.bound(days,from),b=chartCore.bound(days,to,true)-1;
      if(a>b)throw Error("版面區間與此標的無重疊，已保留目前設定。");
      // Reuse unchanged ranges so a parameter edit only redraws the affected chart.
      const old=store.state.ranges[group];
      ranges[group]=old&&old[0]===days[a]&&old[1]===days[b]?old:[days[a],days[b]];
    }
    store.send("LAYOUT",{...layout,ranges});
  }
  function editWidgets(fn){
    const doc=documentLayout();
    fn(doc.widgets,doc);
    for(const group of Object.keys(doc.ranges)){
      if(group==="A"||group==="B")continue;
      if(!doc.widgets.some(w=>w.group===group)){
        doc.ranges={...doc.ranges};delete doc.ranges[group];
        if(doc.active===group)doc.active="A";
      }
    }
    replace(doc);
  }
  function move(id,to){
    editWidgets(list=>{
      const i=list.findIndex(w=>w.id===id);
      list.splice(to,0,...list.splice(i,1));
    });
    views[id].handle.focus();
  }
  function editMode(on){
    editing=on;
    el("editor").hidden=!on;
    el("edit").textContent=on?"結束編輯":"編輯版面";
    el("edit").setAttribute("aria-expanded",on);
    for(const v of Object.values(views))if(v.controls)v.controls.hidden=!on;
  }
  function add(type,original){
    if(store.state.widgets.length>=chartCore.limit)return;
    editWidgets((list,doc)=>{
      const id=chartCore.nextId(list,type);
      const w=original?list.find(w=>w.id===original):null;
      const group=w?id:"A";
      if(w)doc.ranges={...doc.ranges,[id]:doc.ranges[w.group]};
      list.splice(w?list.indexOf(w)+1:list.length,0,{...chartCore.widget({type}),...w,id,group});
    });
  }
  function controlsFor({id,type},view){
    const {card,title}=view;
    card.dataset.type=type;card.dataset.id=id;
    const controls=view.controls=element("div",undefined,"ws-actions");
    controls.hidden=!editing;
    title.after(controls);
    const index=()=>store.state.widgets.findIndex(w=>w.id===id);
    const handle=view.handle=button("移動",()=>message("拖曳移動鈕或使用前移與後移。"),"secondary ws-handle");
    handle.draggable=true;
    handle.ondragstart=e=>{dragged=id;e.dataTransfer.setData("text/plain",id);};
    handle.ondragend=()=>{dragged=null;};
    card.ondragover=e=>{if(dragged)e.preventDefault();};
    card.ondrop=e=>{if(dragged){e.preventDefault();move(dragged,index());dragged=null;}};
    const toggle=k=>editWidgets(list=>{const w=list[index()];w[k]=3-w[k];});
    controls.append(handle,button("前移",()=>move(id,index()-1)),button("後移",()=>move(id,index()+1)),
      button("加寬",()=>toggle("width")),button("加高",()=>toggle("height")),
      button("移除",()=>{editWidgets(list=>list.splice(index(),1));el("kind").focus();}),
      button("複製",()=>add(type,id),"secondary ws-copy"));
    for(const b of controls.children)b.title=panels[type]+" · "+b.textContent;
    const label=element("label","參數"),choice=view.choice=element("select");
    choice.className="ws-option";
    setOptions(choice,Object.entries(chartCore.options[type]),type);
    choice.onchange=()=>editWidgets(list=>{list[index()].option=choice.value;});
    label.append(choice);controls.append(label);
  }
  function arrange(){
    const {widgets}=store.state;
    if(lastWidgets===widgets)return;
    lastWidgets=widgets;
    const full=widgets.length>=chartCore.limit;
    el("add").disabled=el("kind").disabled=full;
    el("size").textContent=widgets.length+" / "+chartCore.limit+" 張"+(full?" · 已達上限":"");
    widgets.forEach((w,i)=>{
      const {id,width,height}=w,view=views[id];
      if(!view.controls)controlsFor(w,view);
      const {card,controls}=view,buttons=controls.children;
      if(grid.children[i]!==card)grid.insertBefore(card,grid.children[i]||null);
      card.dataset.width=width;card.dataset.height=height;
      buttons[1].disabled=i===0;buttons[2].disabled=i===widgets.length-1;
      buttons[3].textContent=width===1?"加寬":"還原寬度";
      buttons[4].textContent=height===1?"加高":"還原高度";
      buttons[5].disabled=widgets.length===1;buttons[6].disabled=full;
      view.choice.value=w.option;
    });
  }
  el("edit").onclick=()=>editMode(!editing);
  editMode(false);
  setOptions(el("kind"),Object.entries(panels),"price");
  el("add").onclick=()=>add(el("kind").value);
  el("use").onclick=()=>{
    const types={flow:["price","volume","benchmark"],tech:["price","macd","rsi"],all:names}[el("template").value];
    const pair=chartCore.windowFor(days,"1Y");
    replace({widgets:types.map(type=>({type,group:"A",width:1,height:1})),
      active:"A",ranges:{A:pair,B:pair},window:store.state.window});
    message("已套用範本，可復原。");
  };
  el("window").onchange=e=>replace({...documentLayout(),window:Number(e.target.value)});
  const reportError=e=>{if(!closed)message(e.message);};
  const pref=storageKey("qp:workspace:"+store.state.symbol);
  let pinned;
  try{pinned=localStorage.getItem(pref);}catch{}
  el("auto").checked=!!pinned;
  el("auto").onchange=()=>{
    if(!el("auto").checked){
      try{localStorage.removeItem(pref);}catch{}
    }else message("請儲存或讀取一次以指定重開版面。");
  };
  async function storage(save){
    const slot=el("slot").value,rev=items[slot]?.rev||0;
    el("save").disabled=el("load").disabled=true;
    try{
      const result=await api(save?{op:"save",slot,rev,layout:documentLayout()}:{op:"list"});
      if(closed)return;
      items=result.items;
      if(!items[slot]){message("此位置尚未儲存版面。");return;}
      if(!save)replace(items[slot].layout);
      message((save?"已儲存":"已讀取")+" · 修訂 "+items[slot].rev);
      if(el("auto").checked){
        try{localStorage.setItem(pref,slot);}
        catch{message("版面已處理，瀏覽器不允許記住重開偏好。");}
      }
    }catch(e){reportError(e);}
    finally{if(!closed)el("save").disabled=el("load").disabled=false;}
  }
  el("save").disabled=el("load").disabled=true;
  message("");
  api({op:"list"}).then(result=>{
    if(closed)return;
    items=result.items;
    if(store.rev===0&&pinned&&Object.hasOwn(items,pinned)&&el("auto").checked){
      el("slot").value=pinned;
      replace(items[pinned].layout);
      message("已套用上次指定的版面。");
    }
  }).catch(error=>{if(!closed){editMode(true);reportError(error);}})
    .finally(()=>{if(!closed)el("save").disabled=el("load").disabled=false;});
  el("save").onclick=()=>storage(true);
  el("load").onclick=()=>storage(false);
  el("export").onclick=()=>{
    const file=new Blob([JSON.stringify(documentLayout(),null,2)],{type:"application/json"});
    const a=element("a");
    a.download="quantpilot-layout.json";a.href=URL.createObjectURL(file);a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),1000);
  };
  el("confirm").hidden=true;
  el("file").value="";
  el("file").onchange=async e=>{
    const file=e.target.files[0],tick=++serial;
    el("confirm").hidden=true;preview=null;
    if(!file)return;
    try{
      if(file.size>32768)throw Error("版面檔案超過 32 KiB。");
      const layout=JSON.parse(await file.text());
      const result=await api({op:"preview",layout});
      if(closed||tick!==serial)return;
      preview=result.layout;
      message("預覽 v"+layout.schemaVersion+" → v3 · "+preview.widgets.map(w=>chartCore.caption(chartCore.widget(w))+" / "+w.group).join("、")+
        " · "+preview.ranges[preview.active].join(" 至 "));
      el("confirm").hidden=false;
    }catch(error){if(tick===serial)reportError(error instanceof SyntaxError?Error("無法解析版面 JSON。"):error);}
  };
  el("confirm").onclick=()=>{
    try{replace(preview);el("confirm").hidden=true;message("已套用預覽，尚未寫入本機。");}
    catch(e){reportError(e);}
  };

  // The miniature, date fields, pan and keyboard all submit the same range action.
  const prices=rows.map(r=>r.close),indicesToDraw=chartCore.miniature(prices);
  const sampled=indicesToDraw.map(i=>prices[i]);
  const min=Math.min(...sampled),span=Math.max(...sampled)-min||1;
  const points=indicesToDraw.map(i=>[1000*(i+.5)/days.length,56-52*(prices[i]-min)/span].join(","));
  el("path").setAttribute("points",points.join(" "));
  const indices=range=>range.map(d=>chartCore.bound(days,d));
  function paint([a,b]){
    el("left").value=a;el("right").value=b;
    el("left").setAttribute("aria-valuetext",days[a]);el("right").setAttribute("aria-valuetext",days[b]);
    el("selection").style.left=100*a/days.length+"%";
    el("selection").style.width=100*(b-a+1)/days.length+"%";
  }
  function translated([a,b],step){
    const delta=Math.max(-a,Math.min(step,days.length-1-b));
    return [a+delta,b+delta];
  }
  function shift(step,group=scope.value){
    const [a,b]=translated(indices(store.state.ranges[group]),step);
    apply(group,days[a],days[b],"map");
  }
  for(const k of ["left","right"]){
    const input=el(k);
    input.max=days.length-1;
    input.oninput=()=>{
      const a=+el("left").value,b=+el("right").value;
      paint(k==="left"?[Math.min(a,b),b]:[a,Math.max(a,b)]);
    };
    input.onchange=()=>apply(scope.value,days[el("left").value],days[el("right").value],"map");
  }
  const map=el("map");
  let drag;
  const at=e=>Math.min(days.length-1,Math.max(0,Math.floor((e.clientX-map.getBoundingClientRect().left)*days.length/map.clientWidth)));
  map.onpointerdown=e=>{
    if(e.button!==0)return;
    const i=at(e),[a,b]=indices(current()),edge=6*days.length/map.clientWidth;
    const mode=Math.abs(i-a)<=edge?"left":Math.abs(i-b)<=edge?"right":i>=a&&i<=b?"slide":"new";
    drag={i,a,b,mode};if(e.isTrusted)map.setPointerCapture(e.pointerId);
  };
  map.onpointermove=e=>{
    if(!drag)return;
    const {a,b,mode,i}=drag,j=at(e);
    paint(mode==="left"?[Math.min(j,b),b]:mode==="right"?[a,Math.max(a,j)]:
      mode==="slide"?translated([a,b],j-i):[Math.min(i,j),Math.max(i,j)]);
  };
  map.onpointerup=e=>{if(drag){map.onpointermove(e);drag=null;el("left").onchange();}};
  map.onpointercancel=()=>{drag=null;paint(indices(current()));};
  el("prev").onclick=()=>{const [a,b]=indices(current());shift(a-b-1);};
  el("next").onclick=()=>{const [a,b]=indices(current());shift(b-a+1);};

  function sourceLink(parent,url,title){
    try{
      const dest=new URL(url);
      if(dest.protocol!=="https:"||dest.username||dest.password)return;
      const a=element("a",title);
      a.href=dest.href;a.target="_blank";a.rel="noopener noreferrer";parent.append(a);
    }catch{}
  }
  const para=(parent,s)=>parent.append(element("p",s));
  function showEvents(groups){
    const box=el("details");
    box.replaceChildren();
    el("title").textContent=(review()?"事後分析":"事件證據")+" · 截至 "+cutoff()+" · "+groups.length+" 組";
    for(const group of groups){
      const section=element("section");
      section.append(element("strong",group.day+"　"+group.type+" · "+group.originals.length+" 筆"));
      for(const item of group.originals){
        para(section,item.category+" · "+item.title);
        para(section,"發生 "+(item.occurred||"未提供")+"　公布 "+item.published+"（"+item.session+"）");
        para(section,"可用時間 "+(item.available||"未提供")+"　下一可反應日 "+item.reaction+"　納入日 "+item.ready);
        if(item.period)para(section,"財報期間 "+item.period+"　"+fmt(item.value)+" "+item.unit);
        sourceLink(section,item.url,item.source+" · 原文 ↗");
      }
      const result=data.reactions?.[group.day];
      const detail=element("details");
      detail.append(element("summary","事後報酬 · 市場模型"));
      const pending=result?.maturity>cutoff()||result?.end>cutoff();
      para(detail,pending?"五日觀察窗未到期 · "+(result.maturity||result.end):
        !result?"當日無有效行情":result.gap||("事件日 "+fmt(result.day)+"%　後 5 日累計 "+
        fmt(result.car)+"%　觀察窗 "+result.start+" 至 "+result.end+"，估計採窗前 60 至 120 筆。"));
      section.append(detail);
      if(!review()){box.append(section);continue;}
      const research=element("a","前往事後事件研究 ↗");
      research.href=researchContext.href("events",{...researchContext.value,kind:"sentiment"});
      research.onclick=()=>el("drawer").close();
      section.append(research);box.append(section);
    }
    el("drawer").showModal();el("drawer").scrollTop=0;
  }
  let visible=[];
  const dateIndex=new Map(days.map((d,i)=>[d,i]));
  function pins(parent,range,groups){
    parent.querySelectorAll(".ws-pin").forEach(n=>n.remove());
    const [a,b]=indices(range),width=parent.clientWidth;
    if(!width)return;
    const clusters=[];
    for(const g of groups){
      const i=dateIndex.get(g.day);
      if(i==null||i<a||i>b)continue;
      const x=(i-a+.5)*width/(b-a+1);
      let cluster=clusters.at(-1);
      if(!cluster||x-cluster.x>=26){cluster={x,items:[]};clusters.push(cluster);}
      cluster.items.push(g);
    }
    for(const {x,items} of clusters){
      const pin=button(items.length===1?items[0].type[0]:String(items.length),()=>showEvents(items),"ws-pin");
      pin.style.left=Math.max(14,Math.min(width-14,x))+"px";
      pin.title=items[0].day+" · "+items.length+" 組事件";
      pin.setAttribute("aria-label",pin.title);parent.append(pin);
    }
  }
  function markers(){
    const filter=el("filter").value;
    const end=cutoff();
    const groups=data.events.filter(g=>g.day<=end)
      .map(g=>({...g,originals:originalsAt(g,end)}))
      .filter(g=>g.originals.length&&(filter==="全部"||g.type===filter||g.originals.some(o=>o.category===filter)))
      .sort((a,b)=>a.day.localeCompare(b.day));
    const [from,to]=current();
    visible=groups.filter(g=>g.day>=from&&g.day<=to);
    pins(el("track"),current(),visible);
    for(const {type,id} of store.state.widgets)if(type==="price"){
      const range=store.state.ranges[store.state.groups[id]];
      pins(views[id].box,range,groups);
    }
    el("count").textContent=visible.length+" 組 · 依可用日標記，無行情日僅列清單";
    el("list").disabled=!visible.length;
  }
  el("filter").onchange=markers;
  el("mode").onchange=()=>{focusDay=null;sync();};
  el("list").onclick=()=>showEvents(visible);
  el("close").onclick=()=>el("drawer").close();
  el("jump").onclick=()=>{el("at").focus();el("evidence").scrollIntoView({block:"start"});};
  function section(name){
    const block=element("section");
    block.append(element("strong",name));el("cards").append(block);return block;
  }
  function stock(day){
    for(const label of ["財報","估值","籌碼","產業","總經"]){
      const block=section(label),latest=new Map();
      for(const item of data.cards||[]){
        if(item.section!==label||item.ready>day)continue;
        const key=item.name+" · "+item.unit,old=latest.get(key);
        if(!old||item.period>old.period||item.period===old.period&&item.published>old.published)latest.set(key,item);
        else if(item.period===old.period&&item.published===old.published&&item.value!==old.value)
          latest.set(key,{...item,value:null,conflict:true});
      }
      if(!latest.size)para(block,"N/A · 缺當時可核對的資料");
      for(const item of latest.values()){
        para(block,item.name+"　"+(item.conflict?"來源矛盾，暫不採用":fmt(item.value)+" "+item.unit));
        block.append(element("small","期間 "+(item.period||"未提供")+" · 公布 "+item.published+" · 納入 "+item.ready));
        sourceLink(block,item.url,item.source+" ↗");
      }
    }
  }
  function fund(day){
    const f=data.fund;
    const eligible=rows=>rows.filter(r=>r.ready<=day&&r.date<=day).sort((a,b)=>b.date.localeCompare(a.date));
    const fees=eligible(f.fees),cost=fees[0],track=eligible(f.tracking)[0];
    const block=section("年度總費用率");
    if(!cost)para(block,"N/A · 缺當時有效費率");
    else if(fees.some(r=>r.date===cost.date&&r.value!==cost.value))para(block,"同日費率矛盾，暫不採用");
    else{
      para(block,fmt(cost.value)+"% · 生效 "+cost.date+" · 可用 "+cost.ready);
      sourceLink(block,cost.url,cost.source+" ↗");
    }
    const nav=section("含息追蹤差");
    para(nav,f.index||"指數未提供");
    para(nav,track?fmt(track.value)+" 個百分點 · "+track.start+" 至 "+track.date:"N/A · 缺連續且同口徑的配對");
    if(track){sourceLink(nav,f.navUrl,"淨值 ↗");sourceLink(nav,f.indexUrl,"指數 ↗");}
    const history=section("歷史持股揭露"),baskets=eligible(f.baskets);
    if(!baskets.length)para(history,"N/A · 缺當時可用的持股");
    for(const b of baskets){
      const detail=element("details");
      detail.append(element("summary",b.date+" · "+(b.complete?"完整":"部分或待核對")+" · "+b.items.length+" 筆"));
      if(b.reason)para(detail,b.reason);
      for(const r of b.items)para(detail,r.symbol+" "+(r.name||"")+"　"+fmt(r.weight)+"%");
      sourceLink(detail,b.url,b.source+" ↗");history.append(detail);
    }
    if(f.notes.length)para(nav,f.notes.join(" "));
  }
  function inspect(day){
    const at=review()?cutoff():(day&&day<=cutoff()?day:cutoff());
    if(at===focusDay)return;
    focusDay=at;
    el("cards").replaceChildren();
    el("at").textContent=data.type+"研究證據 · "+at+(review()?" · 事後快照":day===at?" · 游標日":" · 操作區間末日");
    if(data.type==="股票")stock(at);
    else if(data.type==="ETF")fund(at);
    else para(section("指數點位"),fmt(rows[dateIndex.get(at)]?.close)+" 點 · 僅列指數行情與事件");
  }
  function sync(){
    arrange();paint(indices(current()));
    el("prev").disabled=current()[0]===days[0];el("next").disabled=current()[1]===days.at(-1);
    const window=store.state.window,end=cutoff(),stats=coverage(end,window);
    el("cutoff").textContent=(review()?"事後快照 ":"操作群組截止 ")+end;
    el("basis-note").textContent=review()?
      "含快照日期前的後續轉載與已到期報酬。僅供事後比較，不能證明因果。":
      "事件和新聞取樣以操作群組末日為準，調整迄日可回看。游標只切換證據卡，圖表行情與情緒曲線沿用原快照。";
    el("window").value=window;
    el("coverage").textContent=stats?"截至 "+end+" · 原件 "+stats.raw+" 筆 · 去重 "+stats.count+" 組 · 可評分 "+
      stats.scored+" 組 · 情緒 "+fmt(stats.index)+" · 缺 "+stats.missing.length+" / "+window+" 日":"缺少新聞取樣資料";
    el("missing").textContent=stats?"來源 "+(stats.sources.join("、")||"未提供")+"。未觀測 "+
      (stats.missing.join("、")||"無")+"。按可用交易日去重，缺日依發布日與已查紀錄計算，少於 5 組不評分。"+
      (review()?"快照全期排除 "+data.omitted+" 筆。"+data.notes.join(" "):"已查日期為快照紀錄，未必有逐日取得時刻。"):"";
    markers();inspect(null);
  }
  el("work").hidden=el("evidence").hidden=false;
  el("basis").textContent=(data.type==="指數"?"原始指數點位":"還原日線")+" · 交易所當地日期";
  return {sync,inspect,markers,shift,documentLayout,restore(doc){
    try{replace(doc);}catch(error){editMode(true);reportError(error);}
  },destroy(){
    closed=true;
    el("drawer").close();
    for(const k of ["track","cards","details"])el(k).replaceChildren();
    for(const k of ["coverage","missing","at","message","count","cutoff","basis-note"])el(k).textContent="";
    el("work").hidden=el("evidence").hidden=true;
    el("path").removeAttribute("points");
    for(const node of document.querySelectorAll('[id^="ws-"]')){
      for(const event of ["onclick","onchange","oninput","onpointerdown","onpointermove","onpointerup","onpointercancel"])node[event]=null;
    }
  }};
}
