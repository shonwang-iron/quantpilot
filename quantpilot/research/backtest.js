"use strict";

// Shared page helpers are resolved only after ui.js has initialized the page.
const btPage=(()=>{
  const el=id=>$("bt-"+id), api=(op,body={})=>request("/api/backtest",{op,...body});
  const fields=["initial","monthly","day","allocation","fast","slow","fee","minimum","tax","slip","lot","participation","settlement"];
  const strategies=()=>[...el("fields").querySelectorAll('[name="strategy"]')];
  const inputs=()=>latestItems().filter(i=>["股票","ETF"].includes(i.latest.type));
  const status=(message,bad=false)=>{el("status").textContent=message;el("status").className=bad?"quality-block":"muted";};
  let initialized=false, generation=0, desc=null, report=null, job=null, checked=null, signature="", waiting=false;
  const drafts=new Map();
  let defaults, editing="", requestId=0, pendingSwitch=false;
  const identityOf=ctx=>[ctx.key,ctx.stamp,ctx.version||"",ctx.run||""].join("/");
  function resume(){
    if(!pendingSwitch||job)return;
    pendingSwitch=false;
    el("form").hidden=false;
    if(pageKey()==="backtest")btPage();
  }
  // Keep unfinished values (including invalid inputs) separate from saved runs.
  function draftFields(){
    return [...el("fields").querySelectorAll("input,select")].filter(f=>
      !["bt-market","bt-asset","bt-version"].includes(f.id));
  }
  function capture(){
    return draftFields().map(f=>f.type==="checkbox"?f.checked:f.value);
  }
  function remember(){
    if(editing&&desc)drafts.set(editing,capture());
  }
  function restoreFields(values){
    draftFields().forEach((f,i)=>{
      if(f.type==="checkbox")f.checked=values[i];
      else f.value=values[i];
    });
  }
  function availability(stockOnly){
    for(const box of strategies()){
      box.disabled=stockOnly.includes(box.value);
      box.parentElement.title=box.disabled?"此策略限個股，ETF 不適用":"";
      if(box.disabled)box.checked=false;
    }
    return stockOnly.length>0;
  }
  function switchInput(){
    researchContext.choose(el("asset").value,{run:"",version:""});
    return describe();
  }
  function clearResult(){
    report=null;
    el("result").replaceChildren();
    el("result").readingFact=null;
    btWorkflow.result(false);
  }
  function lock(busy){
    waiting=busy;
    btWorkflow.lock(busy,!!desc);
    el("fields").disabled=busy;
    for(const id of ["check","run","repeat","health","repair"])el(id).disabled=busy||(id!=="repeat"&&!desc);
    for(const b of el("preflight").querySelectorAll("button"))b.disabled=busy;
    el("open").disabled=busy||!el("library").value;
    el("cancel").hidden=!job;el("progress").hidden=!job;
  }
  async function attempt(fn){
    try{await fn();}
    catch(e){status(e.message,true);}
    finally{lock(!!job);resume();}
  }
  function invalidate(){
    checked=null;el("preflight").replaceChildren();el("notes").replaceChildren();validationUI.update();hybridUI.update();btWorkflow.params();
    if(!job)status(report?"下方保留上次結果。開始回測會套用目前設定，原設定重算沿用舊版資料。":"");
  }
  function conditions(){
    const key=el("asset").value;
    if(!desc||desc.key!==key||desc.stamp!==researchContext.value.stamp||key!==researchContext.value.key)
      throw Error("標的或快照已切換，請重新核對行情範圍。");
    const cfg={key,version:el("version").value,stamp:desc?.stamp,fingerprint:desc?.fingerprint,
      start:el("start").value,end:el("end").value,strategies:strategies().filter(r=>r.checked&&!r.disabled).map(r=>r.value),
      benchmark:el("benchmark").value,verified_raw_splits:el("split").checked,assume_no_actions:el("missing").checked};
    for(const field of fields)cfg[field]=Number(el(field).disabled?el(field).defaultValue:el(field).value);
    validationUI.read(cfg);
    cfg.hybrids=hybridUI.read();
    if(cfg.benchmark==="0050"){
      cfg.baseStamp=latestItems().find(i=>i.key==="TW-0050")?.stamp;
      if(!cfg.baseStamp)throw Error("請先建立 0050 研究快照");
    }
    if(checked)cfg.checked=checked;
    return cfg;
  }
  function chooseAssets(key){
    const items=inputs().filter(i=>i.key.startsWith(el("market").value));
    setOptions(el("asset"),items.map(i=>[i.key,symbolName(i)]),key);
  }
  async function describe(version="",restore=null){
    const key=el("asset").value, id=++generation;
    remember();
    if(!restore)clearResult();
    desc=null;editing="";lock(false);invalidate();
    restoreFields(defaults);
    el("version").replaceChildren();
    if(!key){el("range").textContent="請按「新增研究」建立股票或 ETF 快照，例如 2330 或 AAPL。";return;}
    const latest=inputs().find(i=>i.key===key);
    if(!version&&researchContext.current()&&!researchContext.current().latest){
      el("range").replaceChildren("歷史快照無指定凍結資料。",button("改用此標的最新研究",switchInput));
      return;
    }
    el("range").textContent="正在讀取行情…";
    el("split").checked=el("missing").checked=false;
    const opt=el("benchmark").querySelector('[value="0050"]');
    opt.disabled=!key.startsWith("TW-");
    if(opt.disabled&&opt.selected)el("benchmark").value="hold";
    let range;
    try{range=await api("describe",{config:{key,version,stamp:latest?.stamp}});}
    catch(e){if(id===generation){el("range").textContent=e.message;status("請重新整理或至資料補齊工作區核對。",true);}return;}
    if(id!==generation||pageKey()!=="backtest")return;
    if(range.key!==key||(!restore&&version&&range.stamp!==researchContext.value.stamp)){
      el("range").textContent="凍結版本與標的或快照不符，請重新選擇。";return;
    }
    desc=range;
    editing=[key,range.stamp,version].join("/");
    if(!restore){
      researchContext.select(archived(key).find(r=>r.stamp===range.stamp),{version,run:""});
      signature=identityOf(researchContext.value);
    }
    const choices=[["","最新快照 · 執行時凍結"],...range.versions.map(v=>[v.version,v.stamp.slice(0,8)+" · "+v.version.slice(0,10)])];
    if(version&&!choices.some(([v])=>v===version))choices.push([version,version.slice(0,12)]);
    setOptions(el("version"),choices,version);
    for(const opt of el("version").options)
      opt.dataset.stamp=range.versions.find(v=>v.version===opt.value)?.stamp||range.stamp;
    for(const key of ["start","end"]){
      const node=el(key);node.min=range.first;node.max=range.end;node.value=restore?.[key]||range[key];
    }
    el("range").textContent=key+" · "+range.currency+" · "+range.first+" 至 "+range.end+" · 末段連續 "+range.continuous+" 日";
    if(restore){
      for(const name of fields)el(name).value=restore[name];
      el("benchmark").value=restore.benchmark;
      el("split").checked=restore.verified_raw_splits;
      el("missing").checked=restore.assume_no_actions;
      for(const box of strategies())box.checked=restore.strategies.includes(box.value);
      validationUI.restore(restore);hybridUI.restore(restore);
    }
    if(!restore&&drafts.has(editing))restoreFields(drafts.get(editing));
    if(availability(range.stockOnly))el("range").textContent+=" · ETF 不適用 ⑨ 成長、⑩ 估值及 ⑬ 基本面＋技術面";
    if(opt.disabled&&opt.selected)el("benchmark").value="hold";
    validationUI.update();hybridUI.update();btWorkflow.params();lock(false);
  }
  function notes(items){
    el("notes").replaceChildren(...items.map(s=>element("p",s.key+" · "+s.count+" 日 · 暖機 "+s.warmup+" 日 · "+s.source+
      (s.warnings.length?" · "+s.warnings.join("。"):""),s.warnings.length?"quality-warn":"muted")));
  }
  async function library(){
    const items=await api("list");
    setOptions(el("library"),items.length?items.map(i=>[i.run,(i.title||"自動保存")+" · "+i.key+" · "+
      new Date(i.created).toLocaleString("zh-TW")+" · "+i.run.slice(0,8)]):[["","尚無回測紀錄"]],report?.run);
    el("open").disabled=waiting||!items.length;
  }
  async function open(run,scroll=true,expected=null){
    const token=++requestId;
    const next=await api("open",{run});
    if(pendingSwitch||token!==requestId||pageKey()!=="backtest")return;
    if(next.legacyOnly){
      clearResult();
      if(expected&&(next.legacyAsset!==expected.key||next.stamp!==expected.stamp||
          (expected.version&&next.legacyVersion!==expected.version)))throw Error("指定回測與目前快照不符。");
      btWorkflow.result(true,false);
      const info=panel(next.legacyAsset+" · "+(next.title||"舊版回測"));
      info.append(element("p","缺少原始設定或來源，僅供查閱，不納入排名。"),element("pre",JSON.stringify(next,null,2)));
      el("result").replaceChildren(info);
      status("已載入唯讀紀錄 "+run);
      if(scroll)el("result").scrollIntoView({block:"start"});
      return;
    }
    const cfg=next.config,stamp=next.sources[0].stamp;
    if(expected&&(cfg.key!==expected.key||stamp!==expected.stamp||(expected.version&&expected.version!==cfg.version))){
      clearResult();desc=null;throw Error("指定回測不屬於目前標的或快照，請核對執行 ID。");
    }
    const item=archived(cfg.key).find(i=>i.stamp===stamp);
    if(!item)throw Error("找不到此回測的研究快照，請核對資料版本。");
    researchContext.select(item,{run,version:cfg.version});
    signature=identityOf(researchContext.value);
    report=next;
    el("market").value=cfg.key.slice(0,2);chooseAssets(cfg.key);
    if(el("asset").value===cfg.key)await describe(cfg.version,cfg);
    if(token!==requestId||pageKey()!=="backtest")return;
    btWorkflow.result(true,!(next.experiment?.released||next.experiment?.blocked));
    notes(next.sources);
    const source=next.sources[0];
    el("result").readingFact=null;
    if(source.count&&source.source&&next.periodEnd)
      el("result").readingFact="回測行情 · "+source.count+" 個交易日 · 截至 "+next.periodEnd+
        " · 來源 "+source.source+"。績效為歷史試算。";
    btResults(next,async name=>{
      await api("save",{run,title:name});
      next.title=name;
      await library();
    },open);
    status("已載入 "+next.config.key+" · "+run+" · "+next.notice);
    await library();
    if(scroll&&pageKey()==="backtest")el("result").scrollIntoView({block:"start"});
  }
  async function poll(){
    try{
      const s=await api("status");
      if(s.job!==job)throw Error("工作已變更，請由紀錄重開結果");
      el("progress").value=s.percent;
      if(s.phase==="running"){status(s.key+" · "+s.message+" · "+s.percent+"%");setTimeout(poll,180);return;}
      job=null;lock(true);
      if(!pendingSwitch&&s.phase==="done"&&pageKey()==="backtest"&&s.key===researchContext.value.key&&s.stamp===researchContext.value.stamp)
        await open(s.run);
      else if(s.phase==="done")status("回測已完成，請由紀錄開啟 "+s.key+" 的結果。");
      else status(s.message,s.phase==="failed");
      lock(false);
    }catch(e){job=null;lock(false);status(e.message,true);}
    finally{resume();}
  }
  async function start(config){
    if(waiting||!btWorkflow.confirm(config))return;
    lock(true);
    status("準備回測…");
    const s=await api("start",{config});
    job=s.job;el("progress").value=0;lock(true);poll();
  }
  function showPreflight(config,result){
    const root=el("preflight"), actions=element("div",null,"row");
    const {rows,ready,commonStart,groupError}=result;
    const partial=ready.length<rows.length;
    const current=JSON.stringify(conditions());
    function action(id,title,run,cls="secondary"){
      const b=button(title,()=>{
        if(waiting)return;
        attempt(async()=>{
          if(current!==JSON.stringify(conditions()))throw Error("設定已變更，請重新檢查資料。");
          await run();
        });
      },cls);
      b.id="bt-"+id;actions.append(b);
    }
    const names=rows.filter(r=>ready.includes(r.name)).map(r=>r.label).join("、");
    root.replaceChildren(element("h3","策略預檢 · "+config.start+" 至 "+config.end),
      element("p","原期間可先跑 "+ready.length+"／"+rows.length+" 項"+(names?"　"+names:"")));
    if(groupError)root.append(element("p","合併檢查未通過，"+groupError,"quality-block"));
    const table=modelTable(["策略","狀態","暖機已有／所需","還差","行情最早起日","額外門檻與限制"],
      rows.map(r=>[r.label,r.status,r.required===null?null:r.available+"／"+r.required+" 日",
        r.short===null?null:r.short+" 日",r.earliest,
        r.reason.includes(r.threshold)?r.reason:[r.threshold,r.reason].filter(Boolean).join("。")]));
    table.querySelectorAll("tr").forEach((tr,i)=>{
      if(i)tr.cells[1].className={"可執行":"quality-state","需補件":"quality-warn","不適用":"muted"}[rows[i-1].status];
    });
    root.append(table,element("p","暖機按起日前連續開市日計。行情最早起日只計日線與暖機，仍須核對開收盤價、公司行動、訊號和基準。","muted"));
    if(desc.stockOnly.length)root.append(element("p","ETF 不適用個股成長、估值與基本面＋技術面，無須補件。","muted"));
    if(partial&&ready.length)action("ready","先跑可執行策略（"+ready.length+" 項）",
      ()=>start({...conditions(),strategies:ready}),"");
    if(commonStart)action("common","改用共同起日 "+commonStart,()=>{
      if(!confirm("將所有適用策略與基準的起日從 "+config.start+" 改成 "+commonStart+
          "，迄日維持 "+config.end+"。確認後會重新預檢，尚不執行回測。"))return;
      el("start").value=commonStart;
      invalidate();
      return inspect(false);
    });
    const kinds=[...new Set(rows.flatMap(r=>r.kinds))];
    if(kinds.length){
      if(config.version)root.append(element("p","凍結版本僅供核對。請切換到最新快照後再補件。","muted"));
      else action("fill","依缺項健檢與補件",()=>dataHealth.fromStrategy(conditions(),true,kinds));
    }
    if(partial)action("fix","定位第一個阻擋項目",()=>btWorkflow.fix(groupError||rows.find(r=>r.reason)?.reason||""));
    root.append(actions);
    status(partial?"部分策略未通過，請核對限制或選擇下一步。":"資料檢查通過，執行時將重新確認版本。");
  }
  async function inspect(run){
    if(waiting||!btWorkflow.validate(3))return;
    const config=conditions(), id=generation;
    el("preflight").replaceChildren();el("notes").replaceChildren();
    lock(true);status("逐項核對策略、行情與基準中…");
    let result;
    try{result=await api("preflight",{config});}
    catch(error){
      if(!pendingSwitch&&id===generation&&desc&&pageKey()==="backtest"){
        el("preflight").append(button("定位阻擋項目",()=>btWorkflow.fix(error.message)));
        el("preflight").scrollIntoView({block:"nearest"});
      }
      throw error;
    }
    if(pendingSwitch||id!==generation||pageKey()!=="backtest"||!desc)return;
    lock(false);
    checked=result.checked;
    notes(result.sources);
    showPreflight(config,result);
    if(run&&result.ready.length===config.strategies.length)return start({...config,checked});
    el("status").scrollIntoView({block:"start"});
  }
  function init(){
    window.addEventListener("qp-evidence",()=>{signature="";});
    hybridUI.init();btWorkflow.init();
    defaults=capture();
    el("form").oninput=invalidate;
    validationUI.update();
    el("market").onchange=()=>{chooseAssets();switchInput();};
    el("asset").onchange=switchInput;
    el("version").onchange=()=>{
      const version=el("version").value;
      if(!version)return switchInput();
      const option=el("version").selectedOptions[0];
      const item=archived(el("asset").value).find(r=>r.stamp===option.dataset.stamp);
      if(item)researchContext.select(item,{version,run:""});
      describe(version);
    };
    for(const id of ["health","repair"])el(id).onclick=()=>attempt(()=>{
      if(!desc||el("version").value)throw Error("資料健檢採最新研究，請先切換至最新快照。");
      dataHealth.fromStrategy(conditions(),id==="repair");
    });
    el("check").onclick=()=>attempt(()=>inspect(false));
    el("form").onsubmit=e=>{
      e.preventDefault();
      if(btWorkflow.step<3)btWorkflow.go(btWorkflow.step+1);
      else if(btWorkflow.step===3)attempt(()=>inspect(true));
    };
    el("repeat").onclick=()=>attempt(()=>start(report.config));
    el("open").onclick=()=>attempt(()=>{lock(true);return open(el("library").value);});
    el("cancel").onclick=()=>attempt(()=>api("cancel",{job}));
  }
  return async ()=>{
    if(!initialized){init();initialized=true;}
    const ctx=researchContext.value,identity=identityOf(ctx);
    if(waiting){
      if(signature!==identity){
        pendingSwitch=true;
        remember();desc=null;clearResult();invalidate();
        el("form").hidden=true;
        status("上次操作尚未完成，結束後顯示 "+ctx.key+" 的設定。");
      }
      return;
    }
    const token=++requestId;
    const changed=signature!==identity||desc?.key!==ctx.key||desc?.stamp!==ctx.stamp;
    if(changed){
      ++generation;
      remember();desc=null;clearResult();invalidate();lock(false);
      el("market").value=ctx.key?.slice(0,2)||"";
      chooseAssets(ctx.key);
      el("range").textContent="正在核對標的與快照…";
    }
    await attempt(async()=>{
      const state=await api("status");
      if(token!==requestId||pageKey()!=="backtest")return;
      if(state.phase==="running"){
        job=state.job;lock(true);
        if(changed){pendingSwitch=true;el("form").hidden=true;}
        poll();return;
      }
      if(changed||!desc){
        signature=identity;
        if(ctx.run)return open(ctx.run,false,ctx);
        await describe(ctx.version,gapRepair.take(ctx.version));
      }
      const picker=el("result-strategy");
      if(picker&&ctx.run&&ctx.strategy){
        const choice=[...picker.options].find(o=>o.dataset.strategy===ctx.strategy);
        if(choice&&!choice.selected){picker.value=choice.value;picker.onchange();}
      }
      await library();
    });
  };
})();

