"use strict";
// Each tab shares a single read-only response, pinned to the selected research stamp.
function analyticsPanel(item,d){
  const root=panel("進階研究"), tabs=element("div",undefined,"periods"),body=element("div");
  root.classList.add("analytics");
  const help=button("功能說明",()=>{
    const current=tabs.querySelector('[aria-pressed="true"]');
    openGuide(current?.dataset.study||"籌碼與量價");
  },"quiet");
  help.setAttribute("aria-haspopup","dialog");
  root.querySelector("h2").append(help);
  const pages={"籌碼與量價":flowView,"產業與總經":industryTrends,"議題與預期":topicView,
    ...(d.type==="ETF"?{"ETF 結構":fundTrends}:{}),"報酬日曆":returnView,"情境試算":scenarioLab};
  let pending,quant;
  const extra={"預測實驗室":"forecast","樣本外驗證":"validation","蒙地卡羅":"simulation","組合風險":"portfolio"};
  for(const [title,kind] of Object.entries(extra)){
    pages[title]=async slot=>{
      quant??=request("/api/quant/"+item.key+"/"+item.stamp);
      await quantView(slot,await quant,d,item,kind);
    };
  }
  const cache=new Map();
  for(const [title,render] of Object.entries(pages)){
    const b=button(title,async()=>{
      for(const btn of tabs.children)btn.setAttribute("aria-pressed",String(btn===b));
      if(cache.has(title)){body.replaceChildren(cache.get(title));return;}
      const slot=element("div","讀取本機快照…");
      body.replaceChildren(slot);cache.set(title,slot);
      try{
        const view=element("div");
        if(extra[title])await render(view);
        else{
          pending??=request("/api/analytics/"+item.key+"/"+item.stamp);
          render(view,await pending,d,item);
        }
        slot.replaceChildren(view);
      }catch(e){
        pending=null;quant=null;cache.delete(title);slot.replaceChildren(element("p","無法載入，請重試。"+e.message,"error"));
      }
    },"quiet");
    b.dataset.study=title;
    b.setAttribute("aria-pressed","false");tabs.append(b);
  }
  body.append(element("p","選擇上方項目查閱本機資料或調整情境。試算預設不儲存，可在組合風險手動凍結版本。","muted"));
  root.append(tabs,body);
  const editor=industryEditor(item);
  editor.querySelector("summary").textContent="補充產業、籌碼、評級及基金資料";
  root.append(editor);
  return root;
}
function analysisPicker(root,label,entries,render,initial=0){
  const box=element("label",label+"　"),sel=element("select"),detail=element("div");
  sel.setAttribute("aria-label",label);box.append(sel);
  entries.forEach(([name],i)=>sel.add(new Option(name,String(i))));
  sel.onchange=()=>{detail.replaceChildren();render(detail,entries[sel.selectedIndex][1]);};
  root.append(box,detail);
  if(entries.length){sel.selectedIndex=Math.max(0,initial);sel.onchange();}
}
function datedSource(root,ref,caption){
  const row=element("small",caption+" · ","muted");
  row.append(referenceLink(ref?.url,[ref?.source||"本機快照",ref?.published||ref?.event_date].filter(Boolean).join(" · ")));
  root.append(row);
}
function signalPlot(root,title,rows,keys,labels,bar=false){
  root.append(element("h3",title));
  const points=rows.map(r=>({date:r.date,values:[...keys.map(k=>r[k]),...(bar?[0]:[])],
    note:labels.map((l,i)=>l+" "+num(r[keys[i]])).join(" · ")+(r.note?" · "+r.note:""),
    events:r.ref?.url?[{...r.ref,level:"來源",source:r.ref.source||"本機資料",title:r.ref.title||"原文"}]:[]}));
  if(!rows.some(r=>keys.some(k=>Number.isFinite(r[k])))){
    root.append(element("p","缺少可核對的觀測值。","muted"));
    chartBrief(root,title,{latest:"無有效樣本",scope:"資料不足，無法繪圖"});return;
  }
  if(!bar){
    if(keys.length>1)root.append(element("small",labels.map((s,i)=>["綠","藍","紫","橘"][i]+" · "+s).join("　")));
    seriesPlot(root,points,title,studyColors.slice(0,keys.length));return;
  }
  observations(root,points,{title,paint({w,x,y,line}){
    points.forEach((p,i)=>{
      const v=p.values[0];
      if(Number.isFinite(v))line(x(i),y(0),x(i),y(v),v>=0?"var(--up)":"var(--down)",Math.min(36,w*.65));
    });
  }});
}
function flowView(root,a,d){
  const keys={total:"三大法人合計",foreignNet:"外陸資（不含外資自營商）",trust:"投信",dealer:"自營商"};
  if(d.type==="ETF")Object.assign(keys,{units:"申贖單位",amount:"估計淨申贖額"});
  const unit=k=>k==="amount"?d.currency:k==="units"?"單位":"股";
  const balances={foreign:"外資持股",large:"大戶持股",margin:"融資餘額",short:"融券餘額"};
  const windows=Object.entries(a.windows);
  root.append(element("h3","期間流量 · 已觀測合計與涵蓋日數"));
  const summary=Object.entries(keys).map(([k,name])=>[name+"（"+unit(k)+"）",...windows.map(([,w])=>{
    const s=w.summary[k];return num(s.sum)+" · "+s.count+"/"+w.days.length+" 日"+(w.partial?" *":"");
  })]);
  if(d.type!=="指數")root.append(modelTable(["淨額",...windows.map(([n])=>n+" 日")],summary));
  const stocks=Object.entries(balances).map(([k,name])=>[name+"（"+(["large","foreign"].includes(k)?"%":"張")+"）",
    ...windows.map(([,w])=>{
      const points=w.balances.filter(r=>Number.isFinite(r[k]));
      if(!points.length)return "—";
      return num(points.at(-1)[k])+" · Δ "+(points.length>1?num(points.at(-1)[k]-points[0][k]):"—")+" · "+points.length+" 筆";
    })]);
  if(a.sources.length)root.append(modelTable(["期末存量 · 首末差",...windows.map(([n])=>n+" 日")],stocks));
  root.append(element("small","按日曆日回看。分母為快照內實有日線，* 表示行情未涵蓋全期。缺日只加總可配對部分，未補零。","muted"));
  analysisPicker(root,"資金期間",windows.reverse().map(([n,w])=>[n+" 日",w]),(view,w)=>{
    const rows=w.days;
    datedSource(view,a.ref,w.start+" 至 "+w.end+" · "+rows.length+" 筆行情");
    const entries=Object.entries(keys).filter(([k])=>w.summary[k].count).map(([k,name])=>[name,k]);
    if(entries.length)analysisPicker(view,"流量項目",entries,(plot,k)=>{
      const details=w.summary[k],unitName=unit(k);
      plot.append(element("p","已觀測 "+details.count+"／"+rows.length+" 日 · 合計 "+num(details.sum)+" "+unitName+
        (details.count<rows.length||w.partial?" · 部分涵蓋，無法確認全期流量":"")));
      const points=k==="amount"||k==="units"?rows.map(r=>({...r,ref:a.fund.activity.find(x=>x.date===r.date)?.ref})):rows;
      const split=element("div",undefined,"analysis-pair"),left=element("div"),right=element("div");
      split.append(left,right);plot.append(split);
      signalPlot(left,"每日淨額 · "+unitName,points,[k],[keys[k]],true);
      signalPlot(right,"已觀測累積 · "+unitName,points,[k+"Sum"],["累積"]);
      if(rows.length>=2&&details.count===rows.length&&!w.partial){
        const delta=100*(rows.at(-1).price/rows[0].price-1);
        const same=delta*details.sum;
        plot.append(element("p","期內首末還原價變化 "+pct(delta)+" · "+
          (same>0?"價格方向與淨流量方向一致":same<0?"價格方向與淨流量方向相反":"未見明確方向")+"。僅供交叉檢視。"));
      }
    });else view.append(element("p","無匹配的法人或申贖資料，成交量不能代替淨買賣超。","muted"));
    const paired=element("div",undefined,"analysis-pair"),left=element("div"),right=element("div");
    paired.append(left,right);
    let obv=0;
    const mapped=rows.map((r,i)=>{
      if(!Number.isFinite(r.volume)||r.volume<0)obv=null;
      else if(obv===null)obv=0;
      else if(i)obv+=Math.sign(r.price-rows[i-1].price)*r.volume;
      return {...r,ref:a.ref,obv,note:"收盤 "+num(r.price)+" "+d.currency};
    });
    signalPlot(view,d.type==="指數"?"指數點位":"還原收盤 · "+d.currency,mapped,["price"],["收盤"]);
    view.append(paired);
    signalPlot(left,"成交量 · 來源單位",mapped,["volume"],["量"],true);
    signalPlot(right,"OBV · 期初及缺量後從零起算",mapped,["obv"],["OBV"]);
    view.append(element("h3","持股與槓桿 · 期末存量"));
    const options=[];
    for(const [k,name] of Object.entries(balances)){
      const series=w.balances.filter(r=>Number.isFinite(r[k]));
      const ref=a.sources.find(r=>r.title===(k==="margin"||k==="short"?"融資融券":name));
      if(series.length)options.push([name,{points:series.map(r=>({...r,ref})),k,name,unit:["foreign","large"].includes(k)?"%":"張"}]);
      for(const s of a.series.filter(s=>s.metric===name)){
        const points=s.points.filter(r=>r.period>=w.start&&r.period<=w.end).map(r=>({...r,date:r.period,ref:{...r,title:r.name+" · 發布 "+r.date}}));
        if(points.length)options.push([name+" · "+s.name,{points,k:"value",name,unit:s.unit}]);
      }
    }
    if(options.length)analysisPicker(view,"存量指標",options,(plot,{points,k,name,unit})=>{
      const last=points.at(-1);
      signalPlot(plot,name+" · "+unit,points,[k],[name]);
      plot.append(element("p",points[0].date+" 至 "+last.date+" · "+points.length+" 筆 · 期末 "+num(last[k])+unit+
        (points.length>1?" · 首末差 "+num(last[k]-points[0][k])+(unit==="%"?" 個百分點":unit):" · 單筆無法比較")));
    });
    const missing=Object.values(balances).filter(name=>!options.some(([,s])=>s.name===name));
    if(missing.length)view.append(element("p","此期間未取得 "+missing.join("、")+"。","muted"));
    view.append(element("small","大戶預設取超過 100 萬股級距，需資料權限。持股比例及餘額只比較實有觀測，不逐日累加。","muted"));
    for(const ref of a.sources)datedSource(view,ref,ref.title);
  });
}

