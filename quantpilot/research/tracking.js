"use strict";

const trackingPage=(()=>{
  const el=id=>document.getElementById("ft-"+id);
  const pct=n=>n==null?"—":num(n)+"%";
  const u=r=>r.length+(r.unit==="months"?" 個月":" 交易日");
  const basis=b=>b==="adjusted"?"含息等值":"收盤價";
  const p=(text,cls="muted")=>element("p",text,cls);
  function card(title){
    const node=element("section",undefined,"card");
    node.append(element("h2",title));return node;
  }
  function detail(title,...children){
    const node=element("details");
    node.append(element("summary",title),...children);return node;
  }
  const palette=["var(--accent)","var(--risk)","var(--base)"];
  let refreshPending=false;
  let view=null, doc=null, selection="median", initialized=false, busy=false, forward=false, limit=60;
  function chart(title,scope,series,names,source,asof,fan=false){
    const box=card(title);
    box.append(p(scope));
    if(!series.length){box.append(p("此區間沒有可比較的有效樣本。"));return box;}
    const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
    const w=510,h=216,left=66,right=w-15,bottom=h-38;
    svg.setAttribute("viewBox","0 0 "+w+" "+h);svg.setAttribute("role","img");svg.setAttribute("aria-label",title);
    const make=(tag,attrs,parent=svg)=>{
      const n=document.createElementNS(svg.namespaceURI,tag);
      for(const [k,v] of Object.entries(attrs))n.setAttribute(k,v);
      parent.append(n);return n;
    };
    const text=(x,y,value,anchor="start")=>{
      make("text",{x,y,fill:"currentColor","font-size":13,"text-anchor":anchor}).textContent=value;
    };
    const all=series.flatMap(r=>r.values);
    let min=Math.min(0,...all),max=Math.max(0,...all);
    if(min===max){min-=1;max+=1;}
    const x=i=>left+(right-left)*(series.length===1 ? .5:i/(series.length-1));
    const y=v=>bottom-(bottom-15)*(v-min)/(max-min);
    for(let i=0;i<=4;i++){
      const v=min+(max-min)*i/4;
      make("line",{x1:left,x2:right,y1:y(v),y2:y(v),stroke:"var(--line)"});
      text(left-7,y(v)+4,num(v)+(title.includes("誤差")?"":"%"),"end");
    }
    make("line",{x1:left,x2:right,y1:y(0),y2:y(0),stroke:"currentColor",opacity:.5,"stroke-dasharray":"5 3"});
    text(left,h-10,series[0].label);
    if(series.length>1)text(right,h-10,series.at(-1).label,"end");
    const points=k=>series.map((r,i)=>x(i)+","+y(r.values[k]));
    if(fan)for(const k of [0,1]){
      make("polygon",{points:[...points(k),...points(4-k).reverse()].join(" "),fill:palette[0],opacity:k ? .25 : .12});
    }
    for(const k of fan?[2]:names.keys()){
      const color=fan?palette[0]:palette[k];
      make("polyline",{points:points(k).join(" "),stroke:color,"stroke-width":2,fill:"none"});
      if(series.length<20)series.forEach((r,i)=>make("circle",{cx:x(i),cy:y(r.values[k]),fill:color,r:3}));
    }
    const marker=make("line",{y1:10,y2:bottom,stroke:"currentColor","stroke-dasharray":"3 4"});
    const slider=element("input"),read=p("","ft-readout");
    slider.type="range";slider.min=0;slider.max=series.length-1;slider.setAttribute("aria-label",title+"資料點");
    function focus(i){
      marker.setAttribute("x1",x(i));marker.setAttribute("x2",x(i));slider.value=i;
      const r=series[i];
      read.textContent=[r.label,...names.map((n,j)=>n+" "+(title.includes("誤差")?num(r.values[j])+" 百分點":pct(r.values[j])))].join(" · ");
    }
    slider.oninput=()=>focus(+slider.value);
    svg.onpointermove=svg.onclick=e=>{
      const pt=svg.createSVGPoint();pt.x=e.clientX;pt.y=e.clientY;
      const position=pt.matrixTransform(svg.getScreenCTM().inverse()).x;
      focus(Math.min(series.length-1,Math.max(0,Math.round((position-left)/(right-left)*(series.length-1)))));
    };
    focus(series.length-1);
    box.append(svg,slider,read);
    chartBrief(box,title,{scope,asof,source,latest:read.textContent,
      limit:"報酬未扣交易成本。"+(fan?"重抽分位僅供情境分析。":"歷史重播與正式結果分開統計。")});
    return box;
  }
  function pair(points,source,mode){
    const charts=element("div",undefined,"ft-charts"),dates=points.map(r=>r.maturity);
    const range=dates.length?dates[0]+" 至 "+dates.at(-1):"";
    const pointsOf=fn=>points.map(r=>({label:r.maturity,values:fn(r)}));
    charts.append(chart("預測與實際",mode+" · 青綠預測、橙色實際報酬 % · "+range,
      pointsOf(r=>[r.center,r.actual]),["預測","實際"],source,dates.at(-1)),
      chart("預測誤差變化",mode+" · 預測減實際（百分點） · "+range,
        pointsOf(r=>[r.error]),["誤差"],source,dates.at(-1)));
    return charts;
  }
  function stats(rows){
    return modelTable(["範圍","樣本","報酬 MAE","RMSE","MAPE","方向命中","零報酬","價值 MAE","RMSE","MAPE","分位帶筆數","涵蓋率","平均寬度"],
      rows.map(([name,m])=>[name,m.n,num(m.mae),num(m.rmse),pct(m.mape),pct(m.direction),m.zeros,
        num(m.priceMAE),num(m.priceRMSE),pct(m.priceMAPE),m.bands,pct(m.coverage),num(m.width)]));
  }
  function note(currency){
    return p("報酬誤差與寬度用百分點，價值誤差用 "+currency+"。MAPE 排除分母為零的觀測。方向分漲、跌、平。涵蓋率採各期歷史 P10～P90 分位帶。模型未提供方向機率，不計機率校準。");
  }
  function hypothetical(v,source){
    const grid=element("div",undefined,"ft-charts");
    const box=card("三情境報酬區間");
    box.append(p(u(v)+" · 歷史分位 P10、35、65、90，情境不附機率。"));
    if(v.bands.length){
      const first=v.bands[0].low,span=v.bands[2].high-first||1;
      v.bands.forEach((b,i)=>{
        const line=element("div",undefined,"ft-range"),track=element("div",undefined,"ft-track"),bar=element("span");
        bar.style.left=(b.low-first)*100/span+"%";bar.style.width=(b.high-b.low)*100/span+"%";
        bar.style.background=[palette[1],palette[2],palette[0]][i];
        track.append(bar);line.append(element("strong",b.label),track,element("span",pct(b.low)+" ～ "+pct(b.high)));
        line.title=basis(v.basis)+" "+num(b.lowPrice)+" ～ "+num(b.highPrice)+" "+v.currency;
        box.append(line);
      });
      box.append(modelTable(["情境",basis(v.basis)+"下限","上限（"+v.currency+"）"],v.bands.map(b=>[b.label,num(b.lowPrice),num(b.highPrice)])));
      chartBrief(box,"三情境報酬區間",{source,asof:v.origin,scope:"同期限已完成報酬分位，未扣成本，樣本可重疊。",limit:"假設歷史分布延續。結構轉變或公司行動可能使情境失效。"});
    }else box.append(p("有效訓練樣本少於 "+v.minimum+" 筆，請補齊行情或縮短期限。"));
    const fan=v.fan;
    grid.append(box);
    if(fan.reason){
      const empty=card("蒙地卡羅扇形圖");
      const link=element("a","到研究總覽檢查行情缺口");link.href=researchContext.href("overview",{key:v.key,stamp:v.stamp});
      empty.append(p(fan.reason),link);grid.append(empty);
    }else grid.append(chart("蒙地卡羅扇形圖",fan.start+" 至 "+fan.end+" · "+num(fan.paths)+" 條路徑 · 每塊 "+fan.block+
      " 日 · 種子 "+fan.seed+"。深色 P25～75，淺色 P5～95，實線中位數。",fan.points.map(r=>({label:"第 "+r.day+" 日",values:r.values})),
      ["P5","P25","P50","P75","P95"],source,v.origin,true));
    return grid;
  }
  function setupPool(){
    const market=el("market"),input=el("cohorts"),check=el("assess"),save=el("diagnostic");
    const message=el("pool-status"),out=el("pool-result");
    let result=null;
    const download=(data,file)=>transferDesk.save(new Blob([JSON.stringify(data,null,2)],{type:"application/json"}),file);
    const reset=()=>{result=null;save.disabled=true;out.replaceChildren();message.textContent="尚未核對，維持單標的探索。";};
    input.onchange=market.onchange=reset;
    el("template").onclick=async()=>{
      try{download(await request("/api/universe",{op:"template",market:market.value}),"universe-"+market.value+".json");}
      catch(e){message.textContent=e.message;}
    };
    save.onclick=()=>{if(result)download(result,"universe-audit-"+result.digest.slice(0,12)+".json");};
    check.onclick=async()=>{
      reset();check.disabled=input.disabled=market.disabled=true;
      try{
        const file=input.files[0];
        if(!file||file.size>7500000)throw Error("請選擇不超過 7.5 MB 的標的池 JSON。");
        const document=JSON.parse(await file.text());
        const r=await request("/api/universe",{op:"assess",market:market.value,document});
        const summary=r.averages;
        message.textContent=r.market+" · "+r.pool+" · "+r.scope+" · "+r.periods.length+" 期 · 核對日 "+r.asof;
        const values=x=>x?[pct(x.full),pct(x.selected),pct(x.survivors),num(x.selectionGap),num(x.survivorGap)]:Array(5).fill("—");
        const rows=r.periods.map(t=>[t.start+" 至 "+t.end,t.members,t.picked,t.exits.length,...values(t.returns)]);
        if(summary)rows.push(["各期算術平均","—","—","—",...values(summary)]);
        out.append(p("標準化內容 SHA-256　"+r.digest),modelTable(["期間","成分","入選","下市","全體","入選組","僅存續","選股差","存活差"],rows),
          p("每期等權。選股差與存活差分別是入選組、僅存續組減全體的百分點差額。各期平均未複利，不能證明選股能力。"));
        for(const t of r.periods){
          const evidence=detail(t.start+" · 名單版本 "+(t.version||"待核對"),
            p("可用 "+t.known+" · 選入 "+t.selectedAt+" · 結算 "+t.settled));
          for(const [k,url] of Object.entries(t.sources))evidence.append(p((k==="rosterSource"?"成分來源　":"結果來源　")+url));
          out.append(evidence);
          if(t.gaps.length)out.append(p(t.start+" · "+t.gaps.join("、")+(t.missing.length?" · 缺少 "+t.missing.join("、"):""),"ft-warn"));
          if(t.exits.length)out.append(detail(t.start+" · 下市成分 "+t.exits.length+" 檔",
            modelTable(["識別碼","當期代號","下市日","清算後報酬"],t.exits.map(x=>[x.id,x.symbol,x.date,pct(x.pct)]))));
        }
        out.append(p("僅核對使用者提供的日期、筆數及欄位，不連外查證名單真實性。未將本檔當成跨標的模型驗證。"));
        result=r;save.disabled=false;
      }catch(e){message.textContent=(e instanceof SyntaxError?"JSON 無法解析，請核對範本。":e.message)+" 維持單標的探索。";}
      finally{check.disabled=input.disabled=market.disabled=false;}
    };
  }
  function governance(box,rows){
    const run=view.archived||doc.run;
    if(!run){box.append(p("封存試算後可登錄候選與申請審查。"));return;}
    const options=rows.filter(r=>view.models.some(m=>m.model===r.model));
    if(!options.length)return;
    const form=element("div",undefined,"row"),model=element("select"),action=element("select"),reason=element("input");
    model.setAttribute("aria-label","審查模型");action.setAttribute("aria-label","審查動作");
    setOptions(model,options.map(r=>[r.model,r.method]),options[0].model);
    setOptions(action,[["candidate","登錄候選"],["approve","申請核准"],["reject","拒絕"],["pause","暫停"],["rollback","退回基準"]],"candidate");
    reason.placeholder="審查理由";reason.setAttribute("aria-label",reason.placeholder);reason.maxLength=500;
    form.append(model,action,reason,button("提交審查",()=>{
      if(!reason.value.trim()){reason.focus();return;}
      if(window.confirm("追加審查紀錄？基準與預測不會自動變更。"))
        perform("govern",{run,model:model.value,action:action.value,reason:reason.value.trim(),previous:doc.registry.at(-1)?.id});
    }));
    box.append(element("h3","模型登錄與審查"),p("核准須另有登錄後同環境的 30 筆正式配對，整段與最近三窗均勝過中位數，校正後 p < 0.05。"),form);
    for(const r of doc.registry.slice().reverse()){
      const desc=r.specification.model+" · "+r.modelRelease.slice(0,12)+" · "+(r.accepted?r.state:"未通過，維持"+r.state);
      box.append(detail(desc+" · "+r.created,p(r.reason),element("pre",JSON.stringify(r,null,2))));
      if(r.problems.length)box.append(p(r.problems.join("、"),"ft-warn"));
    }
  }
  function competition(box){
    const r=doc?.competition;
    if(!r)return;
    box.append(element("h3","延伸模型實證 · 單標的探索"),
      p(r.candidate?"可再驗證 "+r.candidate+"，不自動替換基準。":"保留簡單基準，尚無穩定增益。","ac-result"),
      p("共同測試 "+r.n+"／"+r.minimum+" 筆 · 簡單基準 "+(r.base||"樣本不足")+" · MAE "+num(r.baseMAE)+" 百分點"),
      modelTable(["模型","可用／範圍","可用率","共同 MAE","耗時（秒）","核對結果"],r.rows.map(x=>[
        x.method,x.available+"／"+x.capacity,x.coverage==null?"—":pct(x.coverage*100),num(x.mae),
        x.seconds==null?"—":x.seconds.toFixed(4),x.reasons.join("、")||"可再驗證"])),
      p("比較校準後相同日期，以隨機漫步、歷史平均與中位數中 MAE 最低者為基準。整段與最近三個不重疊的 10 筆窗口均須較低。可用率至少 "+pct(r.threshold*100)+"，耗時不超過 "+r.seconds+" 秒，缺測不列入。"),
      p("核心模型以全部基準重播為分母，額外選用模型限最近 90 筆。耗時含個別計算與選用工作，不含共同特徵準備，受硬體負載影響。通過後依誤差、可用率、耗時排序。"),
      detail("最近三窗誤差與版本",modelTable(["候選","版本","起訖日","MAE","基準 MAE"],
        r.rows.flatMap(x=>x.windows.map(w=>[x.method,x.version,w.start+" 至 "+w.end,num(w.mae),num(w.base)])))));
    governance(box,r.rows);
  }
  function compare(v,m,source){
    const c=v.comparison, box=card("共同日期與模型穩健性");
    const current=c.rows.find(r=>r.model===m.model);
    competition(box);
    box.append(p(v.key+" · "+v.assetType+" · "+u(v)+" · "+basis(v.basis)+" · "+v.regime+" · 未扣交易成本"),
      p("基準重播 "+c.total+" 筆，已執行模型共同 "+c.origins.length+" 筆，扣除各自校準期後共同測試 "+c.testOrigins.length+" 筆。可用率以基準重播為分母。"),
      modelTable(["模型","個別可用率","排除","共同筆數","MAE","RMSE","方向命中","共同測試 MAE","穩健性"],
        c.rows.map(r=>[r.method,r.share==null?"—":pct(100*r.share),r.excluded,r.stats.n,num(r.stats.mae),
          num(r.stats.rmse),pct(r.stats.direction),num(r.test.mae),r.rolling.note])),
      p(c.testOrigins.length<c.minimum?"共同測試未滿 "+c.minimum+" 筆，無法判定模型優劣。":"僅供比較，不會自動升級或取代模型。","ft-warn"),
      detail("共同樣本完整指標",stats(c.rows.map(r=>[r.method+" · "+r.version,r.stats])),
        stats(c.rows.map(r=>[r.method+" · 校準後",r.test])),note(v.currency)),
      detail("選用模型與執行條件",p("額外模型採單一 CPU 工作、固定種子 "+v.recipe.seed+"，每次最多 90 筆歷史重播及最新一筆，限時 "+v.recipe.timeout+" 秒。"),
        p(v.runtime?.elapsed!=null?"選用模型工作耗時 "+num(v.runtime.elapsed)+" 秒，工作程序尖峰記憶體 "+num(v.runtime.peakMiB)+" MiB。":"未執行額外訓練。"),
        modelTable(["候選","套件","最低成熟樣本","狀態"],v.optional.map(r=>[r.method,r.library+" "+(r.package||""),r.minimum,r.reason||"已執行，詳見個別結果"]))),
      element("h3",m.method+" · 市場環境與誤差"),
      p("依基期前 20 日報酬分組。高於 5% 為上行，低於 −5% 為下行。其餘為盤整，資料不足另列。"),
      stats(Object.entries(current.regimes)),
      p("每 10 筆共同觀測一窗，自最新往前切分。連續 3 窗 MAE 超過歷史中位數模型的 1.2 倍，且各至少多 0.1 個百分點，建議重新驗證。"),
      p(current.rolling.note,current.rolling.alert?"ft-warn":"muted"));
    const periods=current.rolling.windows;
    if(periods.length)box.append(chart("分窗絕對誤差",m.method+" 與中位數基準 · MAE（百分點）",
      periods.map(w=>({label:w.start+" 至 "+w.end,values:[w.mae,w.base]})),["模型","中位數"],source,periods.at(-1).end));
    if(m.impact&&Object.keys(m.impact).length)
      box.append(detail(m.model==="arima"?"最新差分參數":"最新因子貢獻（百分點）",
        modelTable(["項目","數值"],Object.entries(m.impact).map(([k,x])=>[k,x.toFixed(5)]))));
    return box;
  }
  function study(){
    const v=view,root=el("study");root.replaceChildren();
    if(!v)return;
    const source=v.key+" · "+v.source+" · "+v.stamp+" · "+basis(v.basis)+" · "+u(v);
    const box=card(v.comparison?"交易日多模型比較":"月期基準模型比較"),grid=element("div",undefined,"ft-stats");
    const m=v.models.find(r=>r.model===selection)||v.models[2], c=m.calibration;
    selection=m.model;
    box.append(p(v.key+" · "+v.origin+" 收盤 "+num(v.price)+" "+v.currency+" → "+(v.target||"日曆未涵蓋")+
      " · "+u(v)+" · "+basis(v.basis)+" · "+v.source));
    for(const r of v.models){
      const pick=button(r.method,()=>{
        selection=r.model;
        if(researchContext.value.key===v.key&&researchContext.value.stamp===v.stamp)
          researchContext.select(researchContext.current(),{model:selection});
        study();
      });
      pick.setAttribute("aria-pressed",r===m);
      pick.append(element("strong",r.center==null?"暫無估計":pct(r.center)+" · "+num(r.prediction)),
        element("small","區間檢驗 "+r.status+" · 重播 "+r.stats.n+" 筆"));
      grid.append(pick);
    }
    box.append(grid,p(m.assumption+"。"+v.start+" 起，有效訓練 "+(m.train??v.train)+" 筆，訓練截止 "+(m.trainEnd||v.origin)+"。基準排除跨缺口 "+v.omitted+" 筆、無效日 "+v.invalid+" 日。"+
      "同期限報酬可重疊。歷史重播使用目前快照，可能含事後修訂。"+(v.basis==="close"?"收盤報酬未計股息，拆併股可能造成跳動。":"含息等值按基期收盤換算，並非未來成交價。")));
    box.append(stats([["歷史重播",m.stats],["獨立測試",m.testStats]]),note(v.currency));
    if(m.model==="lstm"||m.model==="forest"||m.model==="xgb")box.append(p("選用模型僅供比較，目前未提供個別特徵貢獻。"));
    if(m.failure)box.append(p(m.failure,"ft-warn"));
    if(!m.points.length&&(!m.skips||!v.comparison.total))box.append(p("同一批重播至少需要 "+(v.minimum+2*v.days)+" 筆交易日行情。請補齊資料或縮短期限。","ft-warn"));
    const skip=Object.entries(m.skips||v.skips).map(([k,n])=>k+" "+n+" 筆").join("、");
    box.append(element("h3","區間檢驗 · "+m.status),p(c.reason+"。校準 "+c.fit+"／"+c.target+"，獨立測試 "+c.test+"／"+c.required+
      "。"+(skip?"重播排除 "+skip:""),c.passed?"muted":"ft-warn"));
    if(c.checks.length)box.append(modelTable(["名目水準","容許差（百分點）","獨立測試涵蓋率","平均寬度","通過後的報酬區間"],
      c.checks.map((r,i)=>[r.level+"%",r.tolerance,r.coverage==null?"—":pct(r.coverage*100),num(r.width),
        c.intervals[i]?.bounds.map(pct).join(" ～ ")])));
    const zoom=element("div",undefined,"row");
    zoom.append(element("strong",m.method+" · 歷史重播"));
    for(const n of [20,60,0]){
      const b=button(n?"最近 "+n+" 筆":"全部",()=>{limit=n;study();});
      b.setAttribute("aria-pressed",limit===n);zoom.append(b);
    }
    box.append(detail("逐筆重播與資料版本",p(source+" · "+m.version+" · "+v.calendar+" · "+v.revision+" · "+v.dataVersion+" · "+(v.url||"")),
      modelTable(["基期","到期","訓練筆數","預測","實際","誤差（百分點）"],m.points.slice().reverse().map(r=>[r.origin,r.maturity,r.train,pct(r.center),pct(r.actual),num(r.error)]))));
    root.append(box,...(v.comparison?[compare(v,m,source)]:[]),zoom,pair(m.points.slice(-limit),source+" · "+m.method,"歷史重播"),hypothetical(v,source));
  }
  function formalProgress(root){
    const formal=doc?.formal;
    if(!formal)return;
    const box=card("正式結算 · 共同樣本比較"),select=element("select"),body=element("div");
    box.id="ft-common";
    box.append(p("限同標的、環境、期限、價格口徑、日曆和模型版本組合。按預測日取不重疊期間，每日須全組同版結算。單一標的結果無法代表整體市場。"));
    root.append(box);
    if(!formal.groups.length){
      box.append(p("有效共同樣本 0／"+formal.minimum+" 筆，尚無可比較的正式結算。"));return;
    }
    select.setAttribute("aria-label","正式共同樣本分組");
    setOptions(select,formal.groups.map((g,i)=>[String(i),[g.key,g.assetType,g.regime,u(g),basis(g.basis),g.currency,
      g.calendar,"第 "+(i+1)+" 組",g.n+" 筆"].join(" · ")]),"0");
    select.onchange=()=>{
      const g=formal.groups[Number(select.value)],bar=element("progress");
      bar.max=formal.minimum;bar.value=Math.min(g.n,bar.max);
      bar.setAttribute("aria-label","正式共同樣本進度");
      const gaps=Object.entries(g.skipped).map(([k,v])=>k+" "+v+" 期");
      body.replaceChildren(p("登記 "+g.total+" 期 · 有效共同樣本 "+g.n+" 筆 · 門檻 "+formal.minimum+" 筆"+
        (g.remaining?" · 尚差 "+g.remaining+" 筆，暫不排名":" · 已達比較門檻")),bar,
        p(g.models.map(m=>m.method+" "+m.version).join("　")),
        p(gaps.join(" · ")||"沒有排除期間"));
      if(g.n>=formal.minimum){
        for(const [metric,title] of [["mae","平均絕對誤差（百分點）"],["rmse","均方根誤差（百分點）"],["direction","方向命中率（%）"]]){
          body.append(modelTable(["名次","模型","版本",title],g.rankings[metric].map(r=>[r.rank??"—",r.method,r.version,r.reason||num(r.score)])));
        }
        const pick=element("select"),charts=element("div"),records=new Map(doc.entries.map(e=>[e.original.id,e]));
        pick.setAttribute("aria-label","正式績效圖表分組");
        setOptions(pick,g.models.map((m,i)=>[String(i),m.method+" · "+m.version]),"0");
        pick.onchange=()=>{
          const points=g.pairs.map(sample=>{
            const e=records.get(sample.ids[Number(pick.value)][0]);
            return {...e.original,...e.history.at(-1)};
          });
          charts.replaceChildren(pair(points,g.key+" · "+pick.selectedOptions[0].textContent,"正式共同結算"));
        };
        pick.onchange();body.append(pick,charts);
      }
      if(g.n)body.append(detail("共同樣本與結算識別碼",element("pre",JSON.stringify(g.pairs,null,2))));
    };
    select.onchange();box.append(select,body);
  }
  function diagnostics(root){
    const m=doc.monitor,prior=doc.validations.at(-1),box=card("正式預測 · 模型惡化監測");
    const name=r=>[r.method,r.version,r.assetType,r.regime,u(r),basis(r.basis),r.calendar].join(" · ");
    const format=rows=>modelTable(["模型與分組","有效筆數","模型 MAE","基準 MAE","狀態"],
      rows.map(r=>[name(r),r.n,r.n>=m.block*m.repeats?num(r.modelStats.mae):"—",r.n>=m.block*m.repeats?num(r.baseStats.mae):"—",r.note]));
    box.append(p("同日分批登記須有唯一同版中位數基準及相同結算版本，按日期排除重疊期間。每 "+m.block+" 筆一窗，最近連續 "+m.repeats+
      " 窗的報酬 MAE 超過歷史中位數基準 "+m.ratio+" 倍且各至少多 "+m.floor+" 個百分點才警示。"));
    if(m.alerts)box.append(p(m.alerts+" 組持續落後。請核對資料修訂、模型版本與市場環境，重新驗證後再評估。","quality-warn"));
    if(m.groups.length)box.append(format(m.groups));
    for(const r of m.groups){
      const gap=Object.entries(r.skipped).map(([k,v])=>k+" "+v+" 筆").join(" · ");
      const d=detail(name(r)+" · "+r.note,p("基準版本 "+(r.benchmark||"未配對")+" · "+(gap||"沒有排除樣本")));
      if(r.n>=m.block*m.repeats && r.windows.length)d.append(modelTable(["起算","到期","模型 MAE","基準 MAE","落後達門檻"],
        r.windows.map(w=>[w.start,w.end,num(w.mae),num(w.base),w.worse?"是":"否"])));
      if(r.alert)d.open=true;
      box.append(d);
    }
    const verify=button("重新驗證正式預測",()=>{
      if(confirm("依原始凍結行情重算已結算的報酬、誤差及惡化提示，並另存驗證紀錄？不會重新訓練或修改原預測。"))
        perform("revalidate",{prior:prior?.id??null,signature:m.signature});
    });
    verify.id="ft-revalidate";
    box.append(verify,p("使用每筆最新結算或更正的凍結資料。待到期與無法判定的紀錄仍保留。重新驗證不代表模型已通過。"));
    for(const log of [...doc.validations].reverse()){
      const d=detail(new Date(log.created).toLocaleString("zh-TW")+" · 核對一致 "+log.verified.length+
        "／"+log.total+" · 失敗 "+log.failures.length+" · 未結算或排除 "+(log.total-log.verified.length-log.failures.length),
        p("執行 ID "+log.run+" · 程式版本 "+log.revision+" · "+log.calendar),format(log.assessment.groups));
      for(const error of log.failures)d.append(p(error.id+" · "+error.reason,"quality-warn"));
      if(log.id===doc.validationId)d.open=true;
      box.append(d);
    }
    root.append(box);
  }
  function ledger(){
    const root=el("ledger"),box=card("正式預測紀錄 · 全部期限");
    root.replaceChildren(box);
    el("forward").textContent="正式追蹤"+(doc?.monitor?.alerts?" · "+doc.monitor.alerts+" 組警示":"");
    formalProgress(box);
    if(!doc?.entries.length){
      box.append(p("此標的尚無正式紀錄。建立後會保存當下可用模型與資料版本，歷史重播不列入正式績效。"));return;
    }
    diagnostics(box);
    const entries=doc.entries;
    const counts={};
    for(const e of entries)counts[e.state]=(counts[e.state]||0)+1;
    box.append(p(Object.entries(counts).map(([k,n])=>k+" "+n+" 筆").join("　")+" · 每次核對只處理此標的已到期、仍未結算的預測。"));

    box.append(detail("各組待結算與排除數",modelTable(["模型","環境","期限","口徑","待到期或待結算","排除或缺價","已計分"],
      doc.groups.map(g=>[g.method,g.regime,u(g),basis(g.basis),g.pending,g.excluded,g.stats.n]))));
    const filter=element("select");filter.setAttribute("aria-label","正式紀錄狀態");
    setOptions(filter,[["","所有狀態"],...Object.keys(counts).map(k=>[k,k])],"");
    const list=element("div");
    function draw(){
      list.replaceChildren();
      for(const entry of entries){
        if(filter.value && entry.state!==filter.value)continue;
        const r=entry.original,last=entry.history.at(-1);
        const review=entry.calendarReview;
        const item=detail(r.origin+" → "+r.target+"　"+r.method+" · "+u(r)+" · "+basis(r.basis)+"　"+entry.state+
          (review&&!review.approved?" · 日曆待核對":"")+
          "　"+pct(r.center)+(last?.actual!=null?" → "+pct(last.actual):""));
        item.className="ft-history";
        item.append(p("建立 "+r.created+" · 到期 "+r.due+" · 基價 "+num(r.price)+" → "+basis(r.basis)+" "+num(r.prediction)+" "+r.currency),
          p(r.assumption+"。"+r.invalidation+"。"+(last?.reason||"")));
        if(r.modelRelease)item.append(detail("模型版本 "+r.modelRelease.slice(0,12)+" · 來源與修訂鏈",
          p("原始資料 "+r.dataVersion),element("pre",JSON.stringify(r.specification,null,2)),
          ...entry.history.map(h=>p(h.id+" ← "+(h.previous||r.id)+" · "+h.releaseRef+" · "+h.dataVersion))));
        if(review)item.append(calendarReviewPanel(review,button("確認接續日曆",()=>{
          if(window.confirm("確認此筆預測接續 "+review.after+"？原到期日不變，結算須另行確認。"))
            perform("calendar",{id:r.id,signature:review.signature});
        })));
        if(entry.history.length)item.append(modelTable(["登記時間","狀態","到期收盤","實際報酬","誤差（百分點）","原因"],
          entry.history.map(h=>[h.created,h.state,num(h.close),pct(h.actual),num(h.error),h.correction||h.reason])));
        for(const n of entry.reviews)item.append(p(n.created+" · "+n.reason));
        const action=element("div",undefined,"row"),reason=element("input");
        reason.type="text";reason.maxLength=500;reason.placeholder="填寫註記或更正原因";reason.setAttribute("aria-label",reason.placeholder);
        function submit(op){
          if(!reason.value.trim()){reason.focus();reason.required=true;reason.reportValidity();return;}
          if(op==="correct"&&!window.confirm("使用最新快照追加更正？原始預測與先前結算仍會保留。"))return;
          perform(op,{id:r.id,reason:reason.value.trim(),previous:last?.id});
        }
        action.append(reason,button("追加註記",()=>submit("review")));
        if(entry.state==="已結算"&&(!review||review.approved))action.append(button("用新版行情更正",()=>submit("correct")));
        item.append(action,detail("原始預測、結算與註記",element("pre",JSON.stringify(entry,null,2))));
        list.append(item);
      }
    }
    filter.onchange=draw;draw();box.append(filter,list);

  }
  function tab(on){
    forward=on;el("study").hidden=on;el("ledger").hidden=!on;
    el("replay").setAttribute("aria-pressed",!on);el("forward").setAttribute("aria-pressed",on);
  }
  function lock(flag){
    busy=flag;
    for(const k of ["key","term","basis","preview","history"])el(k).disabled=flag;
    el("extra").disabled=flag||el("term").value.startsWith("months");
    el("archive").disabled=flag||!view||!!view.archived;
    el("open").disabled=flag||!el("history").value;
    el("issue").disabled=flag||!view||!!view.blocked||!!view.archived;
    el("export").disabled=flag||!doc;
    el("settle").disabled=flag||!doc?.entries.some(r=>!["待到期","已結算"].includes(r.state));
    for(const control of el("ledger").querySelectorAll("button"))control.disabled=flag;
  }
  function showTerms(calendar){
    const term=el("term"),hint=el("calendar");
    for(const option of term.options){
      option.dataset.label??=option.textContent;
      const item=calendar?.targets[option.value];
      option.textContent=option.dataset.label+(item&&!item.target?" · 僅重播（日曆未涵蓋）":"");
      option.title=item?.target?"到期 "+item.target:"";
    }
    hint.textContent="";
    if(!calendar)return;
    const date=calendar.targets[term.value]?.target;
    hint.className=date?"muted":"ft-warn";
    hint.textContent=calendar.market+" · "+calendar.calendar+" 核對至 "+calendar.through+" 年底 · 基期 "+calendar.origin+
      (date?" · 預計到期 "+date:" · 所選期限超出日曆，僅可歷史重播，無法建立正式預測。");
  }

  async function perform(op,extra={}){
    if(busy)return;
    const key=el("key").value,stamp=latestItems().find(r=>r.key===key)?.stamp;
    const status=el("status");
    if(op==="preview"||op==="open"){
      showTerms(null);
      doc=view=null;el("info").textContent="";el("study").replaceChildren();el("ledger").replaceChildren();
    }
    lock(true);status.className="muted";status.textContent="正在核對本機資料…";
    try{
      if(!stamp)throw Error("請先新增股票或 ETF 研究。");
      const [unit,length]=el("term").value.split("-");
      const params={key,stamp,unit,length:Number(length),basis:el("basis").value,extra:unit==="sessions"?el("extra").value:"none"};
      if(op==="preview"){
        try{showTerms(await request("/api/tracking",{op:"terms",key,stamp,basis:params.basis}));}
        catch(e){el("calendar").textContent="暫無期限提示 · "+e.message;}
      }
      const response=await request("/api/tracking",{...params,op,confirm:op!=="preview",fingerprint:view?.fingerprint,...extra});
      if(pageKey()==="tracking"&&researchContext.value.key===key&&response.view?.stamp===stamp){
        const v=response.view;
        researchContext.select(researchContext.current(),{basis:v.basis,study:v.archived||"",
          term:v.unit+"-"+v.length,extra:v.recipe?.extra||params.extra,
          model:v.models.find(m=>m.model===selection)?.model||v.models[2]?.model});
      }
      doc=response;
      setOptions(el("history"),response.studies?.length?response.studies.map(s=>[s.run,s.term+" · "+new Date(s.created).toLocaleString("zh-TW")+" · "+s.run.slice(0,8)]):[["","尚未封存"]],response.run||extra.run);
      if(response.view){
        view=response.view;
        if(view.archived){el("term").value=view.unit+"-"+view.length;el("basis").value=view.basis;el("extra").value=view.recipe?.extra||"none";}
        study();
        el("info").textContent=view.archived?"正在查看封存試算 "+view.archived+" · 原快照 "+view.stamp+"。請用最新快照重新試算後再建立正式預測。":(view.blocked?view.blocked+"。":"")+"只在確認後登記可用模型。更新研究後手動核對到期結果，重複核對不重複計分。";
      }else if(view)doc.view=view;
      ledger();
      if(op!=="preview")tab(!["open","archive","govern"].includes(op));
      status.textContent=op==="govern"?(doc.registry.at(-1).accepted?"已追加審查紀錄":"審查未通過，已保存原因"):op==="revalidate"?"已另存重新驗證結果 "+response.validationId.slice(0,12):op==="archive"?"已封存試算 "+response.run:op==="open"?"已載入封存試算":op==="preview"?"":response.changed?"已追加 "+response.changed+" 筆紀錄。":"沒有新增紀錄，原始資料已保留。";
    }catch(e){
      status.textContent=e.message;status.className="ft-warn";
      if(op==="preview"&&key){
        try{doc=await request("/api/tracking",{op:"list",key});ledger();tab(true);}catch{doc=null;}
      }
    }finally{
      lock(false);
      if(refreshPending){refreshPending=false;if(pageKey()==="tracking")trackingPage();}
    }
  }
  return async ()=>{
    if(busy){refreshPending=true;return;}
    if(!initialized){
      setupPool();
      for(const k of ["key","term","basis","extra"])el(k).onchange=()=>{
        researchContext.choose(el("key").value,{basis:el("basis").value,study:"",term:el("term").value,extra:el("extra").value});
        tab(false);perform("preview");
      };
      el("preview").onclick=()=>{tab(false);perform("preview");};
      el("archive").onclick=()=>perform("archive");
      el("open").onclick=()=>perform("open",{run:el("history").value});
      el("forward").onclick=()=>tab(true);el("replay").onclick=()=>tab(false);
      el("issue").onclick=()=>{
        if(!view)return;
        const n=view.models.filter(m=>m.center!=null).length;
        if(window.confirm("登記 "+view.key+" 的 "+n+" 個可用模型（含未通過區間檢驗的探索模型）？基期 "+view.origin+"，到期 "+view.target+"，"+basis(view.basis)+"。正式預測將永久保留。"))perform("issue");
      };
      el("settle").onclick=()=>{
        if(window.confirm("使用最新本機快照核對此標的所有已到期紀錄？"))perform("settle");
      };
      el("export").onclick=()=>{
        if(!doc)return;
        const a=element("a");a.download=el("key").value+"-forecasts.json";
        a.href=URL.createObjectURL(new Blob([JSON.stringify(doc,null,2)],{type:"application/json"}));
        a.click();setTimeout(()=>URL.revokeObjectURL(a.href),3000);
      };
      initialized=true;
    }
    const {key:selected,basis:priceBasis,study:studyRun}=researchContext.value;
    selection=researchContext.value.model||"median";
    for(const name of ["term","extra"]){
      const control=el(name);
      control.value=researchContext.value[name]||control.options[0].value;
      if(!control.value)control.selectedIndex=0;
    }
    el("basis").value=priceBasis==="close"?"close":"adjusted";
    el("history").onchange=()=>lock(busy);
    setOptions(el("key"),latestItems().filter(r=>["股票","ETF"].includes(r.latest.type)).map(r=>[r.key,symbolName(r)]),selected);
    tab(forward);await perform(studyRun?"open":"preview",studyRun?{run:studyRun}:{});
  };
})();