// Five views of the same session index. Exports reuse the same SVG builder.
const btTitles=["日 K 線與均線","收盤訊號與開盤成交","累積報酬","策略與基準淨值","回撤曲線"];
const btNum=x=>x==null?"—":num(Number(x));
function btPlot(report,r,mode,lo,hi,focus,width=940){
  const ns="http://www.w3.org/2000/svg", svg=document.createElementNS(ns,"svg");
  const W=width,H=300,L=63,R=W-18,B=253,dx=(R-L)/(hi-lo+1),x=i=>L+(i-lo+.5)*dx;
  svg.setAttribute("viewBox","0 0 "+W+" "+H);svg.setAttribute("role","img");
  svg.setAttribute("aria-label",btTitles[mode]);
  const node=(tag,attrs,txt)=>{
    const n=document.createElementNS(ns,tag);
    for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);
    if(txt!=null)n.textContent=txt;svg.append(n);return n;
  };
  const label=(x,y,t,anchor="start")=>node("text",{x,y,fill:"currentColor","text-anchor":anchor,"font-size":12},t);
  const rows=report.bars, e=r.equity, base=report.benchmark?.equity;
  const visible=rows.slice(lo,hi+1), lines=[], values=[];
  const add=(color,fn)=>{const v=visible.map((_,j)=>fn(lo+j));lines.push({v,color});values.push(...v.filter(Number.isFinite));};
  if(mode===0){
    for(const b of visible)values.push(b.high||b.close,b.low||b.close);
    add("#ce8625",i=>r.indicators[i].fast);add("#6577dc",i=>r.indicators[i].slow);
  }else if(mode===1){
    add("#159a91",i=>rows[i].close);
    for(const f of r.fills)if(f.date>=rows[lo].date&&f.date<=rows[hi].date)values.push(+f.price);
  }else if(mode===2){
    add("#159a91",i=>+e[i].returnPct);
    add("#ce8625",i=>+base[i].returnPct);
    if(report.reference.values)add("#7785dc",i=>report.reference.values[i]);
    values.push(0);
  }else if(mode===3){
    add("#159a91",i=>+e[i].equity);add("#ce8625",i=>+base[i].equity);add("#8394ab",i=>+e[i].principal);
  }else{
    add("#cb5353",i=>e[i].drawdown);add("#ce8625",i=>base[i].drawdown);values.push(0);
  }
  const min=Math.min(...values),max=Math.max(...values),gap=(max-min||Math.abs(max)*.05||1)*.08;
  const low=min-gap,high=max+gap,y=v=>B-(v-low)/(high-low)*(B-19);
  for(let j=0;j<=4;j++){
    const v=low+(high-low)*j/4;
    node("path",{d:"M"+L+" "+y(v)+"H"+R,stroke:"currentColor",opacity:.13});
    const sign=(mode===2||mode===4)&&v>0?"+":"";
    label(L-7,y(v)+4,sign+(Math.abs(v)>=100000?num(v/10000)+"萬":btNum(v)),"end");
  }
  if(mode===0){
    const w=Math.max(1,dx*.58);
    visible.forEach((b,j)=>{
      const center=x(lo+j);
      const sign=b.open&&b.high&&b.low?b.close-b.open:0;
      const color=validationUI.marketColor(report.config.key,sign);
      if(!b.open||!b.high||!b.low){node("circle",{cx:center,cy:y(b.close),r:2,fill:color});return;}
      node("path",{d:"M"+center+" "+y(b.low)+"V"+y(b.high),stroke:color});
      node("rect",{x:center-w/2,y:y(Math.max(b.open,b.close)),width:w,height:Math.max(1,Math.abs(y(b.open)-y(b.close))),fill:color});
    });
  }
  for(const {v,color} of lines){
    const d=v.map((a,j)=>Number.isFinite(a)?((j&&Number.isFinite(v[j-1])?"L":"M")+x(j+lo)+" "+y(a)):"").join("");
    if(d)node("path",{d,fill:"none",stroke:color,"stroke-width":2,"stroke-linejoin":"round"});
    if(lo===hi&&Number.isFinite(v[0]))node("circle",{cx:x(lo),cy:y(v[0]),r:3,fill:color});
  }
  if(mode<=1){
    const dates=new Map(visible.map((b,j)=>[b.date,j+lo]));
    for(const s of r.signals){
      const i=dates.get(s.signal);
      if(i!=null)node("circle",{cx:x(i),cy:y(rows[i].close),r:4,fill:"none",stroke:"currentColor","stroke-width":1.7});
    }
    for(const f of r.fills){
      const i=dates.get(f.date);if(i==null)continue;
      const a=x(i),b=y(mode?+f.price:rows[i].open),d=f.side==="buy"?1:-1;
      node("path",{d:"M"+a+" "+b+"l-6 "+(10*d)+"h12Z",fill:d>0?"#267be6":"#d67e23"});
    }
  }
  if(focus!=null)node("path",{d:"M"+x(focus)+" 10V"+B,stroke:"currentColor","stroke-dasharray":"4 3",opacity:.65});
  label(L,B+24,rows[lo].date);label(R,B+24,rows[hi].date,"end");
  if(W>530)label((L+R)/2,B+24,rows[Math.floor((lo+hi)/2)].date,"middle");
  return svg;
}