function evidenceSeries(root,series,label){
  if(!series.length){root.append(element("p","尚無附日期及來源的"+label+"。可由下方補充資料。","muted"));return;}
  analysisPicker(root,label,series.map(s=>[s.metric+" · "+s.name+"（"+s.unit+"）",s]),(view,s)=>{
    const values=s.points.map(r=>({...r,date:r.period,ref:{url:r.url,title:s.name,source:r.source}}));
    const last=values.at(-1);
    signalPlot(view,s.name+" · "+s.unit,values,["value"],[s.metric]);
    view.append(element("p",last.date+" · "+num(last.value)+s.unit+
      (values.length>1?" · 較前期 "+num(last.value-values.at(-2).value)+(s.unit==="%"?" 個百分點":s.unit):" · 缺少可比前期")));
    const list=element("details");list.append(element("summary","逐期原文、發布日期與假設 · "+values.length+" 筆"));
    const table=modelTable(["資料期","數值","發布或取得日","依據與假設","原文"],s.points.slice().reverse().map(r=>[
      r.period,num(r.value)+s.unit,r.date||"未知",[r.status,r.note].filter(Boolean).join(" · "),""]));
    for(const [i,r] of s.points.slice().reverse().entries())table.querySelector("table").rows[i+1].cells[4].append(referenceLink(r.url,r.source));
    list.append(table);view.append(list);
  });
}
function tintCell(cell,value,scale,market=false){
  const color=value===0?"--muted":market?(value>0?"--up":"--down"):(value>0?"--accent":"--risk");
  if(Number.isFinite(value))cell.style.background="color-mix(in srgb,var("+color+") "+
    Math.min(48,6+Math.abs(value)*42/scale)+"%,var(--card))";
}
function industryTrends(root,a,d){
  const allowed=["產業成長","產業規模","市占率","供給","需求","庫存","資本支出","總經"];
  const series=a.series.filter(s=>allowed.includes(s.metric));
  root.append(element("h3",d.industry.sector+" · "+d.industry.cycle),element("p",d.industry.reason,"muted"));
  evidenceSeries(root,series,"產業與總經指標");
  const missing=allowed.filter(k=>!series.some(s=>s.metric===k));
  if(missing.length)root.append(element("p","尚缺 "+missing.join("、")+"。","muted"));
  if(series.length>1){
    const options=series.map(s=>[s.name+" · "+s.unit,s]);
    root.append(element("h3","雙指標比較"));
    analysisPicker(root,"第一指標",options,(panel,one)=>analysisPicker(panel,"第二指標",options.filter(([,s])=>s!==one),(view,two)=>{
      const byMonth=s=>new Map(s.points.map(r=>[r.period.slice(0,7),r]));
      const left=byMonth(one),right=byMonth(two);
      const points=[...left.keys()].filter(k=>right.has(k)).map(k=>({date:k,a:left.get(k).value,b:right.get(k).value,
        note:"原始觀測日 "+left.get(k).period+"／"+right.get(k).period}));
      if(!points.length){view.append(element("p","沒有相同觀測月份。","muted"));return;}
      if(one.unit!==two.unit){
        const first={...points[0]};
        if(first.a<=0||first.b<=0){view.append(element("p","不同單位且共同首期非正，無法換算。","muted"));return;}
        for(const p of points){p.a*=100/first.a;p.b*=100/first.b;}
      }
      signalPlot(view,"共同月份末筆 · "+(one.unit===two.unit?one.unit:"首期設為 100"),points,["a","b"],[one.name,two.name]);
      for(const s of [one,two]){
        const r=byMonth(s).get(points.at(-1).date);
        datedSource(view,r,s.name+" · "+r.period+" · "+r.note);
      }
    }));
  }
  root.append(element("h3","關聯熱圖 · 變化量相關係數"),element("small","最多 16 組。每月取末筆觀測，按兩端月份都一致的差分配對。至少 6 組且雙方有變化才計算。綠色為正，橘色為負。點選格子查閱期間與原文。","muted"));
  const ids=[...new Set(a.relations.flatMap(r=>[r.i,r.j]))],label=i=>a.series[i].name;
  if(!ids.length){root.append(element("p","至少需要兩組可比較序列。","muted"));return;}
  const grid=modelTable(["指標",...ids.map(label)],ids.map(i=>[label(i),...ids.map(()=>"")]));
  const info=element("div",undefined,"readout");
  const lookup=new Map(a.relations.map(r=>[[r.i,r.j].join(),r]));
  const table=grid.querySelector("table");
  ids.forEach((i,y)=>ids.forEach((j,x)=>{
    const cell=table.rows[y+1].cells[x+1];
    if(i===j){cell.textContent="·";return;}
    const pair=lookup.get([Math.min(i,j),Math.max(i,j)].join());
    tintCell(cell,pair.value,1);
    cell.append(button(num(pair.value)+" · "+pair.n,()=>{
      info.replaceChildren(element("p",label(i)+" × "+label(j)+" · "+(pair.start?pair.start+" 至 "+pair.end:"沒有相同期間")+
        " · "+pair.n+" 組"+(pair.value==null?" · 配對不足或變化量固定":" · 關聯不代表因果")));
      for(const k of [i,j]){
        const s=a.series[k],r=s.points.filter(p=>p.period.startsWith(pair.end||"")).at(-1);
        info.append(referenceLink(r.url,s.name+" · "+r.source+" · "+r.period+" · "+r.note));
      }
    },"quiet"));
  }));
  root.append(grid,info);
  chartBrief(root,"產業指標關聯矩陣",{latest:a.relations.length+" 組配對"});
}

