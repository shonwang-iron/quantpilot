"use strict";

const eventPage=(()=>{
  const field=k=>document.getElementById("ev-"+k);
  const pct=x=>Number.isFinite(x)?num(x)+"%":"—";
  const info=t=>element("p",t,"muted");
  const counts=x=>Object.entries(x).map(([k,v])=>k+" "+v).join("、")||"無";
  let doc,selectedEvent,busy=false,started=false,refreshPending=false,edits=new Map();
  const drafts=new Map();
  function fold(title,...nodes){
    const d=element("details");d.append(element("summary",title),...nodes);return d;
  }
  function evidence(root){
    const {coverage:c,cycleAudit:a,model:m}=doc,box=panel("產業與新聞覆蓋");
    box.classList.add("ev-evidence");
    const tiles=element("div",undefined,"ev-counts");
    const states=["可分類","未分類","已查無新聞","未採樣","排除或待反應"];
    for(const state of states){
      const tile=element("div");
      tile.append(element("span",state),element("strong",(c.counts[state]||0).toLocaleString("zh-TW")+" 天"));
      tiles.append(tile);
    }
    box.append(info(c.days[0].date+" ～ "+doc.end+" · 依市場當地發布日統計，含休市日。熱度與事件窗另按首次反應交易日計算。"),
      tiles,info("共 "+m.total+" 筆有效新聞，未分類 "+(m.total-m.scored)+" 筆，人工複核 "+m.reviewed+" 筆。"+
      "有可分類樣本的日期列入可分類日。只有取樣證據且沒有新聞才記零，未採樣保留空值。"));
    const pick=element("select"),list=element("div"),pager=element("div",undefined,"row");
    pick.setAttribute("aria-label","新聞取樣狀態");
    setOptions(pick,[["","全部日期"],...states.map(s=>[s,s])]);
    const days=c.days.slice().reverse(),sources=new Map(c.emptyEvidence.map(r=>[r.published,r]));
    const count=element("span",undefined,"muted");
    let start=0;
    const prev=button("上一頁",()=>{start-=30;draw();}),next=button("下一頁",()=>{start+=30;draw();});
    pager.append(pick,prev,next,count);
    function draw(){
      const matches=days.filter(r=>!pick.value||r.state===pick.value),page=matches.slice(start,start+30);
      prev.disabled=!start;next.disabled=start+30>=matches.length;
      count.textContent=matches.length?(start+1)+" ～ "+(start+page.length)+" ／ "+matches.length+" 天":"無符合日期";
      const table=modelTable(["發布日","狀態","有效新聞","可分類","未分類","取樣依據"],page.map(r=>[
        r.date,r.state,r.count,r.count==null?null:r.scored,r.count==null?null:r.unclassified,
        r.sampled?"快照或補登紀錄":r.state==="未採樣"?"—":"原始新聞"]));
      table.querySelectorAll("tr").forEach((tr,i)=>{
        if(!i)return;
        const src=sources.get(page[i-1].date);
        if(src)tr.cells[5].replaceChildren(referenceLink(src.url,src.source+" ／ "+src.file_id));
      });
      list.replaceChildren(table);
    }
    pick.onchange=()=>{start=0;draw();};draw();
    const detail=fold("逐日新聞取樣紀錄",pager,list);detail.className="ev-sampling";
    box.append(detail,element("h3","產業營收年增率 · "+a.stage),info(a.reason));
    if(a.quarters.length){
      const table=modelTable(["產業","季末","年增率","發布日","首次反應日","策略可用日","來源與版本"],
        a.quarters.map(r=>[r.name||"未註明",r.period,pct(r.value),r.date,r.session,r.known,""]));
      table.classList.add("ev-quarters");
      table.querySelectorAll("tr").forEach((tr,i)=>{
        if(!i)return;
        const r=a.quarters[i-1];
        tr.cells[6].append(referenceLink(r.url,[r.source,r.version_id].filter(Boolean).join(" ／ ")||"原件"));
      });
      box.append(table);
    }
    if(a.last&&a.stage==="未評估")box.append(info("上次可判讀的季末 "+a.last.period+" · "+a.last.stage+"，未沿用至目前。"));
    const link=element("a","前往資料管理中心匯入產業與新聞原件 →");
    link.href="#data?key="+encodeURIComponent(doc.key);box.append(link);
    root.append(box);
  }
  function review(root){
    const m=doc.model,box=panel("新聞來源與人工複核");
    box.append(info(m.version+" · 可分類 "+m.scored+"／"+m.total+"（"+pct(m.coverage==null?null:100*m.coverage)+"） · 來源集中度 HHI "+num(m.concentration)+
      " · "+(m.reviewed?"已複核 "+m.reviewed+" 筆，一致率 "+pct(m.agreement*100):"未經人工驗證")),
      info("主題 · "+counts(m.topics)+"。排除 · "+counts(doc.rejected)),
      fold("來源占比與分層樣本",modelTable(["來源","筆數","占比"],m.sources.map(r=>[r.name,r.n,pct(100*r.share)])),
        modelTable(["類別","分類","總數","已複核"],m.strata)),
      fold("分類混淆矩陣",info("列為原始分類，欄為人工標記。人工結果不回填歷史訊號，複核樣本由使用者選取。"),
        modelTable(["原分類",...m.labels],m.matrix.map((r,i)=>[m.labels[i],...r]))));
    const group=element("select"),label=element("select"),table=element("div"),actions=element("div",undefined,"row");
    group.setAttribute("aria-label","來源類別");label.setAttribute("aria-label","新聞分類");
    setOptions(group,[["","全部來源類別"],...[...new Set(doc.rows.map(r=>r.group))].map(k=>[k,k])]);
    setOptions(label,[["","全部分類"],...m.labels.map(k=>[k,k])]);
    const save=button("儲存複核",()=>{if(edits.size)run("review",{labels:Object.fromEntries(edits)});});
    const pending=element("select");
    pending.setAttribute("aria-label","人工複核進度");
    setOptions(pending,[["","全部進度"],["pending","待複核"],["done","已複核"]]);
    save.disabled=!edits.size;actions.append(group,label,pending,save);
    function render(){
      const rows=doc.rows.filter(r=>(!group.value||r.group===group.value)&&(!label.value||r.label===label.value)&&
        (!pending.value||(pending.value==="done")===!!r.review)).reverse();
      const t=modelTable(["首次反應日","可用日","來源","層級","主題","標題","分類","人工複核"],
        rows.map(r=>[r.session,r.known,r.source,r.tier,r.topic,r.title,r.label,""]));
      t.querySelectorAll("tr").forEach((tr,i)=>{
        if(!i)return;
        const r=rows[i-1],pick=element("select");
        pick.setAttribute("aria-label","複核 "+r.title);
        setOptions(pick,[["","待複核"],...m.labels.map(k=>[k,k])],edits.get(r.id)||r.review||"");
        pick.onchange=()=>{
          if(pick.value&&pick.value!==r.review)edits.set(r.id,pick.value);
          else{edits.delete(r.id);pick.value=r.review||"";}
          save.disabled=!edits.size;save.textContent="儲存複核（"+edits.size+"）";
        };
        tr.cells[5].replaceChildren(referenceLink(r.url,r.title));tr.cells[7].append(pick);
      });
      table.replaceChildren(t);
    }
    group.onchange=label.onchange=pending.onchange=render;render();box.append(actions,table);
    box.append(fold("逐日熱度與情緒樣本",modelTable(["反應日","討論數","可分類","情緒","前 20 日均量","熱度變化","分組"],
      doc.days.slice().reverse().map(r=>[r.date,r.n,r.scored,num(r.score),num(r.baseline),pct(r.heat),counts(r.groups)]))));
    root.append(box);
  }
  function charts(root){
    const box=panel("訊號與股價"),choices=[["近 90 日",90],["近 250 日",250],["全部",0]];
    box.append(info("股價用期初以來漲跌幅，游標顯示原始收盤。情緒曲線採近 7 個交易日的可分類樣本，事件篩選則用單日。"));
    analysisPicker(box,"圖表區間",choices,(slot,n)=>{
      for(const id of [8,9]){
        try{
          chartReader.event(slot,doc,id,chartData.comparison(id,doc,doc.trace.slice(-n)));
        }catch(error){slot.append(info(chartData.titles[id]+" · "+error.message));}
      }
    });
    box.append(fold("產業事件與時點",modelTable(["首次反應","可用日","類別","觀測期","數值","單位","來源"],
      doc.industry.map(r=>[r.session,r.known,r.kind,r.period,num(r.value),r.unit|| (r.series?"%":null),r.source]))));
    root.append(box);
  }
  function render(){
    const root=field("results");root.replaceChildren();selectedEvent=null;
    if(!doc)return;
    const view=doc.windows.find(w=>w.width===Number(field("width").value));
    const box=panel("事件窗比較 · "+doc.key);
    root.classList.add("research-board");root.chartContext={date:doc.end,sources:{0:doc.key+" · "+(doc.market||"本機日線")+" · "+doc.stamp}};
    box.append(info(doc.end+" · "+doc.calendar+" · "+doc.events.length+" 個候選事件 · 研究版本 "+doc.studyVersion.slice(0,12)));
    const control=element("div",undefined,"ev-controls");
    control.append(element("strong",doc.control.label+(doc.proxy?" · "+doc.proxy.key+" ／ "+doc.proxy.stamp:"")),
      info(doc.control.note+"估計窗取前窗之前最多 120 日，至少 60 筆。"),
      info("±"+view.width+" 日 · 重疊排除 "+view.rows.filter(r=>r.overlap).length+" 件 · 有效控制 "+view.summary.controlled+
        " 件 · 非零樣本 "+view.summary.tests+" 件 · "+view.summary.testLimit));
    box.append(control);
    const heads=["視窗／群組","納入","控制有效","事件前","第 0 日","事件後","後期中位","上漲率","日波動","最差回撤","極端反轉","事件後 CAR","校正 p"];
    const summary=(label,s)=>[label,s.n,s.controlled,pct(s.before),pct(s.day),pct(s.after),pct(s.median),pct(s.up),pct(s.volatility),pct(s.worst),s.reversal,num(s.car),s.p==null?"—":s.p.toPrecision(3)];
    box.append(modelTable(heads,[...doc.windows.map(w=>summary("±"+w.width+" 日",w.summary)),...Object.entries(view.groups).map(([k,v])=>summary(k,v))]),
      info("目前 ±"+view.width+" 日 · 排除 "+counts(view.skipped)+"。同期財報或營運報導 "+view.rows.filter(r=>r.filings.length).length+" 件。"));
    if(!doc.events.length)box.append(info(doc.kind==="industry"?"此快照缺少產業事件，請補充產業資料。":"未達篩選條件。請核對每日樣本、來源與熱度涵蓋日。"));
    box.append(fold("估計方法與限制",
      info("公開發布後首個可反應交易日為 0，僅有日期則順延。事件前後報酬分開複利，均不含當日。每日異常報酬 AR 為實際減預期，CAR 為 AR 加總（百分點）。使用調整價，不含成本。"),
      info("取事件前窗之前最多 120 日，以至少 60 筆配對資料估計含截距的線性模型。控制缺價或共線時只報原始報酬。排除與先前納入視窗重疊的事件，保留明細。極端反轉指前期漲跌至少 10% 且後期反向。"),
      info("至少 10 個非零 CAR 才計雙尾符號檢定，按 "+doc.tests+" 項設計比較作 Bonferroni 校正。事件可能受同期財報及其他消息影響，無法推定因果。"),
      info("情緒為 100 × 正負中性分數平均，至少 5 筆。傳聞及未判定不計分。熱度與前 20 個已涵蓋交易日的平均量比較，缺日或零基線不算。歷史發布樣本可能晚取得，回測另驗證可用時間。")));
    if(view.lag.length)box.append(fold("領先與落後相關 · ±"+view.width+" 日",
      info("同一指標與事件前、當日及事件後報酬的 Pearson 相關。排除重疊，多指標同日不混算。少於 10 筆或無變異留空，僅供探索。"),
      modelTable(["指標","筆數","前期","當日","後期"],view.lag.map(r=>[r.measure,r.n,num(r.before),num(r.day),num(r.after)]))));
    const list=view.rows.filter(r=>r.daily?.length);
    const keys=list.map((_,i)=>chartData.eventKey(list,i));
    if(list.length)analysisPicker(box,"事件前後異常報酬",list.map(r=>[r.session+" · "+r.group+(r.overlap?"（重疊）":"")+" · "+r.title,r]),(slot,r)=>{
      if(pageKey()==="events"&&researchContext.value.key===doc.key)
        researchContext.select(researchContext.current(),{event:keys[list.indexOf(r)]});
      selectedEvent={id:r.eventId,width:view.width,session:r.session,estimation:r.estimation,
        overlap:r.overlap,filings:r.filings,ar0:r.ar0,windowCAR:r.windowCAR,postCAR:r.car,
        headers:doc.pathHeaders,rows:r.path};
      slot.classList.add("ev-path");
      chartReader.event(slot,doc,10,chartData.abnormal(doc,view,r));
      slot.append(info("估計期 "+r.estimation[0]+" ～ "+r.estimation[1]+"（"+r.estimation[2]+" 筆） · "+
        (r.overlap?"重疊，排除於統計":"未重疊")+" · 第 0 日 AR "+num(r.ar0)+" · 全窗 CAR "+num(r.windowCAR)+
        " · 事件後 CAR "+num(r.car)+" 個百分點"));
    },keys.indexOf(researchContext.value.event));
    box.append(fold("逐筆事件與控制缺口",modelTable(["日期","群組","標題","重疊","前期","當日","後期","波動","回撤","第 0 日 AR","全窗 CAR","事件後 CAR","估計期與筆數","同期財報","控制缺口"],
      view.rows.map(r=>[r.session,r.group,r.title,r.overlap?"是":"否",pct(r.before),pct(r.day),pct(r.after),pct(r.volatility),pct(r.drawdown),num(r.ar0),num(r.windowCAR),num(r.car),r.estimation?.join(" ／ "),r.filings.join("、"),r.controlGap]))));
    root.append(box);evidence(root);charts(root);review(root);
  }
  function rememberWindow(){
    if(pageKey()!=="events"||researchContext.value.key!==field("key").value)return;
    researchContext.select(researchContext.current(),{
      kind:field("kind").value,threshold:field("threshold").value,heat:field("heat").value,
      window:field("width").value,proxy:field("proxy").value
    });
  }
  function proxies(){
    const key=field("key").value;
    setOptions(field("proxy"),[["","僅大盤"],...latestItems().filter(i=>i.key!==key&&i.key.slice(0,2)===key.slice(0,2)&&["股票","ETF"].includes(i.latest.type))
      .map(i=>[i.key,"大盤＋"+symbolName(i)])],researchContext.value.proxy||"");
  }
  async function run(op="view",extra={}){
    if(busy)return;
    if(doc)drafts.set(doc.key+"/"+doc.stamp,{edits,text:field("content").value});
    const ids=["key","kind","width","heat","threshold","proxy","run","save","export"];
    busy=true;for(const k of ids)field(k).disabled=true;
    field("results").inert=true;
    const status=field("status");status.textContent="正在核對事件與行情…";
    const pick=k=>latestItems().find(i=>i.key===field(k).value);
    try{
      if(!pick("key"))throw Error("請先建立股票或 ETF 快照。");
      const {key,stamp}=pick("key"),proxy=pick("proxy");
      rememberWindow();
      const response=await request("/api/events",{op,key,stamp,proxy:proxy?{key:proxy.key,stamp:proxy.stamp}:null,
        kind:field("kind").value,threshold:+field("threshold").value,heat:+field("heat").value,
        fingerprint:doc?.fingerprint,confirm:op!=="view",...extra});
      const identity=response.key+"/"+response.stamp;
      const switched=doc?.key!==response.key||doc.stamp!==response.stamp;
      if(switched){
        const draft=drafts.get(identity);
        edits=draft?.edits||new Map();
        field("content").value=draft?.text??JSON.stringify(response.content,null,2);
      }
      if(op==="review")edits.clear();
      if(op==="import")field("content").value=JSON.stringify(response.content,null,2);
      doc=response;
      if(op==="import")window.dispatchEvent(new Event("qp-evidence"));
      render();status.textContent=(op==="view"?"已分析":"已儲存")+" · "+doc.stamp+" · "+doc.model.version;
    }catch(e){
      status.textContent=e.message;
      if(op==="view"){doc=null;render();}
    }finally{
      busy=false;field("results").inert=false;
      for(const k of ids)field(k).disabled=false;
      field("save").disabled=field("export").disabled=!doc;
      field("threshold").disabled=field("heat").disabled=field("kind").value!=="sentiment";
      if(refreshPending){refreshPending=false;if(pageKey()==="events")eventPage();}
    }
  }
  return async ()=>{
    if(busy){refreshPending=true;return;}
    if(!started){
      started=true;
      field("key").onchange=()=>{researchContext.choose(field("key").value);proxies();run();};
      for(const id of ["kind","threshold","heat","proxy"])field(id).onchange=()=>run();
      field("width").onchange=()=>{rememberWindow();render();};field("run").onclick=()=>run();
      field("save").onclick=()=>{
        try{
          const content=JSON.parse(field("content").value);
          if(confirm("確認另存 "+doc.key+" 的本機補充版本？會影響後續新回測，不更動既有快照。"))run("import",{content});
        }catch{field("status").textContent="請檢查 JSON 格式。";}
      };
      field("export").onclick=()=>{
        const a=element("a");a.download=doc.key+"-events.json";
        a.href=URL.createObjectURL(new Blob([JSON.stringify({...doc,selectedEvent},null,2)],{type:"application/json"}));
        a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000);
      };
    }
    const key=$("instrument").value;
    setOptions(field("key"),latestItems().filter(i=>["股票","ETF"].includes(i.latest.type)).map(i=>[i.key,symbolName(i)]),key);
    const ctx=researchContext.value;
    for(const k of ["kind","width","threshold","heat"]){
      const value=ctx[k==="width"?"window":k];
      field(k).value=value||field(k).options[0].value;
      if(!field(k).value)field(k).selectedIndex=0;
    }
    proxies();
    if(ctx.proxy&&field("proxy").value!==ctx.proxy){
      doc=null;render();field("status").textContent="指定產業代理無法使用，請重新選擇報酬控制後分析。";return;
    }
    await run();
  };
})();