function btTables(r){
  const side=x=>x==="buy"?"買進":"賣出";
  const kinds={initial:"初始本金",monthly:"每月入金",split:"拆併股",dividend:"股息",buy:"買進",sell:"賣出"};
  return [
    ...(r.indicators?.some(i=>i.reason)?[["訊號依據",["日期","訊號理由","來源"],r.indicators.filter(i=>i.reason).map(i=>[i.date,i.reason,Array.isArray(i.source)?i.source.join("、"):i.source])]]:[]),
    ...(r.strategy==="factorAI"?[["多因子貢獻",["日期","分數","可用權重 %","模型截止","訓練筆數","因子貢獻","缺少因子"],
      r.indicators.map(i=>[i.date,i.value,i.available,i.trainEnd,i.train,JSON.stringify(i.parts),i.missing?.join("、")])]]:[]),
    ...(r.metrics?[["績效",["指標","數值","單位","說明"],r.metrics.map(m=>[m.label,m.value,m.unit,m.reason])]]:[]),
    ["成交",["日期","方向","股數","成交價","手續費","稅","滑價","持有日","已實現損益","成交後現金","委託"],
      r.fills.map(f=>[f.date,side(f.side),f.qty,f.price,f.fee,f.tax,f.slippage,f.holdingDays,f.realized,f.cashAfter,f.order])],
    ["委託",["訊號日","撮合日","方向","委託股數","成交股數","狀態","訊號理由","限制","委託"],
      r.orders.map(o=>[o.signal,o.date,side(o.side),o.qty,o.filled,o.status,o.reason,o.constraint,o.id])],
    ["現金流",["認列日","項目","金額","應入帳日","實際入帳日","原定投入日","委託"],
      r.cashflows.map(c=>[c.date,kinds[c.kind],c.amount,c.due,c.paid,c.scheduled,c.order])],
    ["每日權益",["日期","本金","可用","應收","應付","持股","市值","權益","淨損益","報酬率 %","回撤 %"],
      r.equity.map(d=>[d.date,d.principal,d.available,d.receivable,d.payable,d.shares,d.marketValue,d.equity,d.pnl,
        (+d.returnPct).toFixed(5),d.drawdown.toFixed(5)])]
  ];
}