function topicView(root,a,d){
  const events=d.moodDetail.events||[],topics=new Map();
  const categories=["已確認利多","潛在利多","中立事件","潛在利空","已確認利空","未經證實的傳聞","方向待核對"];
  const filter=element("div",undefined,"row switches"),matches=element("div",undefined,"review-events");
  root.append(element("h3","近 90 日事件分類"),element("p","已確認限有明確方向的官方原文，AI 引用或媒體判讀列為潛在。傳聞不計分，無法判讀的事件單獨列出。點選分類檢視原文。","muted"),filter,matches);
  for(const category of categories){
    const group=events.filter(e=>e.category===category);
    const b=button(category+" "+group.length,()=>{
      for(const el of filter.children)el.setAttribute("aria-pressed",String(el===b));
      matches.replaceChildren(...group.map(e=>referenceLink(e.url,e.date+" · "+e.source+" · "+e.title)));
    },"quiet");
    b.disabled=!group.length;filter.append(b);
  }
  const rules=[["財報與獲利",/財報|營收|獲利|EPS|earnings|revenue/i],["產能與需求",/產能|需求|訂單|demand|capacity/i],
    ["股利與配息",/配息|股利|dividend/i],["政策與利率",/政策|利率|關稅|tariff|rates/i],["評級與目標價",/評級|目標價|升評|降評|upgrade|downgrade|price target/i]];
  for(const e of events){
    const key=rules.find(([,r])=>r.test(e.title))?.[0]||e.kind||"其他";
    if(!topics.has(key))topics.set(key,[]);
    topics.get(key).push(e);
  }
  root.append(element("h3","熱門議題與情緒熱圖"),element("p",d.date+" · 標題以首個命中議題分類，其餘沿用事件類別。每格為情緒指數與有效／全部事件數，未滿 5 筆不評分。點選格子核對原文。","muted"));
  const ordered=[...topics].sort((a,b)=>b[1].length-a[1].length);
  const peak=ordered[0]?.[1].length;
  for(const [name,items] of ordered.slice(0,6)){
    const row=element("div",undefined,"rating-row"),track=element("span"),bar=element("i");
    bar.style.width=100*items.length/peak+"%";track.append(bar);
    row.append(element("span",name),track,element("strong",items.length+" 件"));root.append(row);
  }
  if(ordered.length)chartBrief(root,"熱門議題",{latest:ordered[0][0]+" · "+peak+" 件"});
  const grid=modelTable(["議題","7 日","30 日","90 日"],ordered.map(([name])=>[name,"","",""]));
  const details=element("div",undefined,"review-events");
  ordered.forEach(([,items],i)=>[7,30,90].forEach((days,j)=>{
    const filtered=items.filter(e=>Date.parse(d.date)-Date.parse(e.date)<days*86400000&&e.date<=d.date);
    const valid=filtered.filter(e=>Number.isFinite(e.score)),n=valid.length;
    const value=n<5?null:100*valid.reduce((v,e)=>v+e.score,0)/n;
    const cell=grid.querySelector("table").rows[i+1].cells[j+1];
    tintCell(cell,value,100);
    cell.append(button(num(value)+" · "+n+"/"+filtered.length,()=>{
      details.replaceChildren(element("strong",ordered[i][0]+" · "+days+" 日 · "+filtered.length+" 件"));
      for(const e of filtered){
        const row=element("div",undefined,"event");
        row.append(referenceLink(e.url,e.title),element("small",[e.date,"事件日 "+(e.actual||"未知"),e.source,e.level,e.category,e.status,e.direction,e.method,"價格反映 "+(e.priced||"未知")].join(" · ")));
        details.append(row);
      }
    },"quiet"));
  }));
  if(events.length){root.append(grid,details);chartBrief(root,"議題情緒熱圖",{latest:events.length+" 件 · "+topics.size+" 個主題",asof:d.date});}else root.append(element("p","未收錄有效日期的事件。"));
  for(const label of ["評級","市場預期"])evidenceSeries(root,a.series.filter(s=>s.metric===label),label);
  root.append(element("small","評級需註明量尺與方向，預期需為同一目標期間。新聞標題不轉成法人共識。","muted"));
}

