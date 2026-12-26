"use strict";

const dataHealth=(()=>{
  const el=id=>$("dh-"+id), p=(text,cls="muted")=>element("p",text,cls);
  const states=["衝突","修訂","缺漏","過期","未核實","未取樣","停牌","完整","已查無事件","休市","不適用"];
  let generation=0, strategy=null, incoming=false;
  const types=()=>[...el("types").querySelectorAll("input")];
  const current=()=>el("scope").value==="one"&&latestItems().find(i=>i.key===el("key").value);
  function activeConfig(){
    const item=current();
    return item&&strategy?.key===item.key&&strategy.stamp===item.stamp?strategy:null;
  }
  function reset(){
    generation++;
    el("run").disabled=false;
    el("results").replaceChildren();
    el("status").textContent="";
    el("all").textContent=types().every(b=>b.checked)?"取消全選":"全選";
    const scope=el("scope").value, period=el("period").value;
    el("many").hidden=scope!=="batch";el("single").hidden=scope!=="one";
    el("dates").hidden=period!=="custom";
    for(const id of ["start","end"])el(id).required=period==="custom";
    const cfg=activeConfig();
    const text=period==="custom"?"自訂區間最多十年。":period==="strategy"?
      (cfg?"已帶入策略回測 "+cfg.start+" 至 "+cfg.end+"。":"預設採最近 252 個開市日，可由策略回測帶入設定。"):
      "近期區間以各標的最新研究日為迄日。";
    el("hint").textContent=text+"依交易所當地日期，含起訖日，暖機另計。僅列候查範圍，不抓取或寫入資料。";
  }
  function fromStrategy(cfg){
    if(!cfg.strategies.length)throw Error("請先選擇回測策略。");
    strategy={};
    for(const k of ["key","stamp","start","end","strategies","slow","rsiDays","bandDays","signalDays","lookback","skip","hybrids"])
      if(cfg[k]!==undefined)strategy[k]=cfg[k];
    incoming=true;
    location.hash=researchContext.href("data",{key:cfg.key,stamp:cfg.stamp});
  }
  function targets(){
    const scope=el("scope").value;
    const ids=scope==="watch"?watches:scope==="one"?[el("key").value]:
      el("symbols").value.toUpperCase().split(/[\s,，、;；]+/).map(s=>s.replace(/\.(TW|US)$/,""));
    const items=latestItems(), byKey=new Map();
    for(const code of ids.filter(Boolean)){
      const item=items.find(i=>i.key===code||codeOf(i)===code);
      byKey.set(item?.key||code,item);
    }
    return [...byKey];
  }
  function heat(group){
    const wrap=element("div"), grid=element("div",undefined,"dh-grid"), legend=element("div",undefined,"dh-legend");
    const months=new Map(), detail=element("div");
    for(const row of group.calendar){
      const m=row[0].slice(0,7);
      if(!months.has(m))months.set(m,[]);
      months.get(m).push(row);
    }
    for(const state of states){
      const n=group.calendar.filter(r=>r[1]===state).length;
      if(!n)continue;
      const key=element("span",state+" "+n);
      key.dataset.state=state;legend.append(key);
    }
    for(const [month,rows] of months){
      const top=states.find(s=>rows.some(r=>r[1]===s));
      const cell=button(month,()=>{
        const open=cell.getAttribute("aria-pressed")==="true";
        for(const b of grid.children)b.setAttribute("aria-pressed","false");
        detail.replaceChildren();
        if(open)return;
        cell.setAttribute("aria-pressed","true");
        detail.append(modelTable(["當地日／期末","狀態","核對結果"],rows));
      });
      cell.dataset.state=top;cell.setAttribute("aria-pressed","false");
      cell.title=states.filter(s=>rows.some(r=>r[1]===s)).map(s=>s+" "+rows.filter(r=>r[1]===s).length).join(" · ");
      cell.append(element("small",top+" "+rows.filter(r=>r[1]===top).length));
      grid.append(cell);
    }
    wrap.append(legend,grid,detail);
    return wrap;
  }
  function panel(g,result,expand){
    const section=element("details",undefined,"dh-category");
    section.open=expand;
    const pending=g.requests?"規劃 "+g.requests+" 段":"無符合目標的區間";
    const coverage=g.complete==null?"完整率未判定":"完整率 "+g.complete+"%";
    section.append(element("summary",g.title+"　"+pending+"　·　"+coverage));
    if(g.counts["不適用"]){section.append(p("此類標的不適用。"));return section;}
    if(!g.calendar.length)section.append(p("區間內找不到揭露或期別紀錄，未能核實涵蓋範圍。","quality-warn"));
    if(g.kind==="facts"||g.kind==="industry")section.append(p("按期末日列示，限迄日已可取得的資料。未提供應公布日的季度只列候查。"));
    if(g.kind==="news")section.append(p("有新聞的日期只代表觀測到事件。沒有明確取樣紀錄的空白日列為未取樣。"));
    section.append(p("首末可用日　"+(g.first||"—")+" 至 "+(g.last||"—")+
      (g.age==null?"":"　·　距市場今日 "+g.age+" 天")+"　｜　可核對來源　"+g.source),
      p("相關策略與用途　"+g.impact));
    if(result.mode==="revisions")section.append(p(result.previous?
      "與前版 "+formatStamp(result.previous)+" 比對 "+g.compared+" 個共同日期或期別，差異 "+g.changed+" 筆。差異須再核實。":
      "沒有前版快照可比對，僅顯示本版衝突。","quality-warn"));
    if(g.calendar.length)section.append(heat(g));
    if(g.ranges.length){
      const rows=[...g.ranges].sort((a,b)=>Number(b.selected)-Number(a.selected));
      section.append(modelTable(["本次規劃","狀態","起日","迄日","日／期數","原因"],
        rows.map(r=>[r.selected?"待查":"—",r.state,r.start,r.end,r.count,r.reason])));
    }
    return section;
  }
  function render(result){
    const card=element("article",undefined,"card");
    const prices=result.groups.find(g=>g.kind==="prices"),s=result.sample;
    const count=result.groups.reduce((sum,g)=>sum+g.requests,0);
    card.append(element("h2",result.key+"　"+result.start+" 至 "+result.end),
      p("本機快照 "+formatStamp(result.stamp)+" · 行情基準 "+result.cutoff+" · 市場今日 "+result.today+" · "+result.calendar));
    if(result.warning)card.append(p(result.warning,"quality-warn"));
    const stats=element("div",undefined,"dh-stats");
    function stat(title,value,note){
      const col=element("div");col.append(element("small",title),element("strong",value),element("small",note));stats.append(col);
    }
    if(prices){
      stat("日線缺口","待查 "+(prices.counts["缺漏"]||0)+" 日","僅計缺少日線的開市日");
      stat("情境模擬","連續樣本差 "+s.short+" 日","末段 "+s.count+" 日 ／ 門檻 "+s.minimum+" 日");
    }
    stat("候查區間",count+" 段","同類連續日期合併估算");
    stat("外部請求","0 次","只讀本機，實際補取量未定");
    card.append(stats);
    if(prices){
      card.append(p("連續樣本依迄日前最後一筆有效收盤價回推，可早於所選起日。成交量另行核對，補足後需重新驗證。"));
      const warm=element("details",undefined,"dh-category");
      const gaps=result.warmup.filter(r=>r.short);
      warm.open=result.customStrategy||gaps.length>0;
      if(gaps.length)card.append(p("暖機不足　"+gaps.map(r=>r.strategy+" 差 "+r.short+" 日").join("、"),"quality-warn"));
      warm.append(element("summary",(result.customStrategy?"帶入策略":"預設策略")+" · 起日前暖機需求"),
        modelTable(["策略","暖機起日","暖機迄日","需求（日）","連續可用（日）","差額（日）"],
          result.warmup.map(w=>[w.strategy,w.start,w.end,w.required,w.available,w.short])));
      card.append(warm);
    }
    card.append(p("熱圖按月標出優先核對的狀態，點選月份查看明細。涵蓋範圍未知時不計完整率。"));
    result.groups.forEach((g,i)=>card.append(panel(g,result,i===0)));
    return card;
  }
  async function run(event){
    event.preventDefault();
    const items=targets(), kinds=types().filter(b=>b.checked).map(b=>b.value);
    const args={kinds,period:el("period").value,mode:el("mode").value,start:el("start").value,end:el("end").value};
    const id=++generation, status=el("status");
    el("results").replaceChildren();
    if(!items.length||!kinds.length){status.textContent="請選擇標的及至少一類資料。";return;}
    const cfg=activeConfig();
    if(cfg&&args.period==="strategy")args.strategy=cfg;
    el("run").disabled=true;
    let count=0, errors=0;
    for(const [key,item] of items){
      status.textContent="正在核對 "+key+"　"+(count+errors+1)+" / "+items.length;
      try{
        if(!item)throw Error("沒有本機研究快照。");
        const result=await request("/api/data-health",{...args,key,stamp:item.stamp});
        if(id!==generation)return;
        el("results").append(render(result));count++;
      }catch(e){
        if(id!==generation)return;
        el("results").append(p(key+" · "+e.message,"card quality-warn"));errors++;
      }
    }
    el("run").disabled=false;
    status.textContent="健檢完成 "+count+" 檔"+(errors?" · 無法核對 "+errors+" 檔":"");
  }
  function load(){
    transferDesk.load();
    setOptions(el("key"),latestItems().map(i=>[i.key,symbolName(i)]),researchContext.value.key);
    if(incoming){
      el("scope").value="one";el("period").value="strategy";el("mode").value="gaps";
      for(const box of types())box.checked=box.value==="prices";
      incoming=false;
    }
    el("form").oninput=reset;
    el("form").onsubmit=run;
    el("scope").onchange=()=>{
      if(el("scope").value==="batch"&&!el("symbols").value)el("symbols").value=[...selected].join(", ");
      reset();
    };
    el("key").onchange=()=>{researchContext.choose(el("key").value);reset();};
    el("all").onclick=()=>{
      const all=types().every(b=>b.checked);
      for(const b of types())b.checked=!all;
      reset();
    };
    reset();
  }
  return {load,fromStrategy,activeConfig};
})();
