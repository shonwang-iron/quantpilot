"use strict";
// The deferred scripts share one page and the UI's request/element helpers.
function calendarReviewPanel(review, confirmButton){
  const box=element("section",undefined,"card");
  const describe=day=>day?[day[0],day[1],day[2]&&day[2]+"–"+day[3]].filter(Boolean).join(" · "):"未涵蓋";
  box.append(element("h3","交易日曆核對 · "+review.before+" → "+review.after));
  if(review.start)box.append(element("p","核對期間 "+review.start+" 至 "+review.end+"（交易所當地時間）"));
  if(review.oldTarget||review.newTarget){
    const line=review.affectedOrders?"委託指定日":"預測到期日";
    box.append(element("p",line+"　"+(review.oldTarget||"未涵蓋")+" → "+(review.newTarget||"未涵蓋")));
    if(review.affectedOrders)box.append(element("p","交割日　"+(review.oldDue||"未涵蓋")+" → "+(review.newDue||"未涵蓋")));
  }
  if(review.changes.length)box.append(modelTable(["異動日期","原日曆","新日曆"],
    review.changes.map(r=>[r.date,describe(r.before),describe(r.after)])));
  if(review.affectedOrders?.length)box.append(modelTable(["受影響委託","訊號日","原指定日","原交割日"],
    review.affectedOrders.map(r=>[r.id,r.signal,r.target,r.due||"—"])));
  if(!review.compatible)box.append(element("p",review.reason+"。保留原始紀錄，暫停接續。","quality-warn"));
  else if(review.approved)box.append(element("p","已確認接續，保留原到期日。"));
  else box.append(element("p","核對期間的交易日與開收盤時間一致。確認後仍須手動核對行情。"),confirmButton);
  return box;
}