function fundTrends(root,a,d){
  const f=a.fund;
  root.append(element("h3","地區配置 · 占基金權重"),element("small","僅使用持倉明列地區或補充資料。未分類的權重保留空白。","muted"));
  let regions=Object.entries(f.regions);
  const sources=a.series.filter(s=>s.metric==="地區權重").flatMap(s=>s.points).sort((x,y)=>x.period.localeCompare(y.period));
  if(regions.length)datedSource(root,f.holdingRef,"持股明細");
  else if(sources.length){
    const latest=sources.filter(p=>p.period===sources.at(-1).period);
    regions=latest.map(r=>[r.name,r.value]);
    latest.forEach(r=>datedSource(root,{...r,published:r.date},r.name+" · "+r.period+" · "+r.note));
  }
  const total=regions.reduce((v,[,weight])=>v+weight,0);
  if(total>0&&total<=100.000001){
    root.append(element("p","涵蓋 "+num(total)+"%"+(total<99.999999?" · 部分揭露":"")));
    for(const [name,value] of regions.sort((x,y)=>y[1]-x[1])){
      const row=element("div",undefined,"rating-row"),track=element("span"),bar=element("i");
      bar.style.width=Math.min(100,value)+"%";track.append(bar);
      row.append(element("span",name),track,element("strong",num(value)+"%"));root.append(row);
    }
  }else root.append(element("p",total>100.000001?"地區權重合計異常。":"無可核對的地區配置。","muted"));
  if(total>0&&total<=100.000001)chartBrief(root,"地區權重",{latest:num(total)+"% 已分類",source:f.holdingRef?.source});
  root.append(element("h3","基金規模與持股歷史"));
  const choices=[
    ["前十大與持股涵蓋率（%）",[f.positions,["top","coverage"],["已揭露前十大","持股涵蓋率"]]],
    ["集中度 HHI",[f.positions,["hhi"],["HHI"]]],
    ["基金規模（"+d.currency+"）",[f.activity,["assets"],["規模"]]],
    ["估計淨申贖（"+d.currency+"）",[f.activity,["amount"],["申贖"]]],
    ["折溢價（%）",[f.activity,["premium"],["折溢價"]]],
    ["含息績效（%）",[f.tracking,["nav","index"],["基金淨值","追蹤指數"]]],
    ["累積追蹤差距（百分點）",[f.tracking,["gap"],["含息報酬差"]]],
    ["滾動 60 日年化追蹤誤差（%）",[f.tracking,["error"],["追蹤誤差"]]]
  ];
  analysisPicker(root,"基金指標",choices,(plot,choice)=>{
    const [rows,keys,labels]=choice;
    const title=choices.find(c=>c[1]===choice)[0];
    signalPlot(plot,title,rows,keys,labels,keys[0]==="amount");
    if(rows.length)plot.append(element("small",rows[0].date+" 至 "+rows.at(-1).date+" · "+rows.length+" 個觀測日，按觀測順序排列。"+(rows.length===1?"單一觀測無法判斷趨勢。":""),"muted"));
  });
  root.append(element("p","歷史依本機快照及核對批次累積。前十大限已揭露部位，僅完整持股計算 HHI。規模以流通單位乘淨值估算，申贖為單位變化乘淨值，分割可能造成偏差。折溢價只採同日淨值與收盤。","muted"));
  if(f.stats)kv(root,d.profile?.index||"追蹤指數","含息差距 "+num(f.stats.difference)+" 個百分點 · 年化追蹤誤差 "+num(f.stats.error)+"%");
  else root.append(element("p","追蹤品質 · "+f.trackingReason,"muted"));
  root.append(element("h3","同類費用與含息績效"));
  const fees=a.series.filter(s=>["年費率","經理費率"].includes(s.metric)).map(s=>s.points.at(-1));
  if(fees.length){
    root.append(modelTable(["基金","費用口徑","數值","資料期"],[[d.name,"年費率",pct(f.fee),f.feeRef?.effective||"生效日未知"],...fees.map(r=>[r.name,r.metric,pct(r.value),r.period])]));
    for(const r of fees)datedSource(root,{...r,published:r.date},r.name+" · "+r.note);
  }else root.append(element("p","同類年費率待補充。本基金 "+pct(f.fee),"muted"));
  if(f.peers.length)root.append(modelTable(["同類標的","起日","迄日","共同觀測日","本基金含息","同類含息"],
    f.peers.map(p=>[p.name,p.start,p.end,p.n,pct(p.own),pct(p.other)])));
  else root.append(element("p","同類績效需要至少兩個共同日期的同幣別含息序列。","muted"));
  if(f.feeRef?.url)datedSource(root,f.feeRef,"總費用率 · "+(f.feeRef.scoreable?"可評分 · ":"僅供描述 · ")+(f.feeRef.published||"僅記錄取得日 "+f.feeRef.obtained?.slice(0,10)));
  if(f.trackingRef)datedSource(root,f.trackingRef,"基金含息淨值");
  if(f.benchmarkUrl)root.append(referenceLink(f.benchmarkUrl,"含息基準資料來源 ↗"));
  if(f.ref)datedSource(root,f.ref,"同類標的由使用者指定，請核對費用口徑、幣別與比較基準");
}