function btExport(report,r,type,summary,legends){
  let text,mime;
  const all=[...report.results,report.benchmark];
  if(type==="json"){
    mime="application/json";text=JSON.stringify({run:report.run,checksum:report.checksum,notice:report.notice,
      config:report.config,ranking:report.ranking,experiment:report.experiment,calendar:report.calendar,revision:report.revision,engine:report.engine},null,2);
  }else if(type==="csv"){
    mime="text/csv;charset=utf-8";
    const quote=v=>'"'+String(v??"").replaceAll('"','""')+'"';
    const trialHeaders=["階段","折次","起日","迄日","參數","狀態","主指標","報酬率 %","回撤 %","基準差（百分點）","說明"];
    const entries=item=>{
      const tables=btTables(item), exp=report.experiment;
      const rank=item!==report.benchmark&&report.ranking?.rows.find(x=>x.strategy===item.strategy);
      if(rank)tables.push(["排名",["名次","主指標名稱","主指標","不排名原因"],[[rank.rank,report.ranking.objective,rank.score,rank.reason]]]);
      if(!exp||item===report.benchmark)return tables;
      const values=exp.trials.filter(t=>t.strategy===item.strategy).map(t=>[t.phase,t.fold,t.start,t.end,
        JSON.stringify(t.params),t.status,t.objective,t.total,t.drawdown,t.excess,t.error]);
      const out=exp.released?.results[item.strategy];
      if(out)values.push([exp.independentResults?.[item.strategy]?"獨立驗證":"保留集試算",0,exp.released.start,exp.released.end,JSON.stringify(out.params),out.error||exp.validationStatus,out.objective,out.total,out.drawdown,out.excess]);
      tables.push(["試驗",trialHeaders,values]);
      return tables;
    };
    const columns=[...new Set([...btTables(r).flatMap(t=>t[1]),"訊號理由","來源","分數","可用權重 %","模型截止","訓練筆數","因子貢獻","缺少因子",...trialHeaders,"名次","主指標名稱","不排名原因"])];
    const rows=[["執行 ID","標的","幣別","分組","策略","項目",...columns]];
    for(const item of all)for(const [title,headers,values] of entries(item)){
      const map=columns.map(k=>headers.indexOf(k));
      for(const row of values)rows.push([report.run,item.asset.market+"-"+item.asset.symbol,item.asset.currency,
        item===report.benchmark?"基準":title==="試驗"?"試驗":report.experiment?.plan?"開發期":"歷史探索",item.name,title,...map.map(i=>row[i])]);
    }
    text="\ufeff"+rows.map(row=>row.map(quote).join(",")).join("\r\n");
  }else{
    mime="text/html;charset=utf-8";
    const root=element("main");
    root.append(element("h1",report.config.key+" · "+r.name),element("p",report.title||""),element("p",report.notice),
      element("p","執行 ID "+report.run+" · "+report.created),element("p","資料版本 "+report.config.version),summary.cloneNode(true));
    if(report.ranking)root.append(element("h2","同條件策略排名"),hybridUI.table(report.ranking,report.run));
    for(const s of report.sources)root.append(element("p",[s.key,s.source,s.date,s.url,...s.warnings].filter(Boolean).join(" · ")));
    btTitles.forEach((t,i)=>root.append(element("h2",t),element("p",legends[i]),btPlot(report,r,i,0,report.bars.length-1,null)));
    root.append(validationUI.holdout(report,null),validationUI.render(report,r,true));
    for(const item of all){
      root.append(element("h2",(item===report.benchmark?"基準 · ":"")+item.name));
      for(const [title,headers,values] of btTables(item))root.append(element("h3",title),modelTable(headers,values));
    }
    root.append(element("h2","執行條件"),element("pre",JSON.stringify(report.config,null,2)));
    text='<!doctype html><html lang="zh-Hant"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>歷史回測</title><style>body{font:15px/1.6 system-ui;color:#173448;max-width:1080px;margin:auto;padding:24px;overflow-wrap:anywhere}svg{width:100%}table{border-collapse:collapse;width:100%}td,th{padding:6px;white-space:nowrap;border:1px solid #ccd8df}.scroll,pre{overflow:auto}.bt-bin{display:grid;grid-template-columns:150px 1fr 60px}</style>'+root.outerHTML+'</html>';
  }
  const a=element("a");a.href=URL.createObjectURL(new Blob([text],{type:mime}));
  a.download=report.config.key+"-"+report.run+"."+type;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000);
}

