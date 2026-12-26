"use strict";

// Render data as text only. The review target is the server-issued proposal, never editable AI prose.
const decisionPage=(()=>{
  const el=name=>$("dc-"+name);
  const p=(value,cls="muted")=>element("p",value,cls);
  const box=(title,cls="")=>{
    const root=element("section",undefined,"card "+cls);
    root.append(element("h2",title));
    return root;
  };
  const fold=(title,...children)=>{
    const d=element("details");
    d.append(element("summary",title),...children);
    return d;
  };
  const raw=value=>element("pre",JSON.stringify(value,null,2));
  const picker=(root,id,title,options,value)=>{
    const label=element("label",title),select=element("select");
    select.id="dc-"+id;
    setOptions(select,options,value);label.append(select);root.append(label);
    return select;
  };
  let serial=0;
  function open(item,run){
    const dest=researchContext.href("decision",{key:item.key,stamp:item.stamp,run});
    if(location.hash!==dest)location.hash=dest;
    else load();
  }
  function sources(urls){
    const list=element("div",undefined,"dc-links");
    for(const url of urls){
      let host;
      try{host=new URL(url).hostname;}catch{continue;}
      const a=element("a",host+" ↗");
      a.href=url;a.title=url;a.rel="noopener noreferrer";a.target="_blank";list.append(a);
    }
    return list;
  }

  function findings(doc,item){
    const actions=element("div",undefined,"row"),grid=element("div",undefined,"dc-groups");
    const kinds=[...new Set(doc.cards.map(c=>c.kind))];
    const filter=picker(actions,"kind","依結論分類",[["","全部分類"],...kinds.map(k=>[k,k])]);
    actions.append(p("分類依快照及 AI 原始標記，引用仍需核對。情境不代表上漲機率。"));
    function draw(){
      grid.replaceChildren();
      for(const group of new Set(doc.cards.map(c=>c.group))){
        const rows=doc.cards.filter(c=>c.group===group&&(!filter.value||c.kind===filter.value));
        if(!rows.length)continue;
        const section=box(group,"dc-group"),cards=element("div",undefined,"dc-grid");
        for(const card of rows){
          const cell=element("article"),head=element("div",undefined,"row heading");
          head.append(element("strong",card.title),
            element("small",card.kind,card.kind==="資料缺口"?"quality-warn":"dc-kind"));
          cell.append(head,p(card.value,"dc-result"));
          const more=fold("核對依據",p(card.note||"依同版研究報告"));
          if(card.section)more.append(link({...item,url:item.url+"#s"+card.section},"同版報告 · 第 "+card.section+" 節 ↗"));
          more.append(sources(card.urls));
          if(card.kind==="資料缺口")more.open=true;
          cell.append(more);cards.append(cell);
        }
        section.append(cards);grid.append(section);
      }
    }
    filter.onchange=draw;draw();
    return [actions,grid];
  }

  function review(doc,item){
    const root=box("投資論點審核","dc-review"),g=doc.gate;
    const columns=element("div",undefined,"dc-pair");
    for(const [label,value] of [[doc.current?"本機正式論點":"快照當時的正式論點",doc.formal],
      [doc.pending?"待審核草案":"快照 AI 草案",doc.draft]]){
      const col=element("div");
      col.append(element("strong",label),p(value||"尚未建立","dc-result"));columns.append(col);
    }
    root.id="dc-review";
    root.append(columns);
    if(g.events.length)root.append(element("h3","L3 補充研究"),
      p("每件需有查證結果與至少兩個不同來源網域。網域數僅供初篩，請人工確認來源獨立性與內容。"));
    for(const r of g.events){
      const d=fold((r.complete?"可核對":"待補件")+" · "+r.title+" · "+r.domains.length+" 個網域",
        p(r.findings||"缺少補充研究結果"),sources(r.urls));
      d.open=true;root.append(d);
    }
    if(!g.ready)root.append(p(g.reason,"quality-warn"));
    if(g.events.some(r=>!r.complete))root.append(p("請於「新增研究」選用 AI 網路研究重新查證。可能產生費用，本頁不會自動呼叫。"));
    if(doc.pending){
      const controls=element("div",undefined,"row"),note=element("textarea"),status=p("");
      status.setAttribute("role","status");
      note.rows=2;note.maxLength=1000;note.id="dc-note";note.placeholder="審核備註，退回時必填";
      note.setAttribute("aria-label","審核備註");
      async function decide(back){
        if(back&&!note.value.trim()){status.textContent="請先填寫退回原因。";note.focus();return;}
        if(!confirm(item.key+" · "+formatStamp(item.stamp)+"\n"+(back?
          "退回草案？正式論點及未解決的 L3 事件會保留。":"確認已核對同版依據與補充研究，將這份草案設為本機正式論點？")))return;
        const buttons=controls.querySelectorAll("button");
        buttons.forEach(b=>b.disabled=true);status.textContent="儲存審核結果中…";
        try{
          await request(back?"/api/thesis/return":"/api/approve",{key:item.key,stamp:item.stamp,
            id:doc.pending,fingerprint:doc.fingerprint,confirm:true,note:note.value});
          await loadReports();
        }catch(e){
          status.textContent=e.message;buttons.forEach(b=>b.disabled=false);
        }
      }
      if(g.ready)controls.append(button("確認正式論點",()=>decide(false),"primary"));
      controls.append(button("退回草案",()=>decide(true)));
      root.append(note,controls,status);
    }
    if(doc.log.length){
      const log=fold("本機審核紀錄 · 最近 "+doc.log.length+" 筆");
      for(const row of doc.log){
        const entry=fold((row.action||"確認")+" · "+new Date(row.at).toLocaleString("zh-TW"),
          p("原論點 · "+(row.previous||"未建立")),p("審核草案 · "+(row.thesis||"舊版未記錄")),
          p("備註 · "+(row.note||"無")),p("研究版本 · "+(row.fingerprint||"舊版未記錄")));
        const snapshot=archived(item.key).find(i=>i.stamp===row.stamp);
        if(snapshot)entry.append(button("查看當時證據",()=>open(snapshot)));
        log.append(entry);
      }
      root.append(log);
    }
    return root;
  }

  function pasted(doc,item){
    const root=box("手動 AI 回覆 · "+doc.manual.length+" 筆");
    root.append(p("僅列所選快照最近 20 筆。網址與數值比對不代表已查證，手動回覆不會寫入正式論點。"),
      button("產生提示詞或貼回分析",()=>openManual(item)));
    for(const r of doc.manual){
      root.append(fold((r.source||"未標示工具")+" · "+new Date(r.saved).toLocaleString("zh-TW"),
        p("提示詞版本 · "+r.digest),p("與快照相同的引用網址 "+r.matched+" 筆"),
        ...r.warnings.map(w=>p(w,"quality-warn")),sources(r.urls),element("pre",r.text)));
    }
    return root;
  }

  function candle(obj,result,key,entry,fill){
    const o=entry.order,bars=obj.bars;
    const start=bars.findIndex(b=>b.date===o.signal),end=bars.findIndex(b=>b.date===(fill?.date||o.date));
    if(start<0||end<0)return p("訊號或委託日期缺少對應日線。","quality-warn");
    const scope=element("div",undefined,"scroll dc-candle");
    const data={indicators:result.averages,signals:[o],fills:fill?[fill]:[]};
    const svg=btPlot({config:{key},bars},data,0,Math.max(0,start-10),Math.min(bars.length-1,end+5),end,800);
    scope.append(svg,p("○ 訊號日 · 虛線為"+(fill?"成交日，三角形標示當日開盤":"委託日")+
      " · "+bars[end].date+" 開高低收（"+obj.currency+"）"+
      ["open","high","low","close"].map(k=>btNum(bars[end][k])).join("／")));
    return scope;
  }

  function tradeSteps(result,obj,key){
    const currency=obj.currency;
    const root=element("div"),body=element("div");
    const choices=[];
    for(const entry of result.orders){
      const o=entry.order;
      for(const f of entry.fills.length?entry.fills:[null]){
        const title="委託 #"+o.id+" · "+o.signal+" · "+(o.side==="buy"?"買進":"賣出")+
          (f?" → "+f.date+" 成交 #"+f.ordinal:" · "+o.status);
        choices.push({title,entry,f});
      }
    }
    const summary=result.summary;
    root.append(p("時間加權報酬 "+btNum(summary.returnPct)+"% · 最大回撤 "+btNum(result.drawdown)+
      "% · 成本 "+btNum(summary.costs)+" "+currency+" · 共 "+result.orders.length+" 筆委託","dc-result"));
    if(!choices.length){root.append(p("這個策略沒有委託紀錄，請核對訊號與執行條件。"));return root;}
    const pick=picker(root,"trade","追溯委託與成交",choices.map((c,i)=>[String(i),c.title]));
    function draw(){
      const {entry,f}=choices[+pick.value],o=entry.order;
      const flow=element("div",undefined,"dc-grid");
      function step(title,text,detail){
        const card=element("article");
        card.append(element("strong",title),p(text),fold("查看原始欄位",raw(detail)));flow.append(card);
      }
      step("① 訊號與報價",o.decision.local+" · "+o.reason+
        (entry.bar?" · 收盤 "+btNum(entry.bar.close)+" "+currency:" · 無同日報價"),
        {行情:entry.bar,指標:entry.indicator,訊號:entry.signals});
      step("② 模擬委託 #"+o.id,o.date+" · "+o.status+" · "+o.filled+"／"+o.qty+" 股 · "+(o.constraint||"無額外限制"),o);
      if(f)step("③ 模擬成交 #"+f.ordinal,f.time.local+" · "+f.qty+" 股 × "+btNum(f.price)+" "+currency+
        " · 持有日數 "+(f.holdingDays??"—")+" · 手續費 "+f.fee+" · 稅 "+f.tax+" · 滑價 "+f.slippage+" · 已實現損益 "+f.realized,f);
      else flow.append(p("③ 無成交紀錄，未估算成交價或損益。","quality-warn"));
      body.replaceChildren(flow,candle(obj,result,key,entry,f));
    }
    pick.onchange=draw;draw();root.append(body);return root;
  }

  async function trades(root,doc,run){
    const runs=(await request("/api/backtest",{op:"list"})).filter(r=>r.key===doc.key&&r.stamp===doc.stamp);
    root.replaceChildren(element("h2","回測證據 · 訊號到成交"),
      p("僅核對同一研究快照的歷史模擬。凍結補充資料可能與報告不同，交易績效不證實 AI 論點。"));
    const version=researchContext.value.version;
    if(version&&!run)run=runs.find(r=>r.version===version)?.run;
    if(version&&!runs.some(r=>r.version===version&&r.run===run)){
      root.append(p("此凍結版本沒有相符的回測紀錄。"));return;
    }
    if(!runs.length){
      const a=element("a","前往策略回測 ↗");a.href=researchContext.href("backtest",{key:doc.key,stamp:doc.stamp});
      root.append(p("這個版本沒有回測紀錄。"),a);return;
    }
    if(run&&!runs.some(r=>r.run===run)){root.append(p("指定的回測不屬於本快照，請核對執行 ID。","quality-warn"));return;}
    const pick=picker(root,"run","回測執行紀錄",runs.map(r=>[r.run,(r.title||"自動保存")+" · "+r.run.slice(0,10)+" · "+new Date(r.created).toLocaleString("zh-TW")]),run);
    const output=element("div");root.append(output);
    let rev=0;
    async function refresh(){
      const seq=++rev;
      output.replaceChildren(p("正在核對凍結版本…"));
      try{
        const obj=await request("/api/decision/trace",{key:doc.key,stamp:doc.stamp,run:pick.value,fingerprint:doc.fingerprint});
        if(seq!==rev)return;
        const controls=element("div",undefined,"row"),content=element("div");
        const strategy=picker(controls,"strategy","策略",obj.results.map((r,i)=>[String(i),r.name]));
        strategy.onchange=()=>content.replaceChildren(tradeSteps(obj.results[+strategy.value],obj,doc.key));
        strategy.onchange();
        output.replaceChildren(p(obj.start+" ～ "+obj.end+" · "+obj.notice),
          fold("版本及來源 · "+obj.source.source,p("執行 ID · "+obj.run),p("凍結版本 · "+obj.version),
            p("結果校驗碼 · "+obj.checksum),p("引擎 · "+obj.engine+" · "+obj.revision),raw(obj.source)),controls,content);
      }catch(e){if(seq===rev)output.replaceChildren(p(e.message,"quality-warn"));}
    }
    pick.onchange=()=>{
      researchContext.select(researchContext.current(),{run:pick.value,version:runs.find(r=>r.run===pick.value).version});
      refresh();
    };
    await refresh();
  }

  async function load(){
    const seq=++serial,root=el("body"),controls=el("controls"),items=latestItems();
    controls.replaceChildren();root.replaceChildren();
    if(!items.length){root.append(p("請先使用「新增研究」建立快照。"));return;}
    const selection=researchContext.current();
    const key=picker(controls,"key","研究標的",items.map(r=>[r.key,symbolName(r)]),selection?.key||$("instrument").value);
    const reports=archived(key.value);
    const stamp=picker(controls,"stamp","研究版本",reports.map((r,i)=>[r.stamp,(i?"":"最新 · ")+formatStamp(r.stamp)]),selection?.stamp);
    const item=reports.find(r=>r.stamp===stamp.value);
    const run=researchContext.value.run;
    key.onchange=()=>open(archived(key.value)[0]);
    stamp.onchange=()=>open(reports.find(r=>r.stamp===stamp.value));
    root.append(p("正在整理同版研究證據…"));
    try{
      const doc=await request("/api/decision/"+item.key+"/"+item.stamp);
      if(seq!==serial)return;
      const trace=box("回測證據"),audit=review(doc,item),notes=pasted(doc,item);
      const jump=(name,target)=>button(name,()=>target.scrollIntoView({block:"start"}));
      controls.append(link(item,"完整報告 ↗"),jump("追溯交易",trace),jump("手動 AI",notes),jump("論點審核",audit));
      const meta=fold(doc.key+" · 研究日 "+doc.date+" · "+(doc.current?"最新快照":"歷史快照")+" · 核對版本",
        p("快照 · "+doc.stamp),p("報告 SHA-256 · "+doc.fingerprint),
        p("研究執行 ID · "+(doc.run||"舊版未記錄")),p("資料集 · "+(doc.dataset||"舊版未記錄")),raw(doc.versions));
      if(doc.changes.length)meta.append(element("strong","與前次研究的差異"),...doc.changes.map(v=>p(v)));
      root.replaceChildren(meta,...findings(doc,item),trace,notes,audit);
      if(doc.pending||doc.gate.events.length)root.prepend(button(doc.gate.reason||"有待確認論點，前往審核",()=>audit.scrollIntoView()));
      try{await trades(trace,doc,run);}
      catch(e){trace.append(p("回測紀錄無法載入。"+e.message,"quality-warn"));}
    }catch(e){if(seq===serial)root.replaceChildren(p(e.message,"quality-warn"));}
  }
  return {load,open};
})();
