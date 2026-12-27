"use strict";

const horizonLabels=[[1,"1 月"],[3,"3 月"],[6,"半年"],[12,"1 年"],[36,"3 年"],[60,"5 年"]];
const pct=v=>Number.isFinite(v)?(v>0?"+":"")+num(v)+"%":"—";
const signClass=v=>v>0?"gain":v<0?"loss":"";
const amount=v=>v>=1e8?num(v/1e8)+" 億":num(v);
function metricRow(items){
  const group=element("div",undefined,"indicators");
  for(const [label,value,note,sign] of items){
    const node=kpi(label,value,note);
    if(signClass(sign))node.querySelector("strong").classList.add(signClass(sign));
    group.append(node);
  }
  return group;
}
function sectionTitle(title,english){
  const h=element("h2",title);
  h.append(element("small",english,"caption"));
  return h;
}
function chartNote(parent,lines,source){
  const note=element("div",undefined,"chart-note");
  note.append(element("strong","資料解讀"),element("p",lines.join("")));
  if(source)note.append(element("small",source));
  parent.append(note);
}
function chartContext(node,key,d){
  const o=d.overview,sector=d.industry||{},pe=d.model.multiples?.pe;
  const refs={
    "三情境預測區間":["Scenario ranges","比較各期價格假設",d.selected.length+" 個期間有情境資料。","價格上下限依賴模型假設，不代表漲跌機率。"],
    "預測與實際":["Forecast review","核對預測偏差",(d.performance?.recent||[]).length+" 筆到期紀錄可供檢視。","不同模型或期間應分別比較。"],
    "法人買賣超":["Institutional flows","觀察淨買賣方向","已記錄 "+d.flows.length+" 個觀測日。","觀測日之間可能缺資料，不能視為連續累積買賣超。"],
    "ETF 持股矩形圖":["Fund holdings","了解持股集中程度","快照列出 "+Object.keys(d.holdings).length+" 檔持股。","請依揭露權重判讀，面積不含缺漏部位。"],
    "本益比河流圖":["P/E bands","檢視目前估值位置",pe?.percentile==null?"缺少足夠可比月份。":"目前本益比位於歷史第 "+num(pe.percentile)+" 百分位。","歷史區間無法保證未來估值。"],
    "營收與 EPS 成長":["Revenue & EPS","追蹤成長變化","快照涵蓋 "+d.growth.length+" 筆營收與 EPS 觀測。","請比較相同單位與財報期間。"],
    "同業比較雷達":["Peer comparison","比較同業相對位置","本次有 "+(sector.peers||[]).length+" 筆同業資料。","數字高低需搭配指標定義判斷。"],
    "產業週期與供應鏈":["Industry & supply chain","檢視週期與關係證據","產業週期為「"+sector.cycle+"」。","歷史公告無法證明目前訂單狀態。"]
  };
  const [en,purpose,...lines]=refs[key];
  node.prepend(sectionTitle(key,en),element("small",purpose+" · 研究日 "+d.date));
  chartNote(node,lines,"本機研究快照 · "+(o.source||"各項原始來源見報告末節"));
}
function marketOverview(item,d){
  const o=d.overview,index=d.type==="指數",fund=d.type==="ETF",v=o.valuation;
  const box=element("section",undefined,"card overview-head");
  const top=element("div",undefined,"row heading");
  top.append(element("strong",item.key+"　"+d.type+" · "+o.timezone),
    element("small","快照 "+formatStamp(item.stamp)+" · 報告 v"+d.reportVersion+" · 評分 "+(d.scoreVersion==="legacy"?"舊版":d.scoreVersion)));
  const quote=element("div",undefined,"quote-strip");
  const lead=element("div");
  lead.append(element("small",index?"指數收盤 · 點":"收盤 · "+d.currency),
    element("strong",num(d.price)),element("span",pct(o.change),signClass(o.change)),
    element("small",(d.quoteDate||"報價日期未知")+(o.previous?"　前一交易日 "+o.previous:"　缺少可比日線")));
  quote.append(lead,metricRow([
    ["市場趨勢",o.trend||"未評估",o.end?"日線至 "+o.end:"日線不足"],
    ["研究評分",d.score==null?"未評估":num(d.score)+" / 100",index?"指數不套用公司評分":"涵蓋 "+num(d.coverage)+"%"],
    ["30 日情緒",d.mood==null?"樣本不足":(d.mood>0?"+":"")+num(d.mood),d.count+" 筆有效事件"],
    ["90 日重大事件",d.events.length+" 則","L3 · "+d.events.filter(e=>e.level==="L3").length+" 則"]
  ]));
  box.append(top,quote);
  const returns=element("div"),row=element("div",undefined,"row heading");
  const selector=element("select");
  selector.setAttribute("aria-label","報酬口徑");
  selector.append(new Option(index?"指數點位報酬":"價格報酬","close"));
  if(!index)selector.append(new Option("還原報酬（含息近似）","adjusted"));
  top.append(button("怎麼看？",()=>academy.open(index?"index":fund?"fund":"stock",item),"quiet"));
  function renderReturns(){
    const values=o.returns[selector.value]||{};
    returns.replaceChildren(metricRow([["7","7 天"],["30","30 天"],["90","90 天"],["ytd","今年以來"],["year","近一年"]]
      .map(([k,l])=>[l,pct(values[k]?.value),values[k]?"自 "+values[k].start:"無可比基期",values[k]?.value])));
    returns.append(element("small","截至 "+(d.quoteDate||"未知")+" · 日曆天回推，取基期當天或之前最近交易日。"+
      (selector.value==="adjusted"?"依來源還原價估算，非經核證的總報酬。":index?"不含成分股配息。":"以來源收盤比較，不計配息。")));
  }
  selector.onchange=renderReturns;renderReturns();
  row.append(sectionTitle("期間報酬","Returns"),selector);
  box.append(row,returns);
  const riskBasis=(o.rangeStart&&o.riskDays)?o.rangeStart+" 起 · "+o.riskDays+" 日":"資料不足";
  const other=[
    ["52 週低點／高點",o.range?o.range.map(num).join(" – "):"—",o.range?d.currency+" · 盤中高低":"需完整高低價及基期"],
    ["年化波動率",Number.isFinite(o.volatility)?num(o.volatility)+"%":"—",riskBasis],
    ["最大回撤",pct(o.drawdown),riskBasis,o.drawdown]
  ];
  if(!index){
    other.push([fund?"基金資產規模":"市值",v.size?amount(v.size[0])+" "+d.currency:"—",
      v.size?v.size[1]+" · "+v.size[2]:fund?"缺同日淨值與單位數":"缺同日流通股數"]);
    if(!fund)other.push(["本益比",v.pe?num(v.pe[0])+" 倍":"—",v.pe?.[1]||"缺同日估值"],
      ["殖利率",v.yield?num(v.yield[0])+"%":"—",v.yield?.[1]||"缺同日資料"]);
    else other.push(["追蹤指數",d.model.index||"未取得","基金資料"]);
  }
  box.append(metricRow(other),element("small","風險統計取最近 52 週可用"+(index?"點位":"還原價")+"，至少 21 筆。報酬標準差按 252 個交易日年化。"));
  return box;
}
function historyView(item,d){
  const card=element("section",undefined,"card history-card"),o=d.overview;
  const header=element("div",undefined,"row heading"),tabs=element("div",undefined,"periods");
  header.append(sectionTitle("技術走勢與下行風險","Price & downside risk"),tabs);
  const controls=element("div",undefined,"row chart-controls"),mode=element("select"),basis=element("select");
  mode.setAttribute("aria-label","走勢圖類型");
  mode.append(new Option("整合技術圖","study"),new Option("收盤走勢","line"),new Option("日 K 與成交量","candle"));
  basis.setAttribute("aria-label","價格口徑");
  basis.append(new Option(d.type==="指數"?"指數點位":"來源收盤價","close"));
  if(d.type!=="指數")basis.append(new Option("還原價","adjusted"));
  if(d.type!=="指數")basis.value="adjusted";
  const hidden=new Set(optionalStudies),tools=element("div");
  studyControls(tools,hidden,draw);
  const comparison=relativeView(item,d,refresh);
  const zoom=button("放大",()=>{scale=Math.min(8,scale*2);draw();},"quiet");
  const reset=button("還原縮放",()=>{scale=1;draw();},"quiet");
  controls.append(mode,basis,zoom,reset,
    button("K 線怎麼看？",()=>academy.open("candle",item),"quiet"),
    button("指標怎麼看？",()=>academy.open("indicator",item),"quiet"));
  comparison.card.prepend(button("指數比較怎麼看？",()=>academy.open("index",item),"quiet"));
  const shift=element("input"),pan=element("label","檢視區段　");
  shift.type="range";shift.dir="rtl";shift.min="0";shift.step="1";shift.value="0";shift.oninput=draw;
  pan.append(shift);pan.hidden=true;controls.append(pan);
  const area=element("div",undefined,"history-body");
  let months=3,seq=0,scale=1,result;
  function draw(){
    area.replaceChildren();zoom.disabled=scale===8||!result?.rows.length;reset.disabled=scale===1;
    pan.hidden=scale===1;
    card.readingFact=null;
    if(!result?.rows.length){
      area.append(element("p",d.quality.blocks.join("、")||"沒有可用行情。","quality-warn"));return;
    }
    const size=Math.ceil(result.rows.length/scale),limit=result.rows.length-size;
    shift.max=String(limit);
    const start=Math.max(0,limit-Number(shift.value));
    const rows=result.rows.slice(start,start+size),first=rows[0],last=rows.at(-1);
    shift.setAttribute("aria-valuetext",first[0]+" 至 "+last[0]);
    const move=rows.length>1?100*(last[4]/first[4]-1):null,adjusted=basis.value==="adjusted";
    const info=element("div",undefined,"row");
    info.append(element("strong",first[0]+" — "+last[0]),element("span",rows.length+" 個交易日"),
      element("strong",pct(move),signClass(move)));
    area.append(info);
    if(result.partial)area.append(element("small","未涵蓋完整期間，要求自 "+result.start+" 起。","quality-warn"));
    if(d.quality.blocks.length)area.append(element("p","歷史資料截至 "+last[0]+"，尚未對齊 "+d.quoteDate+" 官方報價。最新分析暫停。","quality-warn"));
    const plot=element("div",undefined,mode.value==="line"?"plot":"explorer");
    tools.hidden=mode.value!=="study";
    if(mode.value==="study")studyChart(plot,rows,result.technical.slice(start,start+size),hidden,d.currency);
    else if(mode.value==="line")priceChart(plot,{...d,prices:rows.map(r=>[r[0],r[4]])});
    else candles(plot,{...d,market:item.key.slice(0,2),candles:rows},rows.length);
    area.append(plot);
    const ref=element("small",undefined,"history-ref");
    const citation=o.source||d.source||"來源詳見報告";
    if((o.source||d.source)&&Number.isFinite(last[4])&&last[0])
      card.readingFact="歷史資料 · "+basis.selectedOptions[0].text+" "+num(last[4])+" "+
        (d.type==="指數"?"點":d.currency)+" · "+last[0]+" · 來源 "+citation;
    ref.append(o.link?referenceLink(o.link,citation+" ↗"):document.createTextNode(citation),
      document.createTextNode(" · "+basis.selectedOptions[0].text+" · "+d.currency+
      " · "+o.timezone+" · ← → 逐日查閱"+(scale>1?" · 放大區間 ×"+scale:"")));
    area.append(ref);
    for(const supplement of o.backfills||[])if(supplement.date>=first[0]&&supplement.date<=last[0])
      area.append(referenceLink(supplement.url,supplement.date+" · 臺灣證券交易所補取日線 ↗"));
    const changes=result.actions.filter(a=>a.date>=first[0]&&a.date<=last[0]);
    if(changes.length){
      const events=element("details");
      events.append(element("summary","期間內配息與分割 · "+changes.length+" 筆"));
      for(const a of changes)events.append(element("p",a.date+" · "+(a.kind==="splits"?"分割 ":"配息 ")+(a.value??"待確認")));
      area.append(events);
    }
    chartNote(area,[move==null?"僅有一筆觀測，無法比較期間變動。":"由 "+num(first[4])+" 至 "+num(last[4])+"，期間"+(move>0?"上升":move<0?"下跌":"持平")+" "+num(Math.abs(move))+"%。",
      adjusted?"開高低收依同日還原因子同比例調整，成交量保留原始單位。":d.type==="指數"?"點位變動不含配息。":"價格報酬未計配息，遇分割請確認來源口徑或切換還原價。"]);
  }
  async function refresh(){
    const id=++seq;
    result=null;scale=1;pan.hidden=true;shift.value="0";zoom.disabled=reset.disabled=true;
    for(const b of tabs.children)b.setAttribute("aria-pressed",String(+b.value===months));
    area.replaceChildren(element("p","載入歷史資料…","muted"));
    comparison.body.textContent="正在對齊共同交易日…";
    try{
      const next=await request("/api/series/"+item.key+"/"+item.stamp+"?months="+months+"&basis="+basis.value+"&"+comparison.params());
      if(id!==seq)return;
      result=next;draw();comparison.draw(result.relative);
    }catch(e){if(id===seq){area.replaceChildren(element("p",e.message,"error"));comparison.body.textContent="比較暫停";}}
  }
  for(const [m,name] of horizonLabels){
    const b=button(name,()=>{months=m;refresh();},"quiet");
    b.value=m;tabs.append(b);
  }
  basis.onchange=()=>{
    if(mode.value==="study"&&basis.value==="close"&&d.type!=="指數")mode.value="candle";
    tools.hidden=mode.value!=="study";refresh();
  };
  mode.onchange=()=>{
    tools.hidden=mode.value!=="study";
    if(mode.value==="study"&&basis.value!=="adjusted"&&d.type!=="指數"){basis.value="adjusted";refresh();}
    else if(result)draw();
  };
  tools.append(element("small","整合圖採還原價或指數點位。切換來源收盤價可檢視未還原日 K。"));
  card.append(header,controls,tools,area);refresh();return [card,comparison.card];
}
function insights(item,d){
  const p=panel("研究摘要"),o=d.overview;
  p.append(element("small",o.ai.length?"AI 引用 · 待核實":"快照規則解讀 · 未使用 AI 生成"));
  if(o.ai.length)for(const text of o.ai)p.append(element("p",text));
  else{
    const growth=d.growth.find(r=>r.metric==="revenue"&&r.basis==="單季"&&Number.isFinite(r.yoy));
    p.append(element("p",d.type==="ETF"?(d.model.complete?"持股揭露完整。":"持股資料缺漏或日期不符，整體集中度待核。"):
      d.type==="指數"?"以點位觀察指數，未套用個股財務估值。":growth?growth.period+" 單季營收年增 "+pct(growth.yoy)+"。":"缺少可比單季營收。"),
      element("p",d.count<5?"近 30 日事件樣本不足，無法評估情緒。":"近 30 日有 "+d.count+" 件有效事件，情緒指數 "+num(d.mood)+"。"));
  }
  const critical=d.events.filter(e=>e.level==="L3").length;
  const warning=d.quality.blocks.length?"行情待核對":critical?"有 "+critical+" 則 L3 事件待追蹤":
    d.events.length?"留意 L2 事件":"未取得重大事件";
  p.append(element("p","風險提示 · "+warning,"quality-warn"),element("h3","近期重要事件"));
  if(!d.events.length)p.append(element("p","目前沒有 L2 或 L3 事件。","muted"));
  for(const e of d.events.slice(0,3)){
    const line=element("div",undefined,"event");
    line.append(element("small",[e.level,e.date,e.source].filter(Boolean).join(" · ")),referenceLink(e.url,e.title));
    p.append(line);
  }
  const more=link(item,"查看全部事件 ↗");more.href+=d.reportVersion>=3?"#s9":"#s4";more.className="quiet";p.append(more);
  return p;
}
function fold(label,render){
  const box=element("details",undefined,"card board-fold");
  box.append(element("summary",label));
  box.ontoggle=()=>{
    if(box.open&&box.children.length===1){
      try{box.append(render());setControls();}catch(error){box.append(element("p",error.message,"error"));}
    }
  };
  return box;
}
function researchBoard(item,d){
  const board=element("div",undefined,"research-board");
  board.chartContext=d.chartContext;
  const grid=element("div",undefined,"desk-grid");
  const [history,relative]=historyView(item,d);
  grid.append(relative,insights(item,d));
  if(d.type!=="指數")grid.append(modelPanel(item,d),riskPanel(d));
  else grid.append(riskPanel(d),...assetCharts(d));
  function part(node,id,title,fact){
    node.dataset.section=id;node.dataset.heading=title;
    if(fact)node.readingFact=fact;
    board.append(node);
  }
  const source=d.overview.source||d.source;
  const unit=d.type==="指數"?"點":d.currency;
  const fact=(name,value,unit,date,from)=>Number.isFinite(value)&&unit&&date&&from?
    "快照事實 · "+name+" "+num(value)+" "+unit+" · "+date+" · 來源 "+from:null;
  const snapshotName="本機研究快照 "+item.key+" / "+item.stamp;
  part(marketOverview(item,d),"summary","核心指標",fact("收盤",d.price,unit,d.quoteDate,source));
  part(sourceHealth(item,d),"health","資料健康中心",
    fact("列入核對的資料來源",d.quality.sources.length,"項",d.date,snapshotName));
  part(history,"history","技術走勢與下行風險");
  if(d.type!=="指數"){
    const profile=element("div",undefined,"profile-grid");profile.append(...assetCharts(d,item.key));
    const r=d.growth.filter(row=>Number.isFinite(row.value)&&row.source&&row.unit&&row.period)
      .sort((a,b)=>String(b.period).localeCompare(String(a.period)))[0];
    part(profile,"profile",d.type==="ETF"?"基金結構":"公司基本面",
      r&&fact(r.basis+(r.metric==="eps"?" EPS":"營收"),r.value,r.unit,r.period,r.source));
  }
  const eventCount=fact("重大事件",d.events.length,"則",d.date,snapshotName);
  part(grid,"risk","比較、事件與風險",(eventCount||"資料缺口 · 重大事件未標明日期或來源")+"。AI 引用與規則解讀屬推論，須另行核實。");
  part(moodPanel(d),"mood","市場情緒與樣本",fact("30 日有效事件",d.count,"筆",d.date,snapshotName));
  part(projectionPanel(d),"projection","情境預測","未來情境預測 · 預估價格與報酬並非已發生的事實。");
  part(scorePanel(d),"score","評分與限制","研究推論 · 評分依模型與資料涵蓋率而定，不能視為上漲機率。");
  part(analyticsPanel(item,d),"analytics","進階研究與樣本外驗證");
  part(fold("進階圖表與產業研究",()=>explorer(item,d)),"industry","進階圖表與產業研究");
  const watch=element("div",undefined,"row switches");
  for(const code of watches){
    const r=latestItems().find(v=>codeOf(v)===code);
    const b=button(code,()=>{
      if(r){researchContext.choose(r.key);drawOverview();}else location.hash="watch";
    },"quiet");
    b.title=r?quote(r.latest):"尚未研究";b.setAttribute("aria-pressed",String(item.key===r?.key));watch.append(b);
  }
  if(watches.length){watch.prepend(element("small","自選快切"));board.prepend(watch);}
  return board;
}
