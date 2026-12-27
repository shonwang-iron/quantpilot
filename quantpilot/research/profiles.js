"use strict";
function citationRow(root,refs){
  const row=element("div",undefined,"row chart-controls sources-line"),seen=new Set();
  for(const ref of refs){
    if(!ref?.source||seen.has(ref.url||ref.source))continue;
    row.append(referenceLink(ref.url,ref.source+" ↗"));seen.add(ref.url||ref.source);
  }
  if(row.childElementCount)root.append(row);
}
function profileCard(title,subtitle){
  const card=element("section",undefined,"card profile-card");
  card.append(sectionTitle(title,subtitle));return card;
}
function companyCharts(d){
  const {series,refs}=d.profile;
  const card=profileCard("營運與現金流","Fundamentals"),picker=element("select"),body=element("div");
  const keys={monthly_revenue:"月營收",revenue:"營收",eps:"EPS",gross_margin:"毛利率",operating_margin:"營益率",
    roe:"ROE",roic:"ROIC",operating_cash_flow:"營業現金流",fcf:"自由現金流",capex:"資本支出",
    dividend:"每股股利",dividends:"現金股利總額",dividend_yield:"殖利率"};
  picker.setAttribute("aria-label","選擇財務趨勢");
  const options=[];
  const missing=[];
  for(const [key,title] of Object.entries(keys)){
    const group=series.filter(s=>s.key===key);
    if(!group.length)missing.push(title);
    for(const s of group){
      for(const [field,suffix] of [["value",""],["yoy","年增 YoY"],["qoq","季增 QoQ"]]){
        if(!s.points.some(r=>Number.isFinite(r[field])))continue;
        const label=[title,suffix,s.basis,field==="value"?s.unit:"%"].filter(Boolean).join(" · ");
        picker.add(new Option(label,String(options.length)));options.push({s,title,field,label});
      }
    }
  }
  const first=options.findIndex(o=>o.s.points.length>1);
  if(first>=0)picker.selectedIndex=first;
  function draw(){
    body.replaceChildren();
    const {s,title,field,label}=options[picker.selectedIndex],unit=field==="value"?s.unit:"%";
    const rows=s.points.map(r=>({date:r.date,values:[r[field]],note:title+" "+num(r[field])+" "+unit+
      (Number.isFinite(r.yoy)?"　YoY "+pct(r.yoy):"")+(Number.isFinite(r.qoq)?"　QoQ "+pct(r.qoq):"")}));
    const valid=s.points.filter(r=>Number.isFinite(r[field])),last=valid.at(-1);
    body.append(element("strong",last.date+" · "+num(last[field])+" "+unit),element("small",label+" · "+valid.length+" 期"));
    if(valid.length>1){
      if(field==="value"&&["operating_cash_flow","capex","fcf","dividends","dividend"].includes(s.key)){
        observations(body,rows.map(r=>({...r,values:[r.values[0],0]})),{title:label,paint({rows,x,y,w,shape}){
          rows.forEach((r,i)=>{
            const v=r.values[0];if(!Number.isFinite(v))return;
            shape("rect",{x:x(i)-w*.32,y:Math.min(y(v),y(0)),width:w*.64,height:Math.abs(y(v)-y(0)),fill:v>=0?"var(--accent)":"var(--risk)"});
          });
        }});
      }else seriesPlot(body,rows,label,["var(--accent)"]);
    }
    const prior=valid.at(-2);
    const details={fcf:"同期間營業現金流減資本支出絕對值。",roe:"年度淨利除以平均權益。",
      roic:"稅後營業利益除以平均投入資本。",dividend:"按除息日顯示來源的每股配息，未調整後續分割。"};
    chartNote(body,[prior?"較 "+prior.date+" 變動 "+num(last[field]-prior[field])+" "+(unit==="%"?"百分點":unit)+"。":"僅一筆有效資料，未繪製趨勢。",
      details[s.key]||"年增和季增以可比前期的絕對值為分母，缺期或分母為零時留白。"],"規則解讀 · 依財報期間排列，非歷史當日可得訊號。");
    citationRow(body,valid.map(p=>refs[p.ref]));
    const table=element("details");
    table.append(element("summary","查閱各期數值與來源"),modelTable(["期間",title+" ("+s.unit+")","YoY","QoQ","來源"],
      [...s.points].reverse().map(r=>[r.date,num(r.value),pct(r.yoy),pct(r.qoq),refs[r.ref]?.source])));
    body.append(table);
  }
  if(options.length){picker.onchange=draw;card.append(picker,body);draw();}
  if(missing.length)card.append(element("small","未取得可比資料 · "+missing.join("、"),"quality-warn"));
  return card;
}
function valuationCharts(d){
  const card=profileCard("估值分位帶","Valuation bands"),picker=element("select"),body=element("div");
  picker.setAttribute("aria-label","估值指標");
  picker.append(new Option("本益比 PE","pe"),new Option("股價淨值比 PB","pb"));
  function draw(){
    const key=picker.value, v=d.model.multiples?.[key]||{}, q=v.quantiles,rank=v.percentile;
    body.replaceChildren(element("strong",(d.quoteDate||"日期未知")+" · "+key.toUpperCase()+" "+num(v.current)+" 倍"));
    if(q){
      body.append(element("small","P10 ／ 25 ／ 50 ／ 75 ／ 90　"+q.map(num).join(" ／ ")+" 倍"));
      const rows=v.points.map(([date,m])=>({date,values:[m,...q],note:num(m)+" 倍"}));
      seriesPlot(body,rows,key.toUpperCase()+" 月末倍數",["var(--accent)"],q);
      if(Number.isFinite(rank)){
        const meter=element("meter");meter.max=100;meter.value=rank;meter.setAttribute("aria-label","估值百分位");
        body.append(element("strong","目前百分位 "+num(rank)+"%"),meter);
      }
    }
    chartNote(body,[q?"採當月以前 "+v.n+" 個可用月末樣本。":"可用月數 "+(v.n||0)+"，至少需 12 個月才能繪製分位帶。",
      "固定區間僅描述歷史分布，無法單獨判斷合理價格。"],"月末倍數與過往研究快照 · 未涵蓋的月份不補值。");
    citationRow(body,[d.profile.valuationRef]);
    const candidates=(d.industry?.peers||[]).filter(p=>p.period===d.quoteDate&&p.unit==="倍"&&typeof p.metric==="string"&&
      (key==="pe"?["PE","P/E","本益比"]:["PB","P/B","股價淨值比"]).includes(p.metric.toUpperCase())&&p.value>0);
    if(candidates.length&&v.current>0){
      body.append(modelTable(["同日同業",key.toUpperCase()+" 倍","來源"],[[d.name,num(v.current),"研究快照"],
        ...candidates.map(r=>[r.name,num(r.value),r.source])]));
      citationRow(body,candidates.map(r=>({...r,url:r.urls?.[0]})));
    }else body.append(element("small","缺少同日同口徑同業倍數，可於相對績效選取比較標的。"));
  }
  picker.onchange=draw;card.append(picker,body);draw();return card;
}
function etfHistory(card,history){
  if(!history?.length)return;
  const box=element("details",undefined,"etf-history"),controls=element("div",undefined,"row chart-controls");
  const picker=element("select"),body=element("div");
  picker.setAttribute("aria-label","持股基準日");
  body.setAttribute("aria-live","polite");
  for(const h of history)picker.add(new Option(h.date,h.date));
  controls.append(element("span","持股基準日"),picker);
  box.append(element("summary","本機持股歷史 · "+history.length+" 期"),controls,body);
  const draw=()=>{
    const h=history[picker.selectedIndex],ref=h.ref;
    body.replaceChildren(element("strong",(h.reason?"僅供查閱":h.complete?"完整揭露":"部分揭露")+
      " · 可用 "+num(h.usable)+"% · 未識別 "+num(h.unknown)+"%"),
      element("p","發布 "+ref.published+" · 可用 "+ref.available+" · 文件 "+ref.file_id+" ／ "+ref.version_id,"muted"));
    if(h.reason)body.append(element("p",h.reason,"quality-warn"));
    const rows=[...h.items].sort((a,b)=>b.weight-a.weight);
    const table=element("div",undefined,"etf-rows");
    table.tabIndex=0;
    table.append(modelTable(["成分","名稱","產業","原始權重"],rows.map(r=>[r.symbol,r.name||"—",r.sector||"—",num(r.weight)+"%"])));
    body.append(table);
    citationRow(body,[ref]);
  };
  picker.onchange=draw;
  box.ontoggle=()=>{if(box.open&&!body.childElementCount)draw();};
  card.append(box);
}
function assetCharts(d,key){
  if(d.type==="指數"){
    const p=d.profile,card=profileCard("指數估值","Index valuation");
    card.append(element("p","同日 PE "+num(p.pe)+" 倍　PB "+num(p.pb)+" 倍 · "+(d.quoteDate||"日期未知")),
      element("small",p.pe||p.pb?"使用者補充，待核實。":"未取得附來源的同日指數估值。"),
      element("small","追蹤誤差 N/A · 指數不套用基金或公司模型。"));
    citationRow(card,[p.evidence]);return [card];
  }
  if(d.type!=="ETF")return [companyCharts(d),valuationCharts(d)];
  const p=d.profile,card=profileCard("已揭露前十大持股","ETF holdings"),sector=profileCard("產業與追蹤品質","Exposure & tracking");
  const audit=p.audit||{};
  card.append(element("strong",(audit.cutoff||d.quoteDate||"日期未知")+" · 已識別 "+num(audit.usable??0)+"% · 未識別 "+num(audit.unknown??100)+"%"));
  if(audit.reason)card.append(element("p",(audit.date?"持股基準日 "+audit.date+" · ":"")+audit.reason,"quality-warn"));
  else card.append(element("small",audit.use+" · "+(audit.verified?"發行商資料":"本機核對")));
  if(p.top.length){
    card.append(modelTable(["代號","名稱","權重"],p.top.map(([code,name,w])=>[code,name,num(w)+"%"])));
    card.append(element("small","按已揭露權重排序，未揭露部位不重分配。"));
  }else card.append(element("p","無具日期的可用持股。","quality-warn"));
  citationRow(card,[p.holdings]);
  etfHistory(card,p.history);
  for(const note of p.localNotes||[])card.append(element("p",note,"muted"));
  const groups=Object.entries(p.sectors).sort((a,b)=>b[1]-a[1]);
  sector.append(element("strong",p.index||"缺追蹤指數"));
  if(groups.length){
    sector.append(element("small",(p.holdings.published||"")+" · 已分類占基金 "+num(groups.reduce((a,b)=>a+b[1],0))+"%"));
    for(const [name,v] of groups){
      const row=element("div",undefined,"sector-weight"),meter=element("meter");
      meter.max=100;meter.value=v;meter.setAttribute("aria-label",name);
      row.append(element("span",name),meter,element("span",num(v)+"%"));sector.append(row);
    }
  }else sector.append(element("small","缺產業分類或持股日期。"));
  if(groups.length)chartBrief(sector,"基金產業權重",{latest:groups[0][0]+" "+num(groups[0][1])+"%",asof:p.holdings.published,source:p.holdings.source});
  const t=p.tracking;
  sector.append(element("p","年度總費用率 "+(Number.isFinite(p.fee)?num(p.fee)+"% · "+(p.feeRef?.effective?"生效 "+p.feeRef.effective:"生效日未知")+(p.feeRef?.scoreable?"":"，僅供描述"):"N/A")),
    element("p","收盤折溢價 "+(Number.isFinite(p.premium)?pct(p.premium)+" · "+d.quoteDate:"N/A")),
    element("p",t?t.start+" ～ "+t.end+" · "+t.n+" 筆同幣別含息日報酬 · 年化追蹤誤差 "+num(t.error)+"% · 累積差距 "+num(t.difference)+" 百分點":
      "追蹤誤差 N/A · "+p.trackingReason,"muted"));
  citationRow(sector,[p.holdings,p.flow,p.inputs,p.feeRef,p.profile?.evidence,
    p.benchmarkUrl&&{url:p.benchmarkUrl,source:"追蹤指數來源"}]);
  if(!t||!audit.complete||!p.feeRef?.effective){
    const link=element("a","前往資料管理中心補充 ETF 資料 →");
    link.href="#data?key="+encodeURIComponent(key);
    const action=element("p");action.append(link);sector.append(action);
  }
  return [card,sector];
}
function relativeView(item,d,refresh){
  const card=profileCard("相對績效","Relative performance"),controls=element("div",undefined,"row chart-controls");
  const body=element("div"),peer=element("select"),sector=element("select");
  const available=latestItems().filter(r=>r.key!==item.key&&r.key.slice(0,2)===item.key.slice(0,2)&&
    archived(r.key).some(v=>v.stamp<=item.stamp));
  const rivals=(d.industry?.nodes||[]).filter(r=>r.role==="競爭者").map(r=>r.key);
  for(const [sel,kind,label] of [[peer,d.type,"比較標的"],[sector,"指數","產業指數"]]){
    sel.setAttribute("aria-label",label);
    sel.append(new Option("選擇"+label,""));
    for(const r of available.filter(r=>r.latest.type===kind))sel.add(new Option(symbolName(r),r.key));
    sel.onchange=refresh;
  }
  const auto=available.find(r=>r.latest.type===d.type&&rivals.includes(r.key));
  if(auto)peer.value=auto.key;
  controls.append(peer);if(d.type!=="指數")controls.append(sector);
  card.append(controls,body);
  function draw(result){
    const {points,columns,errors,basis,partial,currency}=result;
    body.replaceChildren();
    const basisLabel={adjusted:"還原價報酬（含息近似）",total_return:"含息總報酬",close:"價格報酬（整組不含息）"}[basis];
    if(points.length){
      body.append(element("strong",points[0][0]+" ～ "+points.at(-1)[0]+" · "+currency+" · "+basisLabel));
      const labels=columns.map(c=>c.name);
      const legend=element("div",undefined,"row study-switches");
      columns.forEach((c,j)=>{
        const l=element("span",c.role+" · "+c.name+" "+pct(points.at(-1)[j+1]-100));
        l.style.borderBottom="3px solid "+studyColors[j];legend.append(l);
      });
      body.append(legend);
      seriesPlot(body,points.map(([date,...values])=>({date,values,note:values.map((v,i)=>labels[i]+" "+num(v)).join("　")})),
        "共同起點 100",studyColors.slice(0,columns.length));
      const other=columns.find(c=>c.role==="比較標的");
      if(other&&d.type==="股票"){
        const rows=["pe","pb"].filter(k=>d.model.multiples?.[k]?.current>0&&other.values?.[k]>0)
          .map(k=>[k.toUpperCase(),num(d.model.multiples[k].current),num(other.values[k])]);
        if(rows.length){
          body.append(element("h3",d.quoteDate+" · 同日估值比較（倍）"));
          for(const [title,a,b] of rows){
            const k=title.toLowerCase(),v=d.model.multiples[k].current,u=other.values[k];
            for(const [name,value,display] of [[d.name,v,a],[other.name,u,b]]){
              const row=element("div",undefined,"sector-weight"),meter=element("meter");
              meter.max=Math.max(v,u);meter.value=value;
              meter.setAttribute("aria-label",title+" · "+name);
              row.append(element("span",title+" · "+name),meter,element("span",display));body.append(row);
            }
          }
          body.append(element("small","各指標分別以較高倍數為尺度。兩份報告的會計及估值定義仍需核對。"));
        }
        else body.append(element("small","無同日 PE／PB，未對照估值。"));
      }
      citationRow(body,columns.map(c=>c.source));
      chartNote(body,["以 "+points.length+" 個共同交易日比較，起始值 100。",partial?"涵蓋期間受共同日期限制。":"只使用各方重疊日期。",
        basis==="close"?"含息資料不完整，全部改用收盤價或點位。":basis==="total_return"?"採補充的同幣別含息序列，待核實。":"還原價來源與再投資假設可能不同。"],
        "跟隨上方期間選擇，不受局部放大影響。");
    }
    for(const msg of errors)body.append(element("p",msg,"quality-warn"));
    body.append(element("small","可選同市場、研究時間不晚於本快照的標的。請先研究同業或產業指數，再更新主標的。"));
  }
  return {card,body,draw,params:()=>new URLSearchParams({peer:peer.value,sector:sector.value})};
}