function returnView(root,a,d){
  const {monthly,yearly,levels,basis}=a.returns;
  if(!levels.length){root.append(element("p","缺少可驗證歷史價格。"+d.quality.blocks.join("、")));return;}
  const end=levels.at(-1)[0];
  datedSource(root,a.ref,levels[0][0]+" 至 "+end+" · "+basis+"報酬，單位 %");
  root.append(element("h3","月度報酬熱圖"),element("small","以相鄰月份末筆價格相除。最新月與年度截至末筆資料。台股紅漲綠跌，美股綠漲紅跌。零值中性，缺月留空。選取數值可查起迄日。","muted"));
  const years=[...new Set(levels.map(([stamp])=>stamp.slice(0,4)))].reverse();
  const lookup=new Map(monthly.map(r=>[r.date.slice(0,7),r]));
  const table=modelTable(["年份",...Array.from({length:12},(_,i)=>i+1+" 月"),"年度"],years.map(y=>[y,...Array(13).fill("—")]));
  const note=element("div",undefined,"readout");
  const rows=table.querySelector("table").rows;
  years.forEach((y,i)=>{
    for(let j=1;j<=13;j++){
      const p=j===13?yearly.find(r=>r.date.startsWith(y)):lookup.get(y+"-"+String(j).padStart(2,"0"));
      if(!p)continue;
      const cell=rows[i+1].cells[j];
      tintCell(cell,p.value,j===13?40:12,true);
      const label=(j===13?"年度":"月份")+" · "+p.start+" 至 "+p.date+" · "+pct(p.value);
      const b=button(num(p.value),()=>note.textContent=label,"quiet");
      b.title=label;cell.replaceChildren(b);
    }
  });
  root.append(table,note);
  chartBrief(root,"月度報酬熱圖",{...chartObservation(monthly,r=>r.value,"%"),source:a.ref?.source});
  signalPlot(root,"年度報酬 · %",yearly,["value"],["年度"],true);
  analysisPicker(root,"滾動期間",[20,60,120,252].map(n=>[n+" 交易日",n]),(plot,n)=>{
    const stable=levels.filter(([date])=>date>=a.returns.continuousStart);
    const points=stable.slice(n).map(([date,price],i)=>({date,value:100*(price/stable[i][1]-1),note:"起日 "+stable[i][0]}));
    signalPlot(plot,"滾動報酬 · %",points,["value"],["報酬"]);
    plot.append(element("small","只計末段連續交易日，不跨缺日補值。歷史報酬不保證未來表現。","muted"));
  });
}
