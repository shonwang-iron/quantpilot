"use strict";
// The two deferred scripts share one page and the UI's request/element helpers.
let watches = [], selected = new Set(), revision = null, failed = [], reportLimit = 20;
let overviewVersion = 0, compareVersion = 0, range = 63;
const pages = {overview:"研究總覽", watch:"自選與批次", archive:"研究報告", compare:"歷史比較", assistant:"AI 分析"};
const pageKey = () => Object.hasOwn(pages, location.hash.slice(1)) ? location.hash.slice(1) : "overview";
const codeOf = item => item.key.slice(3);
const num = value => Number.isFinite(value) ? value.toLocaleString("zh-TW",{maximumFractionDigits:2}) : "—";
const latestItems = () => reportItems.filter(v=>v.latest);
const symbolName = item => item.name === item.key ? item.key : codeOf(item) + "　" + item.name;
const archived = key => reportItems.filter(r=>r.key===key);
function button(label, click, cls="secondary") {
  const b=element("button",label,cls); b.type="button"; b.addEventListener("click",click); return b;
}
function link(item, title="開啟報告 ↗") {
  const a=element("a",title,"button"); a.href=item.url; a.target="_blank"; a.rel="noopener"; return a;
}
function updateButton(code) {
  const b=button("重新研究",()=>runSymbols([code],false),"secondary run");
  b.title="只更新公開資料，不呼叫付費 AI";
  return b;
}
function favorite(code) {
  const has = watches.includes(code);
  const b=button(has?"★ 已自選":"☆ 加入自選",()=>changeWatch(code,has?"remove":"add"));
  b.setAttribute("aria-pressed",String(has)); return b;
}
function setOptions(select, pairs, value) {
  select.replaceChildren(...pairs.map(([id,label])=>new Option(label,id)));
  if (pairs.some(([id])=>id===value)) select.value=value;
}
function navigate(scroll=true) {
  const page=pageKey();
  $("title").textContent=pages[page];
  document.querySelectorAll("#nav a").forEach(a=>a.setAttribute("aria-current",a.hash==="#"+page?"page":"false"));
  document.querySelectorAll(".view").forEach(v=>v.hidden=v.id!==(page==="assistant"?"archive":page));
  $("archive-title").textContent=page==="assistant"?"選擇要交給 AI 分析的報告":"所有報告";
  $("manual").hidden=page!=="assistant" || !target;
  $("pending-section").hidden=!["overview","assistant"].includes(page)||!$("pending").childElementCount;
  if(page==="overview") drawOverview();
  if(page==="compare") drawCompare();
  if(page==="watch") drawWatch();
  if(page==="archive"||page==="assistant") drawArchive();
  if(scroll)window.scrollTo(0,0);
}
async function changeWatch(symbol,action) {
  try {
    showError("");
    watches=await request("/api/watchlist",{action,symbol});
    if(action==="remove") selected.delete(symbol);
    $("symbol").value="";
    renderDesk();
  } catch(error) {showError(error.message);}
}
function drawWatch() {
  const root=$("watch-rows"); root.replaceChildren();
  if(!watches.length) root.append(element("p","還沒有自選股。可在上方加入代號，或直接在下方批次輸入。","muted"));
  for(const code of watches) {
    const r=latestItems().find(x=>codeOf(x)===code), row=element("div",undefined,"entry");
    const label=element("label",undefined,"check"), box=element("input");
    box.type="checkbox"; box.checked=selected.has(code);
    box.onchange=()=>{if(box.checked) selected.add(code);else selected.delete(code);watchCount();};
    label.append(box,document.createTextNode(r?symbolName(r):code));
    const actions=element("div",undefined,"row");
    if(r) actions.append(element("small",quote(r.latest)),link(r));
    actions.append(updateButton(code),button("移除",()=>changeWatch(code,"remove"),"quiet"));
    row.append(label,actions); root.append(row);
  }
  watchCount();setControls();
}
function quote(data) {
  return data.price==null?"尚無行情":data.currency+" "+num(data.price)+" · "+(data.quoteDate||"日期未知");
}
function watchCount() {
  $("watch-count").textContent="已選 "+selected.size+" / "+watches.length+" 檔";
  $("select-all").checked=!!watches.length&&selected.size===watches.length;
  $("select-all").indeterminate=selected.size>0&&selected.size<watches.length;
}
function runSymbols(values,ai) {
  const symbols=[...new Set(values.map(s=>s.trim().toUpperCase().replace(/\.(TW|US)$/,"")).filter(Boolean))];
  if(!symbols.length){showError("請勾選自選股或輸入至少一個代號。");return;}
  if(ai&&!confirm("為 "+symbols.length+" 檔標的啟用可能收費的 AI 網路研究？"))return;
  action("/api/batch",{symbols,ai});
}
function jobProgress(status) {
  $("progress").hidden=status.phase==="idle";
  $("batch-ai").disabled=!status.ai_available||status.phase==="running";
  $("batch-ai").parentElement.title=status.ai_available?"":"尚未設定 OPENAI_API_KEY";
  const states={running:"執行中",done:"完成",failed:"失敗",cancelled:"已取消",waiting:"等待"};
  const tasks=status.tasks||[];
  failed=tasks.filter(t=>t.state==="failed").map(t=>t.query);
  $("retry").hidden=!failed.length;
  const signature=JSON.stringify(tasks);
  if($("tasks").dataset.signature!==signature){
    $("tasks").dataset.signature=signature;
    $("tasks").replaceChildren(...tasks.map(t=>element("small",t.query+" · "+states[t.state]+(t.limited?"（部分來源缺失）":""),"tag "+t.state)));
  }
  $("cancel").hidden=status.phase!=="running";
  if(!$("log-box").dataset.touched) $("log-box").open=status.phase==="running";
}
function drawArchive() {
  const root=$("reports"), filter=$("filter").value, q=$("search").value.trim().toLowerCase();
  const items=reportItems.filter(r=>[r.key,r.name,formatStamp(r.stamp),formatStamp(r.stamp).replaceAll("/","-")].join(" ").toLowerCase().includes(q)
    && r.key.startsWith($("market").value) && (!filter||filter==="latest"&&r.latest||
        filter==="manual"&&r.has_manual||filter==="favorite"&&watches.includes(codeOf(r))));
  root.replaceChildren();
  $("total").textContent=items.length+" 份";
  $("more").hidden=items.length<=reportLimit;
  if(!items.length)root.append(element("p","找不到符合條件的報告。","muted"));
  for(const item of items.slice(0,reportLimit)){
    const row=element("div",undefined,"entry"),info=element("div"),tools=element("div",undefined,"report-actions");
    info.append(element("strong",symbolName(item)),element("small",formatStamp(item.stamp)));
    tools.append(favorite(codeOf(item)), updateButton(codeOf(item)),
      button(item.has_manual?"手動 AI 分析 · 已儲存":"手動 AI 分析",()=>openManual(item)),link(item));
    row.append(info,tools);root.append(row);
  }
  setControls();
}
function renderDesk() {
  const pairs=latestItems().map(i=>[i.key,symbolName(i)]);
  const old=$("instrument").value;
  setOptions($("instrument"),pairs,old);
  const counts=new Map();
  for(const item of reportItems)counts.set(item.key,(counts.get(item.key)||0)+1);
  const available=pairs.filter(([key])=>counts.get(key)>1);
  setOptions($("compare-key"),available,$("compare-key").value);
  compareOptions(true);
  if(!pairs.length)$("launch").hidden=false;
  navigate(false);
}
function compareOptions(keep=false) {
  const rows=archived($("compare-key").value);
  const pairs=rows.map(r=>[r.stamp,formatStamp(r.stamp)]);
  setOptions($("older"),pairs,keep&&$("older").value||rows[1]?.stamp);
  setOptions($("newer"),pairs,keep&&$("newer").value||rows[0]?.stamp);
}
function snapshot(item){return request("/api/snapshot/"+item.key+"/"+item.stamp);}
function panel(title) {
  const p=element("section",undefined,"card");p.append(element("h2",title));return p;
}
function kv(root,name,value) {
  const row=element("div",undefined,"pair");
  row.append(element("span",name), element("strong",value));root.append(row);
}
function kpi(title,value,note) {
  const tile=element("div",undefined,"kpi");
  tile.append(element("small",title),element("strong",value),element("small",note));return tile;
}
function band(row) {return row&&row.every(Number.isFinite)?num(row[0])+"% ～ "+num(row[1])+"%":"—";}
const cases={Bull:"樂觀",Base:"基準",Bear:"悲觀"};
function sourceHealth(item, data) {
  const q=data.quality, section=element("section",undefined,"card health");
  const flagged=q.sources.filter(s=>s.status!=="已取得").length;
  const top=element("div",undefined,"row heading");
  top.append(element("h2","資料健康中心"),
    element("span",flagged ? flagged+" 項來源需留意" : "各來源已有資料","quality-state"));
  section.append(top,element("p",q.reason+" · 基準日 "+(q.date||"未知")+" · 日線截至 "+(q.historyDate||"未知"),"muted"));
  if(q.retry) section.append(element("p","本次只更新 "+q.retry.name+"，其他公開資料沿用前次快照。"));
  if(q.legacy) section.append(element("small","舊版快照依研究當日檢查。未使用 AI 且保留原始新聞時，情緒依新版規則重算。原報告與評分不變。","muted"));
  if(q.intraday) section.append(element("p","盤中參考 "+num(q.intraday.price)+" "+data.currency+" · "+q.intraday.date));
  if(q.blocks.length) section.append(element("p","技術與情境暫停 · "+q.blocks.join("、"),"quality-block"));
  if(q.warnings.length) section.append(element("p",q.warnings.join("。"),"quality-warn"));
  const details=element("details"), summary=element("summary","檢視 "+q.sources.length+" 個資料來源與重試選項");
  details.append(summary,element("p","顯示研究時取得的資料。重試僅更新所選來源，成功後另存快照，不會使用付費 AI。","muted"));
  for(const s of [...q.sources].sort((a,b)=>Number(a.status==="已取得")-Number(b.status==="已取得"))){
    const row=element("div",undefined,"health-source");
    row.append(element("strong",s.name),element("span",s.status,s.status==="已取得"?"quality-state":"quality-warn"),
      element("span",s.date||"日期未知"),element("span","影響 · "+s.impact,"muted"));
    if(s.retry) {
      const retry=button("重新取得",()=>action("/api/retry-source",{key:item.key,stamp:item.stamp,source:s.id}),"secondary run");
      retry.setAttribute("aria-label","重新取得 "+s.name);
      row.append(retry);
    }
    if(s.detail) row.append(element("small",s.detail,"quality-note"));
    details.append(row);
  }
  section.append(details);
  return section;
}
function moodPanel(data) {
  const section=panel("市場情緒與樣本"), mood=data.moodDetail;
  const tabs=element("div",undefined,"periods"), view=element("div");
  section.append(tabs,view);
  function display(days) {
    for(const b of tabs.children) b.setAttribute("aria-pressed",String(b.value===days));
    const w=mood.windows?.[days], h=mood.heat?.[days];
    view.replaceChildren();
    if(!w?.channels||!h){view.append(element("p","快照缺少來源分類，請更新研究。","muted"));return;}
    const score=w.index==null?"未評估":num(w.index)+" · "+w.label;
    view.append(element("h3",score+"　"+w.reliability),
      element("p",h.reports+" 則報導 → "+h.count+" 件事件 → "+w.count+" 筆有效樣本","muted"));
    if(h.first) view.append(element("small",h.first+" 至 "+h.last+" · 有事件的天數 "+h.days+" 天","muted"));
    if(w.effective_pct!=null) kv(view,"有效率",num(w.effective_pct)+"%");
    if(w.concentration!=null) kv(view,"最大來源 · "+w.top_source,num(w.concentration)+"%");
    if(w.count){
      const bar=element("div",undefined,"mood-bar");
      for(const k of ["正向","中性","負向"]){
        const part=element("span");
        part.style.width=(100*w.counts[k]/w.count)+"%";
        bar.append(part);
      }
      view.append(bar,element("small",Object.entries(w.counts).map(([k,v])=>k+" "+v+" 筆").join("　")));
    }
    for(const [name,c] of Object.entries(w.channels)) kv(view,name+" · "+c.count+" 筆",c.index==null?"未評估":num(c.index));
    if(days==="7") for(const note of mood.signals||[]) view.append(element("p",note,"muted"));
    view.append(element("small","指數 −100 至 +100，每件事件等權，未滿 5 筆不評估。情緒無法直接預測股價。","muted"));
  }
  for(const days of ["7","30","90"]){
    const b=button(days+" 日",()=>display(days),"quiet"); b.value=days; tabs.append(b);
  }
  display("30");
  return section;
}
async function drawOverview() {
  const root=$("overview-content"), actions=$("overview-actions"), id=++overviewVersion;
  const item=latestItems().find(v=>v.key===$("instrument").value);
  actions.replaceChildren(); $("instrument").hidden=!item;
  if(!item){root.replaceChildren(element("p","輸入股票或 ETF 代號，完成第一份研究後即可查看總覽。","card"));return;}
  actions.append(favorite(codeOf(item)),updateButton(codeOf(item)),button("手動 AI 分析",()=>openManual(item)),link(item));
  setControls();
  try {
    const data=await snapshot(item);
    if(id!==overviewVersion)return;
    const metrics=element("div",undefined,"metrics");
    metrics.append(kpi("收盤價 · "+data.currency,num(data.price),data.quoteDate||"行情日期未知"),
      kpi("研究評分",data.score==null?"未完整評分":num(data.score)+" / 100","評分涵蓋率 "+num(data.coverage)+"%"),
      kpi("30 日情緒",data.mood==null?"樣本不足":num(data.mood),data.count+" 筆有效樣本"),
      kpi("90 日重大事件",data.events.length+" 則","L3 · "+data.events.filter(e=>e.level==="L3").length+" 則"));
    const grid=element("div",undefined,"desk-grid"), chart=panel("歷史收盤價"), side=panel("自選股");
    const periods=element("div",undefined,"periods"), plot=element("div",undefined,"plot");
    const spans=[[21,"1 月"],[63,"3 月"],[126,"半年"],[252,"1 年"]];
    for (const [days,name] of spans) periods.append(button(name,()=>{range=days;replot();},"quiet"));
    function replot(){
      [...periods.children].forEach((b,i)=>b.setAttribute("aria-pressed",String(range===spans[i][0])));
      priceChart(plot,data,range);
    }
    chart.firstChild.append(periods);chart.append(plot);replot();
    if(!watches.length)side.append(element("p","加入自選後可在這裡切換標的，或一次更新多檔。","muted"));
    const list=element("div",undefined,"watch-mini");
    for(const code of watches){
      const r=latestItems().find(v=>codeOf(v)===code);
      const b=button(r?symbolName(r):code,()=>{
        if(r){$("instrument").value=r.key;drawOverview();}
        else location.hash="watch";
      },"quiet");
      b.append(element("small",r?quote(r.latest):"尚未研究"));list.append(b);
    }
    side.append(list,button("管理自選與批次 →",()=>{location.hash="watch";},"quiet"));
    const events=panel("重大事件"), forecast=panel("12 個月情境");
    if(!data.events.length)events.append(element("p","此快照沒有 L2 或 L3 事件。","muted"));
    for(const e of data.events.slice(0,5)){
      const article=element("div",undefined,"event");
      article.append(element("small",[e.level,e.date,e.source||"來源未標示",e.tier,e.mentions+" 則報導"].filter(Boolean).join(" · ")),element("div",e.title));
      events.append(article);
    }
    const detail=link(item,"查看全部事件 →");detail.href+="#s4";detail.className="quiet";events.append(detail);
    for(const [key,name] of Object.entries(cases))kv(forecast,name,band(data.bands[key]));
    forecast.append(element("p",(data.method||"暫無資料")+"。報酬區間為假設，非保證。","muted"));
    for(const [k,v] of Object.entries(data.tech))kv(forecast,k,v||"—");
    grid.append(chart,side,events,moodPanel(data),forecast);
    const info=element("p",item.key+" · "+data.type+"　研究快照 "+formatStamp(item.stamp)+"　來源警告 "+data.limitations+" 項，詳見報告第 18 節","muted");
    root.replaceChildren(info,metrics,sourceHealth(item,data),grid);
    setControls();
  }catch(error){if(id===overviewVersion)root.replaceChildren(element("p",error.message,"error"));}
}
function priceChart(plot,data,days) {
  const rows=data.prices.slice(-days);
  plot.replaceChildren();
  if(rows.length<2){plot.append(element("p","歷史行情不足。","muted"));return;}
  const width=window.innerWidth<590?340:700, height=245;
  const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
  svg.setAttribute("viewBox","0 0 "+width+" "+height);
  svg.setAttribute("aria-label","收盤價走勢，左右鍵查閱每日資料");
  svg.setAttribute("tabindex","0");
  function shape(tag,attrs,label){
    const node=document.createElementNS(svg.namespaceURI,tag);
    Object.entries(attrs).forEach(([k,v])=>node.setAttribute(k,v));
    if(label!==undefined)node.textContent=label;
    svg.append(node);return node;
  }
  const prices=rows.map(p=>p[1]), low=Math.min(...prices), high=Math.max(...prices), span=high-low||1;
  const x=i=>58+i*(width-72)/(rows.length-1),y=v=>205-185*(v-low)/span;
  for(let i=0;i<5;i++){
    const v=low+span*i/4;
    shape("line",{x1:58,x2:width-12,y1:y(v),y2:y(v),stroke:"var(--line)"});
    shape("text",{x:52,y:y(v)+4,"text-anchor":"end"},num(v));
  }
  const path=prices.map((p,i)=>(i?"L":"M")+x(i)+" "+y(p)).join(" ");
  shape("path",{d:path+" L"+x(rows.length-1)+" 205 L58 205 Z",fill:"var(--accent)",opacity:".09"});
  shape("path",{d:path,stroke:"var(--accent)","stroke-width":2.5,fill:"none","stroke-linejoin":"round"});
  const ticks=width<490?2:4;
  for(let i=0;i<=ticks;i++){
    const n=Math.round(i*(rows.length-1)/ticks);
    shape("text",{x:x(n),y:231,"text-anchor":i===0?"start":i===ticks?"end":"middle"},rows[n][0].slice(5));
  }
  const cursor=shape("line",{y1:10,y2:205,stroke:"var(--accent)","stroke-dasharray":"4 3"});
  const dot=shape("circle",{r:5,fill:"var(--accent)",stroke:"var(--card)","stroke-width":2});
  const readout=element("strong");
  let index=rows.length-1;
  function show(i){
    index=Math.min(rows.length-1,Math.max(0,i));
    cursor.setAttribute("x1",x(index));cursor.setAttribute("x2",x(index));
    dot.setAttribute("cx",x(index));dot.setAttribute("cy",y(prices[index]));
    readout.textContent=rows[index][0]+"　"+data.currency+" "+num(prices[index]);
  }
  svg.onpointermove=e=>{const rect=svg.getBoundingClientRect();show(Math.round(((e.clientX-rect.left)*width/rect.width-58)/(width-72)*(rows.length-1)));};
  svg.onkeydown=e=>{if(["ArrowLeft","ArrowRight"].includes(e.key)){e.preventDefault();show(index+(e.key==="ArrowLeft"?-1:1));}};
  show(index);
  plot.append(readout,svg,element("small",rows[0][0]+" 至 "+rows.at(-1)[0]+" · "+rows.length+" 個交易日 · "+(data.source||"來源見報告")+" · 未還原收盤價"));
}
async function drawCompare(){
  const root=$("comparison"),id=++compareVersion;
  const items=archived($("compare-key").value);
  const pair=[$("older"),$("newer")].map(sel=>items.find(r=>r.stamp===sel.value));
  root.replaceChildren();
  if(!pair[0]||!pair[1]||pair[0].stamp>=pair[1].stamp){
    root.append(element("p",items.length?"請選擇兩份時間先後不同的報告。":"同一標的至少需要兩份研究。可從研究報告按「重新研究」。","muted"));
    return;
  }
  try {
    const [a,b]=await Promise.all(pair.map(snapshot));
    if(id!==compareVersion)return;
    if(a.currency!==b.currency) throw Error("兩期幣別不一致，無法直接比較。");
    const scroll=element("div",undefined,"scroll"),table=element("table");
    function row(name,before,after,delta="—"){
      const tr=element("tr");
      for(const cell of [name,before,after,delta]) {
        const td=element(table.rows.length?"td":"th");
        if(cell instanceof Node)td.append(cell);else td.textContent=cell??"—";
        tr.append(td);
      }
      table.append(tr);
    }
    function change(x,y,unit=""){
      if(!Number.isFinite(x)||!Number.isFinite(y))return "—";
      return (y>x?"+":"")+num(y-x)+unit;
    }
    row("指標",formatStamp(pair[0].stamp),formatStamp(pair[1].stamp),"變化");
    row("行情日期",a.quoteDate,b.quoteDate);
    for(const [k,name,u] of [["price","收盤價 · "+a.currency,""],["score","研究評分",""],["coverage","評分涵蓋率（%）"," 個百分點"],["mood","30 日情緒",""],["count","情緒有效樣本",""]])
      row(name,num(a[k]),num(b[k]),change(a[k],b[k],u));
    for(const key of Object.keys(a.tech))row(key,a.tech[key],b.tech[key]);
    for(const key of new Set([...Object.keys(a.metrics),...Object.keys(b.metrics)])){
      const x=a.metrics[key],y=b.metrics[key];
      const value=v=>v?num(v[0])+v[1]+" · "+(v[2]||"期間未知"):"—";
      row(key,value(x),value(y),x&&y&&x[1]===y[1]?change(x[0],y[0],x[1]==="%"?" 個百分點":x[1]):"—");
    }
    row("12 個月情境方法",a.method,b.method);
    for(const [k,label] of Object.entries(cases))row(label+"報酬區間",band(a.bands[k]),band(b.bands[k]));
    for(const key of new Set([...Object.keys(a.trends),...Object.keys(b.trends)]))row(key,a.trends[key],b.trends[key]);
    row("L2／L3 事件數",a.events.length,b.events.length,change(a.events.length,b.events.length));
    row("資料限制項數",a.limitations,b.limitations);
    row("原始報告",link(pair[0]),link(pair[1]));
    scroll.append(table);
    root.append(element("p","變化為較新值減較早值。財報請核對期間與單位，缺值以 — 表示。","muted"),scroll,
      element("h3","較新快照新增的重大事件"));
    const news=b.events.filter(e=>!a.events.some(old=>old.title===e.title));
    if(!news.length)root.append(element("p","兩份快照間未見新增重大事件。","muted"));
    for(const e of news)root.append(element("p",e.level+" · "+e.date+"　"+e.title));
  }catch(error){if(id===compareVersion)root.append(element("p",error.message,"error"));}
}
function initDesk(){
  try{document.documentElement.dataset.theme=localStorage.getItem("qp:theme")||"light";}catch{}
  $("theme").onclick=()=>{
    const root=document.documentElement;
    root.dataset.theme=root.dataset.theme==="dark"?"light":"dark";
    try{localStorage.setItem("qp:theme",root.dataset.theme);}catch{}
  };
  $("new-study").onclick=()=>{$("launch").hidden=false;$("query").focus();};
  $("hide-study").onclick=()=>{$("launch").hidden=true;};
  $("instrument").onchange=drawOverview;
  $("compare-key").onchange=()=>{compareOptions();drawCompare();};
  $("older").onchange=$("newer").onchange=drawCompare;
  for(const id of ["search","market","filter"])$(id).oninput=()=>{reportLimit=20;drawArchive();};
  $("more").onclick=()=>{reportLimit+=20;drawArchive();};
  $("watch-form").onsubmit=e=>{e.preventDefault();changeWatch($("symbol").value,"add");};
  $("select-all").onchange=()=>{selected=new Set($("select-all").checked?watches:[]);drawWatch();};
  $("batch-run").onclick=()=>runSymbols([...selected,...$("batch").value.split(/[\s,，、;；]+/)],$("batch-ai").checked);
  $("retry").onclick=()=>runSymbols(failed,$("batch-ai").checked);
  $("log-box").onclick=()=>{$("log-box").dataset.touched="1";};
  window.addEventListener("hashchange",navigate);
}