let watches = [], selected = new Set(), revision = null, failed = [], reportLimit = 20;
let overviewVersion = 0, compareVersion = 0;
const pages = {overview:"研究總覽", watch:"自選與批次", data:"資料管理中心", archive:"研究報告", compare:"歷史比較", assistant:"AI 分析", decision:"決策摘要", dashboard:"圖表中心", backtest:"策略回測", events:"事件研究", tracking:"預測追蹤中心", paper:"模擬交易", lab:"研究工具"};
// One context per browser history entry. Do not store editor content in URLs.
const route = () => location.hash.slice(1).split("?")[0];
const pageKey = () => Object.hasOwn(pages,route()) ? route() : "overview";
// Sidebar visibility is a browser preference. Routes and research snapshots live in history.
const deskNavigation=(()=>{
  let quoteRequest=0;
  function context(item,active={}){
    const id=++quoteRequest;
    const asset=$("desk-asset"), date=$("desk-date"), version=$("desk-version");
    asset.textContent=asset.title=item?item.key+(item.name&&item.name!==item.key?" "+item.name:""):"尚未選擇";
    date.textContent=item?.latest?.quoteDate||"—";
    const stamp=item?formatStamp(item.stamp):"";
    const short=active.version?"凍結 "+active.version.slice(0,10):item?.latest?"最新快照":"歷史快照";
    version.textContent=item?short+(active.version?"":" · "+stamp):"—";
    version.title=item?stamp+(active.version?" · 凍結 "+active.version:""):"";
    $("online-update").disabled=!item||busy||phase==="running";
    // Never borrow the latest quote date for an archived report.
    if(item&&!item.latest){
      snapshot(item).then(data=>{
        if(id===quoteRequest)date.textContent=data.quoteDate||"—";
      }).catch(()=>{if(id===quoteRequest)date.textContent="無法讀取";});
    }
  }
  function mark(page){
    const nav=$("nav");
    for(const link of nav.querySelectorAll("a")){
      const current=link.hash==="#"+page;
      link.setAttribute("aria-current",current?"page":"false");
      if(!current)continue;
      const group=link.closest("details");
      if(group)group.open=true;
      // Scroll only the navigation pane, never the report or a restored browser position.
      const bounds=nav.getBoundingClientRect(), rect=link.getBoundingClientRect();
      if(rect.top<bounds.top)nav.scrollTop+=rect.top-bounds.top-36;
      else if(rect.bottom>bounds.bottom)nav.scrollTop+=rect.bottom-bounds.bottom+4;
    }
  }
  function init(){
    const sidebar=$("sidebar"), toggle=$("menu-toggle"), key=storageKey("qp:sidebar");
    function display(open){
      sidebar.hidden=!open;
      toggle.setAttribute("aria-expanded",String(open));
      toggle.title=open?"收合功能選單":"展開功能選單";
      toggle.setAttribute("aria-label",toggle.title);
    }
    function change(open){
      display(open);
      preference=open?"open":"closed";
      try{localStorage.setItem(key,preference);}catch{}
      if(open){
        readingDesk.clearFilter();
        for(const group of $("nav").querySelectorAll("details"))group.open=true;
        mark(pageKey());
        $("nav").querySelector('[aria-current="page"]').focus({preventScroll:true});
      }else toggle.focus({preventScroll:true});
    }
    let preference;
    try{preference=localStorage.getItem(key);}catch{}
    const compact=window.matchMedia("(max-width:1090px)");
    display(!compact.matches&&preference!=="closed");
    compact.addEventListener("change",e=>{
      if(e.matches&&sidebar.contains(document.activeElement))toggle.focus();
      display(!e.matches&&preference!=="closed");
    });
    document.addEventListener("focusin",e=>{
      if(compact.matches&&!sidebar.hidden&&e.target!==toggle&&!sidebar.contains(e.target))display(false);
    });
    toggle.onclick=()=>change(sidebar.hidden);
    sidebar.addEventListener("keydown",e=>{
      if(e.key==="Escape"){e.preventDefault();change(false);}
    });
    sidebar.addEventListener("click",e=>{
      const link=e.target.closest("a");
      if(!link||e.defaultPrevented||e.ctrlKey||e.metaKey||e.shiftKey||e.altKey||e.button!==0)return;
      const focusTitle=()=>$("title").focus({preventScroll:true});
      if(location.hash===link.hash)focusTitle();
      else window.addEventListener("hashchange",focusTitle,{once:true});
      if(window.innerWidth<=1090)display(false);
    });
    $("online-update").onclick=()=>{
      const item=researchContext.current();
      if(!item||busy||phase==="running"||!$("context-notice").hidden)return;
      if(confirm("連網重新取得 "+item.key+" 的公開資料並另存研究快照？本次不使用付費 AI。"))
        runSymbols([codeOf(item)],false);
    };
    $("release-transfer").onclick=()=>{
      $("guide").close();
      if(pageKey()!=="data"){
        history.pushState({showTransfer:true,research:researchContext.value},"","#data");
        navigate();
      }
      if(!$("data").hidden){
        $("tr-card").open=true;
        $("tr-card").querySelector("summary").focus({preventScroll:true});
        $("tr-card").scrollIntoView({block:"start"});
      }
    };
  }
  return {init,mark,context};
})();
const researchContext = (()=>{
  let active={};
  const fields=["key","stamp","run","version","basis","study","strategy","term","extra","model",
    "kind","threshold","heat","window","proxy","event"];
  const current=()=>reportItems.find(i=>i.key===active.key&&i.stamp===active.stamp);
  function href(page,ctx=active){
    const query=new URLSearchParams();
    for(const k of fields)if(ctx[k])query.set(k,ctx[k]);
    return "#"+page+(query.size?"?"+query:"");
  }
  function select(item,patch={}){
    if(!item)return;
    const same=item.key===active.key&&item.stamp===active.stamp;
    active={...(same?active:{}),key:item.key,stamp:item.stamp,...patch};
    $("instrument").value=item.key;
    deskNavigation.context(item,active);
    const query=new URLSearchParams(location.hash.split("?")[1]);
    const section=query.get("section");
    let url=location.hash.includes("?")?href(pageKey()):location.href;
    if(section&&(!query.has("key")||query.get("key")===item.key))
      url+="&section="+encodeURIComponent(section);
    history.replaceState({research:active,showTransfer:pageKey()==="data"&&history.state?.showTransfer},"",url);
    readingDesk.sync(active);
    const label=$("context-label");
    label.hidden=!["dashboard","backtest","tracking","paper","decision","events"].includes(pageKey());
    label.textContent=[item.key,formatStamp(item.stamp),item.latest?"最新快照":"歷史快照",
      active.run?"回測 "+active.run.slice(0,10):"",active.version?"凍結 "+active.version.slice(0,10):"",
      active.basis?(active.basis==="close"?"預測採收盤價":"預測採還原報酬"):""].filter(Boolean).join(" · ");
  }
  function choose(key,patch){
    select(latestItems().find(i=>i.key===key),patch);
  }
  function sync(page){
    const params=new URLSearchParams(location.hash.split("?")[1]);
    const explicit=params.has("key");
    const previous=history.state?.research||active;
    const wanted=explicit?Object.fromEntries(fields.filter(k=>params.has(k)).map(k=>[k,params.get(k)])):previous;
    const latest=latestItems().find(i=>i.key===wanted.key);
    const item=wanted.stamp?archived(wanted.key).find(i=>i.stamp===wanted.stamp):latest;
    const notice=$("context-notice");
    notice.replaceChildren();notice.hidden=true;
    $("context-label").hidden=true;
    if(!reportItems.length){active={};deskNavigation.context(null);return true;}
    const target=item||latestItems()[0];
    let message="";
    if(explicit&&(!wanted.key||(wanted.basis&&!["close","adjusted"].includes(wanted.basis))))
      message="研究連結的標的或價格口徑無效。";
    else if(!item&&wanted.key)message="找不到指定的標的或快照，請重新選擇。";
    else if(!target.latest&&["overview","tracking","paper","events","data"].includes(page))
      message="此頁需使用最新快照。請確認後再切換版本。";
    else if(["backtest","dashboard","tracking","paper","events"].includes(page)&&
            !["股票","ETF"].includes(latestItems().find(i=>i.key===target.key)?.latest.type))
      message="此功能只支援股票與 ETF，請另選標的。";
    if(message){
      deskNavigation.context(null);
      notice.hidden=false;
      const picker=element("select");picker.setAttribute("aria-label","切換至可用的最新快照");
      setOptions(picker,[["","選擇最新研究"],...latestItems().filter(i=>["overview","data"].includes(page)||["股票","ETF"].includes(i.latest.type)).map(i=>[i.key,symbolName(i)])]);
      picker.onchange=()=>{if(picker.value)location.hash=href(page,{key:picker.value});};
      notice.append(element("p",(wanted.key||"")+" · "+message),picker);
      return false;
    }
    active={};
    select(target,wanted);
    return true;
  }
  return {select,choose,sync,current,href,get value(){return active;}};
})();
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
  const allowed=researchContext.sync(page);
  $("title").textContent=pages[page];
  $("overview-tutorial").hidden=page!=="overview";
  readingDesk.sync(allowed?researchContext.value:null,true);
  deskNavigation.mark(page);
  document.querySelectorAll(".view").forEach(v=>v.hidden=!allowed||v.id!==(page==="assistant"?"archive":page));
  $("archive-title").textContent=page==="assistant"?"選擇要交給 AI 分析的報告":"所有報告";
  $("manual").hidden=page!=="assistant" || !target || target.url!==researchContext.current()?.url;
  $("pending-section").hidden=!["overview","assistant"].includes(page)||!$("pending").childElementCount;
  if(!allowed){if(typeof linkedLab!=="undefined")linkedLab.close();if(scroll)window.scrollTo(0,0);return;}
  const ready=page==="overview"?drawOverview():null;
  if(page==="compare"){
    const key=researchContext.value.key;
    if($("compare-key").value!==key){$("compare-key").value=key;compareOptions();}
    drawCompare();
  }
  if(page==="watch") drawWatch();
  if(page==="data") dataHealth.load();
  if(page==="decision") decisionPage.load();
  if(page==="dashboard") dashboardPage();
  else if(typeof linkedLab!=="undefined")linkedLab.close();
  if(page==="backtest") btPage();
  if(page==="events") eventPage();
  if(page==="tracking") trackingPage();
  if(page==="paper") paperPage();
  if(page==="lab") drawLab();
  if(page==="archive"||page==="assistant") drawArchive();
  if(scroll)window.scrollTo(0,0);
  return ready;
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
function runSymbols(values,ai,scoreMonths) {
  const symbols=[...new Set(values.map(s=>s.trim().toUpperCase().replace(/\.(TW|US)$/,"")).filter(Boolean))];
  if(!symbols.length){showError("請勾選自選股或輸入至少一個代號。");return;}
  if(ai&&!confirm("為 "+symbols.length+" 檔標的啟用可能收費的 AI 網路研究？"))return;
  action("/api/batch",{symbols,ai,scoreMonths});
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
      button("怎麼看？",()=>academy.open("asset",item),"quiet"),
      button("決策摘要",()=>decisionPage.open(item)),button(item.has_manual?"手動 AI 分析 · 已儲存":"手動 AI 分析",()=>openManual(item)),link(item));
    row.append(info,tools);root.append(row);
  }
  setControls();
}
function renderDesk() {
  const pairs=latestItems().map(i=>[i.key,symbolName(i)]);
  const old=$("instrument").value;
  setOptions($("instrument"),pairs,old);
  setOptions($("compare-key"),pairs,$("compare-key").value);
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
function historyHealth(item, data, section) {
  const {calendar:c,history:h,manifest:m}=data.quality;
  if(!h||!c)return;
  const factor=v=>Number.isFinite(v)?v.toFixed(7):"未知";
  const count=s=>s.count+" / "+s.minimum+" 筆"+(s.short?"，尚缺 "+s.short+" 筆":"，已達樣本門檻");
  const delta=p=>p.date+" · 缺日 "+p.oldGaps+" → "+p.newGaps+" · 模擬樣本 "+p.before.count+" → "+count(p.after);
  const meta=element("details",undefined,"history-meta");
  meta.append(element("summary","資料版本與公司行動 · "+(h.covered?h.actions.length+" 筆事件":"來源未提供")),
    element("p","檢查日曆 "+c.version+" · 末日 "+(c.endStatus||"無行情")+" · 半日市 "+c.halfDays+" · 休市行情 "+c.closed+" · 未知 "+c.unknown));
  if(c.closed)meta.append(element("p","近期休市行情 "+c.closedDates.join("、"),"quality-warn"));
  if(m){
    meta.append(element("p","執行 "+m.run+" · 保存日曆 "+m.calendar),
      element("p","資料集 "+m.dataset+" · 來源原始回應已存 "+m.archived+" / "+m.sources),
      modelTable(["資料","版本前 12 碼","與上次成功執行比較"],Object.entries(m.versions).map(([k,v])=>[
        ({prices:"日線",benchmark:"基準",actions:"公司行動",input:"研究輸入"})[k]||k,v.slice(0,12),
        !m.previous[k]?"首次記錄":v===m.previous[k]?"相同":"已變更"])));
  }else meta.append(element("p","舊快照未建立版本清單，重新研究後才會記錄。","muted"));
  if(h.url)meta.append(referenceLink(h.url,(h.source||"行情來源")+" ↗"));
  meta.append(element("p","取得 "+(h.obtained||"未知")+" · 來源事件日待核實，未提供的公告、基準或入帳日不推算。還原報酬不再加計股息或分割。","muted"));
  if(h.actions.length)meta.append(modelTable(["來源除權息日","事件","每股金額（"+data.currency+"）或比例","公告日","基準日","入帳日"],
    h.actions.map(a=>[a.ex_date,a.kind==="splits"?"分割":"股息",a.ratio??a.amount,a.announced,a.record_date,a.payment_date])));
  section.append(element("p","蒙地卡羅連續日線 "+count(h.sample)+(h.sample.start?" · 起始 "+h.sample.start:"")+"。其他品質限制仍適用。",
    h.sample.short?"quality-warn":"muted"),meta);
  if(h.repair)section.append(element("p","已另存補取版本 · "+delta(h.repair)+" · 原快照 "+h.repair.parent,"quality-state"));
  if(!h.gaps.length)return;
  const wrap=element("details",undefined,"history-gap"), select=element("select"), note=element("p"), output=element("div");
  wrap.open=!!h.sample.short;
  select.setAttribute("aria-label","選擇歷史缺日");
  output.setAttribute("aria-live","polite");
  for(const g of h.gaps)select.add(new Option(g.date,g.date));
  const preview=button("預覽補取",async()=>{
    const query={key:item.key,stamp:item.stamp,date:select.value};
    preview.disabled=select.disabled=true;
    output.textContent="正在核對來源日線及還原因子…";
    try{
      const p=await request("/api/history/preview",query);
      output.replaceChildren();
      if(!p.ready){
        output.append(element("p","保留缺口 · "+p.reason,"quality-warn"));
        return;
      }
      const b=p.bar;
      output.append(element("p",delta(p)),
        modelTable(["開","高","低","收","成交量","還原因子","還原價（"+data.currency+"）"],
          [[b.open,b.high,b.low,b.close,b.volume,factor(p.factor),b.adjusted]]),
        element("p",b.adjustment_basis==="unit_factor"?"交易所行情，依前後因子 1 推算還原價。":"已比對來源還原價及相鄰因子，非官方還原價。"));
      for(const s of p.sources)output.append(referenceLink(s.url,s.source+" ↗ "));
      output.append(element("p","確認後會重取並比對預覽，另存新研究。原報告保留，不啟用付費 AI。"),
        button("確認補取並另存",()=>action("/api/history/apply",{...query,approval:p.approval}),"run"));
    }catch(error){output.textContent=error.message;}
    finally{select.disabled=preview.disabled=false;}
  },"secondary");
  function choose(){
    const g=h.gaps[select.selectedIndex];
    note.textContent="還原因子（還原價 ÷ 收盤價） · "+g.left+" "+factor(g.before)+" → "+g.right+" "+factor(g.after);
    preview.disabled=!g.single;
    output.textContent=g.single?"":"連續缺日須重新取得完整日線。";
  }
  select.onchange=choose;
  choose();
  const tools=element("div",undefined,"row");
  tools.append(select,preview);
  wrap.append(element("summary","歷史缺口與補取預覽 · "+h.gaps.length+" 日"),
    element("p","預覽只查詢公開行情。停牌、來源缺漏或還原因子無法核對時，保留缺口。","muted"),tools,note,output);
  section.append(wrap);
}

function pointInTime(section,q){
  const a=q.factAudit, h=q.holdingsAudit;
  if(q.archivedScore)section.append(element("p","舊版評分與預測保留原結果。以下核對依新版規則重新檢視，重新研究才會產生新版評分。","muted"));
  if(a?.total){
    const box=element("details",undefined,"fact-audit");
    box.append(element("summary","財務時點核對 · "+a.cutoff+" · 採用 "+a.used+" / "+a.total+" 筆"),
      element("p","依公開日重建，僅有日期的公告順延至下一個開市日。當日交易所收盤估值依行情日列示。","muted"),
      modelTable(["資料來源","核對結果","筆數"],a.groups),
      element("p","截至 "+(a.signalClose||"未知收盤時刻")+" 可證明系統已取得並完成處理 "+a.signalCount+" 筆。缺發布日的數值只保存在原始資料中。","muted"));
    section.append(box);
  }
  if(h){
    const box=element("details",undefined,"holding-audit");
    box.open=!h.complete;
    box.append(element("summary","ETF 持股核對 · "+h.use),
      element("p","持股日 "+(h.date||"未知")+" · 行情日 "+h.cutoff+" · "+(h.verified?"來源已核對":h.reviewed?"本機原件核對，僅供試算":"來源待核實")),
      modelTable(["原始權重","可辨識權重","當日可用","未識別","用途"],[[num(h.raw)+"%",num(h.identified)+"%",num(h.usable)+"%",num(h.unknown)+"%",
        h.complete?"持股曝險及集中度":h.usable?"僅列已知曝險，不放大權重":"不計入持股分析"]]));
    if(h.reason)box.append(element("p",h.reason,"quality-warn"));
    section.append(box);
  }
}
function sourceHealth(item, data) {
  const q=data.quality, section=element("section",undefined,"card health");
  const flagged=q.sources.filter(s=>s.status!=="已取得").length;
  const top=element("div",undefined,"row heading");
  top.append(element("h2","資料健康中心"),
    element("span",flagged ? flagged+" 項來源需留意" : "各來源已有資料","quality-state"));
  section.append(top,element("p",q.reason+" · 報價日 "+(q.date||"未知")+" · 來源日線 "+(q.historyDate||"未知")+" · 採用至 "+(q.alignedDate||"未知"),"muted"));
  if(q.upgrade) section.append(element("p","舊版快照保留原始評分和預測。新版交易日檢查與回測僅供預覽，重新研究可建立新版紀錄。","quality-warn"),updateButton(codeOf(item)));
  const c=q.calendar, rev=q.revisions;
  if(c) section.append(element("p",c.market+" 交易日曆 "+c.first+"–"+c.last+" · 末段連續 "+c.consecutive+" 筆 · 預期缺日 "+c.count+
    (c.count?" · 最近缺日 "+c.latest.join("、")+"。跨缺日報酬已排除，技術指標重新累計。":"。")));
  section.append(completionPanel(item,q));
  pointInTime(section,q);
  historyHealth(item,data,section);
  if(rev){
    const detail=element("details");
    detail.append(element("summary",rev.compared?"與前次共有資料比對 · "+rev.count+" 筆異動":"首次建立修訂比對基準"),
      element("p","比對最近 252 筆收盤／還原價與同期間財務數值。可能由除權息或來源修訂造成，最多列出八筆。","muted"));
    for(const row of rev.examples)detail.append(element("p",row.key+" · "+row.before+" → "+row.after));
    section.append(detail);
  }
  if(q.alignment)section.append(element("p","自動核對 · "+q.alignment.target+" "+q.alignment.status));
  if(q.retry) section.append(element("p","本次只更新 "+q.retry.name+"，其他公開資料沿用前次快照。"));
  if(q.legacy) section.append(element("small","舊版快照依研究當日檢查。未使用 AI 且保留原始新聞時，情緒依新版規則重算。原報告與評分不變。","muted"));
  if(q.intraday) section.append(element("p","盤中參考 "+num(q.intraday.price)+" "+data.currency+" · "+q.intraday.date));
  if(q.blocks.length) section.append(element("p","技術與情境暫停 · "+q.blocks.join("、"),"quality-block"));
  if(q.warnings.length) section.append(element("p",q.warnings.join("。"),"quality-warn"));
  const access=element("details",undefined,"source-access");
  access.append(element("summary","來源與自動化程度 · "+q.access.filter(r=>r.mode==="自動可取").length+" 項專題可自動取得"),
    element("p","取得方式依目前設定顯示，資料欄依所選快照顯示。可自動查詢的來源仍可能缺資料。","muted"),
    modelTable(["專題","取得方式","快照資料","核對方式與限制"],q.access.map(r=>[r.name,r.mode,r.status,r.detail])));
  if(data.type==="ETF")section.append(element("p",q.access.find(r=>r.name==="發行商與持股").status+" · "+q.access.find(r=>r.name==="含息追蹤基準").detail));
  section.append(access);
  const details=element("details"), summary=element("summary","檢視 "+q.sources.length+" 個資料來源與重試選項");
  if(c?.count||q.blocks.length)details.open=true;
  details.append(summary,element("p","顯示研究時取得的資料。重試僅更新所選來源，成功後另存快照，不會使用付費 AI。","muted"));
  for(const s of [...q.sources].sort((a,b)=>Number(a.status==="已取得")-Number(b.status==="已取得"))){
    const row=element("div",undefined,"health-source");
    row.append(element("strong",s.name+" · "+s.mode),element("span",s.status,s.status==="已取得"?"quality-state":"quality-warn"),
      element("span",s.date||"日期未知"),element("span","影響 · "+s.impact,"muted"));
    if(s.retry) {
      const retry=button("重新取得",()=>action("/api/retry-source",{key:item.key,stamp:item.stamp,source:s.id}),"secondary run");
      retry.setAttribute("aria-label","重新取得 "+s.name);
      row.append(retry);
    }
    if(s.detail) row.append(element("small",s.detail,"quality-note"));
    details.append(row);
  }
  for(const ref of data.overview?.references||[]){
    const line=element("div",undefined,"event");
    line.append(referenceLink(ref.url,(ref.title||"行情")+" · "+ref.source+" ↗"),
      element("small",(ref.official?"官方":"待核實")+" · 發布日 "+(ref.published||"未知")+" · 事件日 "+(ref.event_date||"未知")+
        " · 取得 "+(ref.obtained?new Date(ref.obtained).toLocaleString("zh-TW"):"未知")));
    details.append(line);
  }
  section.append(details);
  return section;
}
function moodPanel(data) {
  const section=panel("市場情緒與樣本"), mood=data.moodDetail;
  section.id="mood-panel";
  const t=data.quality?.timing;
  if(t){
    const c=t.counts, audit=element("details",undefined,"timing-audit");
    audit.open=c.public!==c.research;
    audit.append(element("summary","30 日樣本核對 · 行情日 "+c.public+" 筆 · 研究日 "+c.research+" 筆"),
      modelTable(["截止日","樣本口徑","有效事件"],[[t.signalDate,"行情日可反應的公開事件",c.public],
        [t.researchDate,"研究日近 30 日摘要",c.research],[t.signalDate,"收盤前系統已取得並處理",c.forward]]),
      element("p","兩個視窗之間移出 "+c.leftWindow+" 筆、新增 "+c.enteredWindow+" 筆。行情日尚不可反應 "+c.delayed+
        " 筆。公開事件中，系統較晚取得或完成 "+c.late+" 筆，缺時間紀錄 "+c.unknown+" 筆。","muted"),
      element("p","公開資訊重建用於研究評分。回測另核對當時取得與處理紀錄。","muted"));
    section.append(audit);
  }
  const tabs=element("div",undefined,"periods"), view=element("div");
  section.append(tabs,view);
  function display(days) {
    for(const b of tabs.children) b.setAttribute("aria-pressed",String(b.value===days));
    const w=mood.windows?.[days], h=mood.heat?.[days];
    view.replaceChildren();
    if(!w?.channels||!h){view.append(element("p","快照缺少來源分類，請更新研究。","muted"));return;}
    const score=w.count<5||w.index==null?"未評估":num(w.index)+" · "+w.label;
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
      view.append(bar,element("small",["正向","中性","負向"].map(k=>k+" "+w.counts[k]+" 筆（"+num(100*w.counts[k]/w.count)+"%）").join("　")));
    }
    if(w.count)chartBrief(view,"市場情緒占比",{latest:"有效 "+w.count+" 件 · "+score,asof:h.last});
    for(const [name,c] of Object.entries(w.channels)) kv(view,name+" · "+c.count+" 筆",c.count<5||c.index==null?"未評估":num(c.index));
    if(days==="7") for(const note of mood.signals||[]) view.append(element("p",note,"muted"));
    view.append(element("small","指數 −100 至 +100，每件事件等權，未滿 5 筆不評估。情緒無法直接預測股價。","muted"));
    moodTrend(view,mood,Number(days));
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
  actions.append(favorite(codeOf(item)),button("決策摘要",()=>decisionPage.open(item)),button("手動 AI 分析",()=>openManual(item)),link(item));
  root.replaceChildren(element("p","讀取 "+item.key+" 研究快照…","muted"));
  setControls();
  try {
    const data=await snapshot(item);
    if(id!==overviewVersion)return;
    root.dataset.market=item.key.slice(0,2);
    root.replaceChildren(researchBoard(item,data));
    setControls();
  }catch(error){if(id===overviewVersion)root.replaceChildren(element("p",error.message,"error"));}
}
function modelTable(headers,rows) {
  const wrap=element("div",undefined,"scroll model-table"), t=element("table");
  for(const [i,row] of [headers,...rows].entries()){
    const tr=element("tr");
    for(const val of row)tr.append(element(i?"td":"th",val??"—"));
    t.append(tr);
  }
  wrap.append(t);return wrap;
}
function sensitivities(data){
  const model=data.model, d=model.dcf;
  const wrap=element("details",undefined,"model-tools");
  wrap.append(element("summary","估值敏感度試算"));
  const fields=element("div",undefined,"model-fields"), result=element("div");
  const controls=[];
  function control(label,initial,min,max){
    const box=element("label",label), input=element("input");
    input.type="number";input.min=min;input.max=max;input.step="any";input.required=true;
    input.value=initial==null?"":Number(initial.toFixed(4));input.defaultValue=input.value;
    input.oninput=update;box.append(input);fields.append(box);controls.push(input);return input;
  }
  const eps=control("近四季 EPS",model.trailing,0,1e7);
  const pe=control("目標 PE（倍）",model.multiples.pe.quantiles?.[2]??model.multiples.pe.current,0,10000);
  const growth=control("EPS 年成長 %",model.growth??0,-99,500);
  const cash=control("每股現金流",d?.cash,0,1e7);
  const cg=control("現金流年成長 %",d?.growth??0,-90,100);
  const rate=control("折現率 %",d?.rate??10,.1,100);
  const end=control("終值成長 %",d?.terminal??2,-20,20);
  function update(){
    const value=x=>x.validity.valid?x.valueAsNumber:NaN;
    const target=value(eps)*(1+value(growth)/100)*value(pe);
    const a=value(cash), g=value(cg), r=value(rate), t=value(end);
    result.replaceChildren();
    kv(result,"12 個月 EPS × PE",target>0?data.currency+" "+num(target):"請輸入有效正值");
    if(a>0&&Number.isFinite(g)&&r>t){
      const ratio=(100+g)/(100+r);
      const pv=a*([1,2,3,4,5].reduce((v,i)=>v+ratio**i,0)+ratio**5*(100+t)/(r-t));
      kv(result,"五年現金流及終值折現",data.currency+" "+num(pv));
    }else kv(result,"現金流折現",r<=t?"折現率須高於終值成長率":"待輸入正現金流與有效成長率");
    if(target>0) result.append(heatmap(modelTable(["EPS 年成長","PE −10%","目標 PE","PE ＋10%"],
        [-5,0,5].map(x=>[num(value(growth)+x)+"%",...[.9,1,1.1].map(y=>
          target>0&&value(growth)+x>-100?num(value(eps)*(1+(value(growth)+x)/100)*value(pe)*y):"—")])),target,data.currency));
  }
  wrap.append(element("p",(d?.basis||"缺少可用的每股現金流，可自行輸入")+"。只在此頁試算，不寫入研究或評分。","muted"),
    fields,result,button("還原假設",()=>{for(const input of controls)input.value=input.defaultValue;update();}));
  update();return wrap;
}
function overlapPanel(item,data) {
  const node=element("div",undefined,"model-tools"), picker=element("select"), output=element("div");
  const choices=latestItems().filter(x=>x.key!==item.key&&x.latest?.type==="ETF"&&x.key.slice(0,2)===item.key.slice(0,2));
  picker.setAttribute("aria-label","比較 ETF 持股");
  picker.append(new Option("選擇同市場 ETF 比較持股",""));
  for(const x of choices)picker.append(new Option(symbolName(x),x.key));
  picker.onchange=async()=>{
    const key=picker.value,selected=choices.find(x=>x.key===key);output.replaceChildren();
    if(!selected)return;
    try{
      const other=await snapshot(selected);
      if(key!==picker.value)return;
      const a=data.model,b=other.model;
      if(!a.holdings_date||a.holdings_date!==b.holdings_date||!a.weight||!b.weight){
        output.textContent="需有相同持股日且來源核實的有效部位，無法比較。";return;
      }
      const entries=Object.entries(data.holdings).filter(([k])=>other.holdings[k]>0)
        .map(([k,v])=>[k,Math.min(v,other.holdings[k])]).sort((x,y)=>y[1]-x[1]);
      const partial=!a.complete||!b.complete||a.holdings_date!==b.holdings_date;
      kv(output,partial?"已揭露部位交集（部分揭露）":"同日持股重疊率",num(entries.reduce((s,x)=>s+x[1],0))+"%");
      output.append(element("small",a.holdings_date+" 與 "+b.holdings_date+" · 逐檔取較小權重相加，不補足缺漏部位。"));
      if(entries.length){
        output.append(element("small","來源 · "+[data.holdingsSource,other.holdingsSource].map(x=>x||"持股快照").join("／")));
        holdingMap(output,entries,"共同持股權重（%）");
        output.append(modelTable(["共同代號","重疊權重"],entries.slice(0,10).map(([k,v])=>[k,num(v)+"%"])));
      }
    }catch(e){output.textContent=e.message;}
  };
  node.append(element("h3","ETF 持股重疊"),picker,output);
  if(!choices.length)node.append(element("small","請先研究另一檔同市場 ETF。"));
  return node;
}
function modelPanel(item,data){
  const m=data.model, fund=data.type==="ETF", p=panel(fund?"ETF 結構與追蹤品質":"財務品質與估值");
  if(data.preview)p.append(element("p","舊快照依原有資料試算，原評分與預測不變。更新研究可取得新版評分及追蹤。","muted"));
  if(fund){
    p.append(element("p",m.index||"未取得追蹤指數"));
    if(!m.complete)p.append(element("p","持股揭露不完整或日期不符，未評估整體集中度。","quality-warn"));
    if(!m.tracking)p.append(element("small","缺少可比的含息淨值與目標指數，追蹤誤差未評估。","muted"));
    for(const [key,label] of [["management","經理費"],["custody","保管費"],["rules","調整規則"]])
      if(m.fund_profile?.[key])p.append(element("p",label+" · "+m.fund_profile[key]));
  }else{
    p.append(element("small",(m.sector||m.profile)+" · 當月以前最近 60 個可用月份，至少 12 個月才計算百分位。","muted"));
    p.append(modelTable(["倍數","目前","月數","P10／中位／P90","百分位"],Object.entries(m.multiples).map(([k,v])=>
      [k.toUpperCase(),num(v.current),v.n,v.quantiles?[0,2,4].map(i=>num(v.quantiles[i])).join("／"):"—",
       v.percentile==null?"—":num(v.percentile)+"%"])));
  }
  if(m.metrics.length)p.append(modelTable(["指標","數值","資料期","計算口徑"],m.metrics.map(r=>[r.name,num(r.value)+r.unit,r.period,r.method])));
  if(fund)p.append(overlapPanel(item,data));
  else if(!data.quality.blocks.length&&m.profile!=="金融業")p.append(sensitivities(data));
  const rating=data.rating;
  if(rating?.weights){
    const details=element("details",undefined,"model-tools");
    details.append(element("summary","評分依據 · 涵蓋 "+rating.coverage+"%"),
      modelTable(["項目","權重","分數","依據"],Object.entries(rating.items).map(([k,v])=>
        [rating.labels[k],rating.weights[k]+"%",num(v.score),v.rationale])));
    p.append(details);
  }
  return p;
}
function riskPanel(data) {
  const p=panel("下行風險"),r=data.risk;
  if(r?.n){
    for(const [k,l] of [["var","單日 VaR 95%"],["cvar","單日 CVaR 95%"],["downside","年化下行波動"],["drawdown","最大回撤"]])
      kv(p,l,num(r[k])+"%");
    kv(p,"大盤 Beta",num(r.beta));kv(p,"谷底至收復",r.recovery==null?"尚未收復":r.recovery+" 個交易日");
    p.append(element("small","風險樣本 "+r.n+" 日 · 最大回撤採全部日線，從 "+r.peak+" 至 "+r.trough+"。","muted"));
    if(r.beta!=null){
      const stress=element("details",undefined,"model-tools");
      stress.append(element("summary","大盤與匯率壓力測試"));
      const s=element("label","大盤跌幅 %"), input=element("input"), fx=element("input");
      const f=element("label","計價幣別相對投資人本幣變動 %");
      for(const field of [input,fx]){
        field.type="number";field.min=-50;field.max=50;field.value=0;field.required=true;
      }
      input.min=0;input.value=10;s.append(input);f.append(fx);
      const result=element("div");
      function update(){
        result.replaceChildren();
        if(!input.validity.valid||!fx.validity.valid){result.textContent="大盤跌幅須介於 0～50，匯率介於 −50～50。";return;}
        const loss=Math.max(-1,-r.beta*input.valueAsNumber/100);
        kv(result,"本幣情境報酬",num(((1+loss)*(1+fx.valueAsNumber/100)-1)*100)+"%");
      }
      input.oninput=fx.oninput=update;update();
      stress.append(s,f,result,element("small","假設報酬隨大盤按 Beta 線性變動，再換算匯率，未估避險效果。","muted"));
      p.append(stress);
    }
  }else p.append(element("p","缺少足夠且通過檢查的行情。","muted"));
  for(const [k,v] of Object.entries(data.tech))if(k!=="歷史最大回撤"||!r?.n)kv(p,k,v||"—");
  return p;
}
function projectionPanel(data){
  const p=panel("情境與模型比較"), tabs=element("div",undefined,"periods"),view=element("div");
  p.id="projection-panel";
  p.append(tabs,view);
  function show(months){
    for(const b of tabs.children)b.setAttribute("aria-pressed",String(+b.dataset.months===months));
    const active=data.selected.find(g=>g.months===months);
    view.replaceChildren();
    if(!active){
      const why=data.quality?.blocks?.join("、")||"缺少足夠歷史樣本或可用估值依據";
      view.append(element("p",months+" 個月情境未評估。"+why+"。請核對資料健康中心。","muted"));return;
    }
    view.append(element("h3",active.method),element("p",active.basis==="adjusted"?"還原報酬等值，非除息後市價。":"價格情境 · "+data.currency,"muted"));
    scenarioRanges(view,data,active);
    const table=modelTable(["情境","價格區間","報酬區間","成長與估值假設","觸發條件","風險","失效條件"],active.bands.map(b=>
      [cases[b.case],num(b.low_price)+"～"+num(b.high_price),band([b.low_return,b.high_return]),
        [b.assumptions,b.driver_note].filter(Boolean).join("。")||"舊快照未提供",b.triggers||"未提供",b.risks||"未提供",b.invalidation||"未提供"]));
    table.classList.add("scenario-table");view.append(table);
    for(const b of active.bands){
      if(!b.rationale)continue;
      const note=element("p",cases[b.case]+" · "+(b.weight==null?"權重未知":"假設權重 "+num(b.weight)+"%")+" · "+b.rationale,"muted");
      (b.urls||[]).forEach((url,i)=>note.append(referenceLink(url," 來源 "+(i+1)+" ↗")));
      view.append(note);
    }
    for(const g of data.models.filter(x=>x.months===months&&x.method!==active.method))
      kv(view,g.method+" · "+(g.basis==="adjusted"?"還原":"價格"),band([g.bands[0].low_return,g.bands[2].high_return]));
    view.append(element("small","候選模型顯示悲觀下限到樂觀上限。情境區間不代表統計信賴區間。","muted"));
  }
  for(const m of [1,3,6,12,36]){
    const b=button(m+" 月",()=>show(m),"quiet");b.dataset.months=m;tabs.append(b);
  }
  show(12);return p;
}

function priceChart(plot,data) {
  const rows=data.prices;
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
    shape("text",{x:x(n),y:231,"text-anchor":i===0?"start":i===ticks?"end":"middle"},
      rows[0][0].slice(0,4)===rows.at(-1)[0].slice(0,4)?rows[n][0].slice(5):rows[n][0].slice(0,7));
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
  plot.append(readout,svg);
  chartBrief(plot,"收盤價走勢",chartObservation(rows.map(([date,value])=>({date,value})),r=>r.value," "+data.currency));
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
    row("評分版本",a.scoreVersion,b.scoreVersion);
    for(const [k,name,u] of [["price","收盤價 · "+a.currency,""],["score","研究評分",""],["coverage","評分涵蓋率（%）"," 個百分點"],["mood","30 日情緒",""],["count","情緒有效樣本",""]])
      row(name,num(a[k]),num(b[k]),["score","coverage"].includes(k)&&(a.scoreVersion!==b.scoreVersion||a.scoreVersion==="legacy")?
        "版本不同或未知":change(a[k],b[k],u));
    if(a.scoreVersion===b.scoreVersion&&a.scoreVersion!=="legacy"){
      for(const [key,current] of Object.entries(b.rating.items||{})){
        const prior=a.rating.items?.[key];
        const detail=v=>v?num(v.score)+" · "+v.rationale:"—";
        row(b.rating.labels[key],detail(prior),detail(current),change(prior?.score,current.score));
      }
    }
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
  readingDesk.init();
  deskNavigation.init();
  initGuide();
  academy.init();
  maintenanceDesk.init();
  try{document.documentElement.dataset.theme=localStorage.getItem(storageKey("qp:theme"))||"light";}catch{}
  $("theme").onclick=()=>{
    const root=document.documentElement;
    root.dataset.theme=root.dataset.theme==="dark"?"light":"dark";
    try{localStorage.setItem(storageKey("qp:theme"),root.dataset.theme);}catch{}
  };
  $("new-study").onclick=()=>{$("launch").hidden=false;$("query").focus();};
  $("hide-study").onclick=()=>{$("launch").hidden=true;};
  $("instrument").onchange=()=>{researchContext.choose($("instrument").value);return drawOverview();};
  $("compare-key").onchange=()=>{researchContext.choose($("compare-key").value);compareOptions();drawCompare();};
  $("older").onchange=$("newer").onchange=drawCompare;
  for(const id of ["search","market","filter"])$(id).oninput=()=>{reportLimit=20;drawArchive();};
  $("more").onclick=()=>{reportLimit+=20;drawArchive();};
  $("watch-form").onsubmit=e=>{e.preventDefault();changeWatch($("symbol").value,"add");};
  $("select-all").onchange=()=>{selected=new Set($("select-all").checked?watches:[]);drawWatch();};
  $("batch-run").onclick=()=>runSymbols([...selected,...$("batch").value.split(/[\s,，、;；]+/)],$("batch-ai").checked,Number($("batch-months").value)||null);
  $("retry").onclick=()=>runSymbols(failed,$("batch-ai").checked,Number($("batch-months").value)||null);
  $("log-box").onclick=()=>{$("log-box").dataset.touched="1";};
  window.addEventListener("hashchange",navigate);
}