function btFamily(f){
  const box=element("details");
  box.append(element("summary","同標的研究家族 · "+f.attempts.length+" 次執行 · "+f.comparisons+" 項比較"),
    element("p","累計策略與全部試驗（含失敗）。下列為本次分折符號檢定依目前家族總數保守校正，僅供探索。","muted"),
    modelTable(["執行","時間","設定摘要碼","狀態","策略數","試驗數","失敗試驗"],
    f.attempts.slice().reverse().map(x=>[x.run.slice(0,10),x.started,x.parameters.slice(0,12),
      ({success:"完成",failed:"失敗",running:"執行中"})[x.status]||x.status,x.strategies,x.trials,x.failed])));
  if(f.tests.length)box.append(modelTable(["策略","家族校正 p 值"],f.tests.map(x=>[x.strategy,x.adjusted==null?"樣本不足":btNum(x.adjusted)])));
  return box;
}
function btAudit(doc,s,locate){
  const pane=element("dialog"), a=s.reconciliation, choose=element("select"), body=element("div");
  pane.id="bt-audit";pane.setAttribute("aria-label","交易對帳");
  pane.style.cssText="margin:0 0 0 auto;width:min(780px,80vw);height:100%;max-height:100%;box-sizing:border-box;overflow:auto";
  pane.onclose=()=>pane.remove();
  pane.append(button("關閉",()=>pane.close()),element("h2",s.name+" · 交易對帳"),
    element("p",doc.executionProfile+" · 已核對 "+a.days+" 日 · "+s.asset.currency),
    modelTable(["買進","賣出","雙邊換手率","手續費","交易稅","滑價"],[[btNum(a.purchases),btNum(a.sales),
      a.turnoverPct==null?"—":btNum(a.turnoverPct)+"%",a.fee,a.tax,a.slippage]]),
    element("p","雙邊成交總額除以平均每日權益。滑價已含於成交價。","muted"),
    element("p","凍結版本 "+doc.config.version),element("p","執行 "+doc.run),element("p","校驗碼 "+doc.checksum));
  if(s.warnings.length)pane.append(element("p","注意 · "+s.warnings.join("、"),"muted"));
  const orders=s.orders, links=new Map(a.links.map(l=>[l.order+"/"+l.date,l]));
  if(orders.length){
    choose.setAttribute("aria-label","選擇委託");
    setOptions(choose,orders.map((o,i)=>[String(i),o.date+" · #"+o.id+" "+(o.side==="buy"?"買進":"賣出")+" · "+o.status]),"0");
    choose.onchange=()=>{
      const o=orders[+choose.value], l=links.get(o.id+"/"+o.date), f=l&&s.fills[l.fill];
      body.replaceChildren(element("h3","訊號與委託"),element("p",(o.decision?.local||o.signal)+" · "+(o.reason||"—")),
        element("p",(o.time?.local||o.date)+" · "+o.status+" · 成交 "+o.filled+" 股 · "+(o.constraint||"無限制")));
      if(f){
        const flow=s.cashflows[l.flow];
        body.append(modelTable(["成交價","手續費","交易稅","滑價","淨額","成交後股數"],[[f.price,f.fee,f.tax,f.slippage,flow.amount,f.position]]),
          element("p","可用現金 "+f.cashBefore+" → "+f.cashAfter+" · 交割日 "+(flow.due||"待確認")+" · 入帳 "+(flow.paid||"尚未入帳")));
      }
      const i=doc.bars.findIndex(b=>b.date===o.date);
      if(i>=0)body.append(button("回到當日圖表",()=>{pane.close();locate(i);}));
    };
    pane.append(choose,body);choose.onchange();
  }else pane.append(element("p","沒有委託。"));
  document.body.append(pane);pane.showModal();
}
function btResults(doc,save,reopen){
  const root=$("bt-result"), cfg=doc.config, base=doc.benchmark, bars=doc.bars;
  const unit=base.asset.currency, last=bars.length-1, pct=n=>btNum(n)+"%";
  const info=panel(cfg.key+" · 策略比較"), controls=element("div",undefined,"row");
  const picker=element("select");picker.setAttribute("aria-label","查看策略明細");
  picker.id="bt-result-strategy";
  const ctx=researchContext.value;
  const index=ctx.run===doc.run?doc.results.findIndex(r=>r.strategy===ctx.strategy):-1;
  setOptions(picker,doc.results.map((s,i)=>[String(i),s.name]),String(Math.max(0,index)));
  [...picker.options].forEach((o,i)=>o.dataset.strategy=doc.results[i].strategy);
  const title=element("input");title.placeholder="研究名稱";title.maxLength=80;title.value=doc.title||"";
  title.setAttribute("aria-label","回測研究名稱");
  const feedback=element("span",undefined,"muted");
  controls.append(title,button("儲存研究",async()=>{
    try{await save(title.value);feedback.textContent="已儲存";}
    catch(e){feedback.textContent=e.message;}
  },"primary"),feedback);
  const summary=modelTable(["策略 · "+unit,"投入本金","期末權益","總報酬","最大回撤","總成本","基準差（百分點）","成交"],
    [...doc.results,base].map(s=>[s.name,btNum(s.summary.principal),btNum(s.summary.equity),pct(s.summary.returnPct),
       pct(s.maxDrawdown),btNum(s.summary.costs),btNum(s.excess),s.fills.length]));
  const metadata=element("details");
  metadata.append(element("summary","執行 ID · "+doc.run),element("p","凍結版本 "+cfg.version),
    element("p","結果校驗碼 "+doc.checksum),element("p",doc.created+" · "+doc.calendar+" · "+doc.revision),
    element("pre",JSON.stringify(cfg,null,2)));
  info.append(element("p",doc.notice+" · "+cfg.start+" 至 "+(doc.periodEnd||cfg.end)+" · "+unit,"bt-badge"),summary,
    element("p","總報酬採時間加權，排除外部入金。總成本包含已計入成交價的滑價。","muted"),
    element("p",doc.reference.name+" · "+(doc.reference.reason||"含息市場參考，未套用交易成本，未納入策略排名。")+" · "+doc.reference.code,"muted"),metadata,controls);
  const origin=archived(cfg.key).find(r=>r.stamp===doc.sources[0].stamp);
  if(origin)controls.append(button("決策摘要與交易追溯",()=>decisionPage.open(origin,doc.run)));
  if(doc.family)info.append(btFamily(doc.family));
  info.append(validationUI.holdout(doc,reopen));
  const analysis=panel("策略明細"), tools=element("div",undefined,"row"), plots=element("div"), tables=element("div");
  const legends=["歷史開高低收（"+unit+"） · 橙線 MA"+cfg.fast+"、紫線 MA"+cfg.slow,
    "青線收盤價（"+unit+"） · 空心圓為訊號、藍 ▲ 買進、橙 ▼ 賣出",
    "累積報酬 % · 青線策略、橙線基準"+(doc.reference.values?"、紫線 "+doc.reference.name:""),
    "權益（"+unit+"） · 青線策略、橙線基準、灰線本金","回撤 % · 紅線策略、橙線基準"];
  let current=doc.results[0],mode=0,focus=last,span=Math.min(120,last+1),lo=last+1-span;
  tools.append(picker);
  if(doc.executionProfile){
    const audit=button("交易對帳",()=>btAudit(doc,current,i=>{mode=1;center(i);}));
    audit.id="bt-audit-open";tools.append(audit);
  }else tools.append(element("span","舊版紀錄 · 無逐筆對帳","muted"));
  for(const [ext,name] of [["csv","匯出 CSV"],["json","設定 JSON"],["html","HTML 報告"]])
    tools.append(button(name,()=>btExport(doc,current,ext,summary,legends)));
  const tabs=element("div",undefined,"row bt-tabs"), zoom=element("div",undefined,"row bt-zoom");
  const slider=element("input");slider.type="range";slider.min=0;slider.max=last;slider.setAttribute("aria-label","逐日查核");
  const stamp=element("strong"), detail=element("p",undefined,"bt-detail"), caption=element("div"), chart=element("div",undefined,"bt-chart");
  const redraw=()=>{
    for(const [i,b] of [...tabs.children].entries())b.setAttribute("aria-pressed",String(i===mode));
    for(const b of zoom.querySelectorAll("button"))b.setAttribute("aria-pressed",String(+b.value===span));
    const hi=lo+span-1;
    const svg=btPlot(doc,current,mode,lo,hi,focus,Math.max(chart.clientWidth,280));
    chart.replaceChildren(svg);
    const choose=e=>{
      const box=svg.getBoundingClientRect();
      const index=lo+Math.floor(span*(e.clientX-box.left-63)/Math.max(1,box.width-81));
      focus=Math.max(lo,Math.min(hi,index));redraw();
    };
    svg.onclick=choose;
    const row=bars[focus], d=current.equity[focus], m=current.indicators[focus];
    stamp.textContent=row.date;slider.value=focus;
    const audit=current.fills.filter(f=>f.date===row.date).map(f=>{
      const order=current.orders.find(o=>o.id===f.order);
      return order.reason+" · 訊號 "+order.decision.local+" · 成交 "+f.time.local+" · "+f.qty+" 股 × "+btNum(f.price)+
        " · 費稅及滑價 "+btNum(+f.fee + +f.tax + +f.slippage)+" · 已實現損益 "+btNum(f.realized)+" · 持有 "+btNum(f.holdingDays)+" 日";
    });
    for(const signal of current.signals.filter(s=>s.signal===row.date))
      audit.push((signal.protective?"保護委託 · 觸發價 "+btNum(signal.trigger)+" · ":"收盤訊號 · ")+signal.reason+" · "+(signal.side==="buy"?"買":"賣")+" "+signal.qty+" 股");
    detail.textContent=["開 "+btNum(row.open)+"　高 "+btNum(row.high)+"　低 "+btNum(row.low)+"　收 "+btNum(row.close),
      m.value==null?"短均 "+btNum(m.fast)+"　長均 "+btNum(m.slow):current.name+" 指標 "+btNum(m.value),"持有 "+d.shares+" 股","權益 "+btNum(d.equity),
      "報酬 "+pct(d.returnPct),"基準 "+pct(base.equity[focus].returnPct),"回撤 "+pct(d.drawdown),...(m.reason?[m.reason]:[]),...audit].join(" · ");
    const src=doc.sources[0];
    caption.replaceChildren(element("p",legends[mode],"bt-legend"),element("small",
      bars[lo].date+" 至 "+bars[hi].date+" · "+src.source+" · "+current.name+" · 總成本 "+btNum(current.summary.costs)+" "+unit+
      " · "+doc.run,"muted"));
    const observe=idx=>mode<2?bars[idx].close:mode===2?+current.equity[idx].returnPct:
      mode===3?+current.equity[idx].equity:current.equity[idx].drawdown;
    const delta=observe(hi)-observe(lo);
    chartBrief(caption,btTitles[mode],{trend:delta>0?"上升":delta<0?"下降":"持平",
      change:"可見區間 · "+btNum(delta)+(mode<2||mode===3?" "+unit:" 個百分點"), scope:mode===0?"歷史行情與技術均線，三角形為回測成交":doc.notice,
      asof:bars[hi].date,source:doc.sources.map(s=>s.source+" "+(s.url||"")).join(" · "),
      latest:mode<2?btNum(bars[hi].close)+" "+unit:mode===2?pct(current.equity[hi].returnPct):mode===3?
        btNum(current.equity[hi].equity)+" "+unit:pct(current.equity[hi].drawdown),
      limit:doc.notice+"。日線不包含盤中成交順序。"});
  };
  function center(i){
    focus=i;lo=Math.max(0,Math.min(last+1-span,focus-Math.floor(span/2)));redraw();
  }
  slider.oninput=()=>center(+slider.value);
  btTitles.forEach((name,i)=>tabs.append(button(name,()=>{mode=i;redraw();})));
  for(const n of [30,120,Infinity]){
    if(n>=bars.length&&n!==Infinity)continue;
    const b=button(n===Infinity?"全部":n+" 日",()=>{span=+b.value;center(focus);});b.value=Math.min(n,bars.length);zoom.append(b);
  }
  zoom.append(stamp,slider);
  plots.append(tabs,chart,zoom,detail,caption);
  function refresh(){
    current=doc.results[+picker.value];
    tables.replaceChildren(validationUI.render(doc,current));
    if(!current.fills.length)tables.append(element("p","期間無成交，請核對資金、均線狀態或委託限制。","quality-warn"));
    for(const [name,heads,rows] of btTables(current)){
      if(name==="績效")continue;
      const box=element("details");box.open=name==="成交";
      const wrap=modelTable(heads,rows);
      box.append(element("summary",name+" · "+rows.length+" 筆"),wrap);
      if(name==="成交"||name==="委託")wrap.querySelectorAll("tr").forEach((tr,i)=>{
        if(!i)return;
        const date=rows[i-1][0];
        tr.firstChild.replaceChildren(button(date,()=>{
          mode=name==="成交"?0:1;center(bars.findIndex(b=>b.date===date));chart.scrollIntoView({block:"center"});
        },"quiet"));
      });
      tables.append(box);
    }
    if(current.skipped.length){
      const box=element("details");
      box.append(element("summary","未產生委託 · "+current.skipped.length+" 筆"),
        modelTable(["日期","原因"],current.skipped.map(s=>[s.date,s.reason])));
      tables.append(box);
    }
    redraw();
  }
  picker.onchange=()=>{
    if(researchContext.value.run===doc.run)researchContext.select(researchContext.current(),{strategy:doc.results[+picker.value].strategy});
    refresh();
  };
  analysis.append(tools,plots,tables);
  root.replaceChildren(info,...(doc.ranking?[hybridUI.ranking(doc)]:[]),analysis);refresh();
  const observer=new ResizeObserver(()=>{if(chart.isConnected&&chart.clientWidth)redraw();});
  root._observer?.disconnect();root._observer=observer;observer.observe(chart);
}
