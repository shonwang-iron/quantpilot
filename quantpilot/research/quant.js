// Read-only diagnostics. Backtests and recorded forecasts deliberately use separate populations.
const qPercent=x=>Number.isFinite(x)?num(100*x)+"%":"—";
const qNote=(root,text)=>root.append(element("p",text,"muted"));
const qTitle=(root,text)=>root.append(element("h3",text));
const qReasons=obj=>Object.entries(obj||{}).map(([k,v])=>k+" "+v+" 筆").join("、");
const qName=g=>g.method+" · "+(g.version||"舊版")+" · "+g.months+" 月 · "+({close:"收盤",adjusted:"還原"}[g.basis]||"口徑未記錄");
async function quantView(root,q,d,item,kind){
  datedSource(root,q.ref,item.key+" · "+formatStamp(item.stamp)+" · 行情 "+(q.origin||"缺漏"));
  if(q.preview)qNote(root,"舊快照以當時保存的行情重新試算，未回填正式預測。");
  if(q.blocks.length)qNote(root,q.blocks.join("、"));
  if(kind==="forecast")return forecastLab(root,q,d);
  if(kind==="validation")return forwardView(root,q,d);
  riskIndicators(root,q.indicators,item.key);
  if(kind==="simulation")simulationView(root,q,d);
  else await portfolioView(root,item,d,!!q.blocks.length);
  const box=element("details");
  box.append(element("summary","八項風險與模型限制"),modelTable(["風險","核對事項"],Object.entries(q.risks)));
  root.append(box);
}
function forecastLab(root,q,d){
  root.id="forecast-lab";
  const unit=d.type==="指數"?"點":d.currency;
  qTitle(root,"預測實驗室 · "+unit);
  qNote(root,"估值使用假設價格，還原報酬使用基期收盤換算等值。各方法分列，沒有經驗依據時不提供機率。");
  analysisPicker(root,"未來期限",q.forecastLab.map(g=>[g.months+" 個月",g]),(view,g)=>{
    const boundary=element("div",undefined,"row");
    boundary.append(element("strong","實際截至 "+(q.origin||"行情缺漏")+" · "+(q.price==null?"—":num(q.price)+" "+unit)),
      element("span","│","muted"),element("strong","未來 "+g.months+" 個月 · 情境與預測"));
    view.append(boundary);
    if(g.gaps.length)qNote(view,g.gaps.join("、"));
    for(const m of g.methods){
      const box=panel(m.kind+" · "+m.method);
      qNote(box,(m.version||"舊版")+" · "+(m.basis==="adjusted"?"還原等值":"價格")+" · "+unit);
      if(m.kind==="統計預測")qNote(box,"歷史樣本 "+(m.samples??"—")+" · 保留測試 "+m.test+
        " 筆 · MAE "+num(m.mae)+" ／ RMSE "+num(m.rmse)+" 個百分點 · "+(m.calibrated?"已通過區間校準":m.calibration||"未通過校準"));
      if(m.paths)qNote(box,m.sessions+" 個交易日報酬 · "+m.paths+" 條模擬路徑 · 種子 "+m.seed+" · 未校準，路徑非實證樣本");
      box.append(modelTable(["情境","區間（"+unit+"）","假設","觸發條件","失效或風險"],m.cases.map(c=>[
        c.label,c.reason||num(c.low)+" ～ "+num(c.high),c.assumptions||"未提供",c.triggers||"—",c.invalidation||c.risks||"—"])));
      view.append(box);
    }
  });
}
function validationRows(root,groups,label,unit){
  if(!groups.length)return;
  root.append(modelTable(["模型與期間","筆數","MAE","RMSE","方向一致","外界覆蓋","平均寬度","零報酬 MAE","零報酬 RMSE"],
    groups.map(g=>[qName(g),g.origins,num(g.mae_pct),num(g.rmse_pct),qPercent(g.direction),
      qPercent(g.coverage),num(g.width_pct),num(g.flat_mae_pct),num(g.flat_rmse_pct)])));
  const entries=groups.filter(g=>g.points?.length).map(g=>[qName(g),g]);
  if(!entries.length)return;
  analysisPicker(root,label,entries,(slot,g)=>{
    const rows=g.points.map(p=>({...p,date:p.maturity,note:"基期 "+p.origin+(p.issued?" · 發布 "+p.issued:" · 訓練 "+p.train+" 筆")}));
    const pair=element("div",undefined,"analysis-pair"),a=element("div"),b=element("div");
    pair.append(a,b);slot.append(pair);
    signalPlot(a,"到期等值（"+unit+"）",rows,["prediction","realized"],["預測","實際"]);
    signalPlot(b,"預測減實際（百分點）",rows,["error"],["誤差"],true);
    const detail=element("details");
    detail.append(element("summary","逐筆查閱 "+rows.length+" 筆"),
      modelTable(["基期","發布日或訓練筆數","到期","預測報酬","實際報酬","誤差（百分點）"],
        rows.map(p=>[p.origin,p.issued||p.train,p.maturity,pct(p.center),pct(p.actual),num(p.error)])));
    slot.append(detail);
  });
}
function forwardView(root,q,d){
  const perf=q.performance,unit=d.type==="指數"?"點":d.currency;
  qNote(root,"每月 21 個交易日。誤差與寬度以百分點計，外界覆蓋率指原始情境上下界。還原報酬以基期收盤換算等值，含配息調整。");
  const settled=(perf.stats||[]).reduce((n,s)=>n+(s.origins||0),0);
  qTitle(root,"報告 v"+d.reportVersion+" · 正式到期 "+settled+" 筆 · 追蹤中 "+(perf.pending||0)+" 筆 · 排除 "+(perf.excluded||0)+" 筆");
  for(const reasons of [perf.pendingReasons,perf.exclusions])if(qReasons(reasons))qNote(root,qReasons(reasons));
  if(perf.stats?.length){
    qNote(root,"正式預測的期間可能重疊，按首次發布版本結算。");
    validationRows(root,perf.stats,"正式預測",unit);
    if(perf.recent?.length&&!perf.stats.some(g=>g.points))root.append(modelTable(["舊版模型","月","發布","到期","預估","實際"],
      perf.recent.map(r=>[r.method,r.months,r.issued,r.maturity,pct(r.center),pct(r.actual)])));
  }else qNote(root,"尚無到期紀錄，更新研究時會核對。");
  qTitle(root,"校準進度 · "+q.version);
  qNote(root,"有效樣本是互不重疊的已到期目標，與正式預測分開。至少 39 筆校準與 40 筆保留測試，三層覆蓋率均符合才顯示校準區間。最少日線假設無缺日。");
  root.append(modelTable(["月","狀態","有效","校準／測試","尚缺","最少日線","判定依據"],
    q.progress.map(r=>[r.months,r.status,r.valid,r.fit+"／"+r.test,r.missing,r.minimum,r.reason])));
  qNote(root,"模擬百分位描述假設分布，不能代替校準區間。");
  qTitle(root,"歷史回測 · 逐期往前驗證");
  qNote(root,"每個起點只用已結束的報酬，從 60 筆開始擴展訓練。驗證期間互不重疊。僅回測歷史中位數，未套用今天的財報或 AI 假設。行情可能經事後修訂。");
  const groups=q.historical,missing=[1,3,6,12,36].filter(m=>!groups.some(g=>g.months===m));
  if(missing.length)qNote(root,missing.join("、")+" 個月缺少合格訓練資料或完整驗證期，無統計區間。");
  if(!groups.length)return;
  validationRows(root,groups.map(g=>({...g,...g.walk.stats,points:g.walk.points})),"回測期間",unit);
  qTitle(root,"區間校準 · 獨立測試期");
  qNote(root,"各期先取 39 筆絕對誤差固定三層半徑，保留至少 40 筆驗證。50%、80%、95% 覆蓋率容許差依序為 ±10、±8、±5 百分點。三層全部通過才顯示該期區間。");
  const intervals=[];
  root.append(modelTable(["月","校準筆數／截至","測試筆數／期間","測試 MAE／RMSE","50% 覆蓋／寬度","80% 覆蓋／寬度","95% 覆蓋／寬度","結果"],
    groups.map(g=>{
      const {calibration:c,testStats:s,exclusions}=g.walk;
      if(c.passed)intervals.push(g);
      return [g.months,c.fit+"／"+(c.fitEnd||"—"),c.test+(c.testStart?"／"+c.testStart+" ～ "+c.testEnd:""),
        num(s.mae_pct)+"／"+num(s.rmse_pct),...[0,1,2].map(i=>{const t=c.checks[i];
          return t?qPercent(t.coverage)+"／"+num(t.width):"—";
        }),[c.reason,qReasons(exclusions)].filter(Boolean).join(" · ")];
    })));
  if(!intervals.length){qNote(root,"目前沒有通過的期間。可到「情境試算」調整假設。");return;}
  qTitle(root,"歷史與通過校準的預測等值（"+unit+"）");
  const bounds=intervals.map(g=>g.walk.calibration.intervals);
  const value=r=>q.price*(1+r/100);
  const values=[...bounds.flatMap(b=>b.flatMap(t=>t.bounds.map(value))),...q.history.map(a=>a[1])];
  const {shape,y:scale}=quantAxes(root,"歷史還原等值、中位數與三層預測區間",Math.min(...values),Math.max(...values));
  const y=v=>scale(value(v)),xAt=i=>354+404*(i+1)/intervals.length;
  shape("polyline",{points:q.history.map((a,i)=>(96+258*i/(q.history.length-1))+","+scale(a[1])).join(" "),
    fill:"none",stroke:"var(--base)","stroke-width":2});
  shape("line",{x1:354,x2:354,y1:20,y2:257,stroke:"var(--muted)","stroke-dasharray":"4 4"});
  shape("text",{x:96,y:279},q.history[0][0]);
  shape("text",{x:354,y:279,"text-anchor":"middle"},q.origin);
  shape("polyline",{points:["354,"+y(0),...intervals.map((g,i)=>xAt(i)+","+y(g.center))].join(" "),
    fill:"none",stroke:"var(--forecast)","stroke-width":2,"stroke-dasharray":"5 4"});
  intervals.forEach((g,i)=>{
    const x=xAt(i);
    bounds[i].slice().reverse().forEach((t,j)=>{
      shape("line",{x1:x,x2:x,y1:y(t.bounds[0]),y2:y(t.bounds[1]),stroke:"var(--accent)","stroke-width":56-16*j,opacity:.3+.3*j});
    });
    shape("circle",{cx:x,cy:y(g.center),r:5,fill:"var(--ink)"});
    shape("text",{x,y:279,"text-anchor":"middle"},g.months+" 個月");
  });
  qNote(root,"左側為歷史還原等值，右側依通過的期間等距排列。虛線連接中位數，未估算中間月份。下表為報酬。由深到淺依序為 50%、80%、95% 目標覆蓋範圍。歷史檢驗無法保證未來覆蓋率。");
  root.append(modelTable(["月","中位數","50%","80%","95%"],intervals.map((g,i)=>[g.months,pct(g.center),
    ...bounds[i].map(t=>t.bounds.map(pct).join(" ～ "))])));
}
function quantAxes(root,title,min,max,meta={}){
  const {svg,shape}=canvas(root,title,300,meta);
  if(max===min){max+=1;min-=1;}
  const y=v=>249-213*(v-min)/(max-min);
  for(let i=0;i<=4;i++){
    const v=min+i*(max-min)/4;
    shape("line",{x1:96,x2:802,y1:y(v),y2:y(v),stroke:"var(--line)"});
    shape("text",{x:86,y:y(v)+5,"text-anchor":"end"},num(v));
  }
  return {svg,shape,y};
}
function distributionView(root,s,title,price=0){
  qTitle(root,title);
  const {shape,y}=quantAxes(root,title,0,Math.max(...s.counts),{latest:"樣本 "+num(s.n)+" 筆 · VaR 95% "+pct(s.var)});
  const w=706/s.counts.length,span=s.maximum-s.minimum;
  const label=v=>price?num(price*(1+v/100)):pct(v);
  const out=element("small");
  s.counts.forEach((n,i)=>{
    const a=s.minimum+span*i/s.counts.length,b=s.minimum+span*(i+1)/s.counts.length;
    const note=label(a)+" ～ "+label(b)+" · "+n+" 筆（"+qPercent(n/s.n)+"）";
    const bar=shape("rect",{x:96+i*w,y:y(n),width:w-1,height:y(0)-y(n),fill:b<=-s.var?"var(--risk)":"var(--accent)",tabindex:0,"aria-label":note});
    for(const event of ["focus","pointerenter","click"])bar.addEventListener(event,()=>{out.textContent=note;});
  });
  for(let i=0;i<=4;i++)shape("text",{x:96+706*i/4,y:278,"text-anchor":"middle"},label(s.minimum+span*i/4));
  for(const [loss,color] of [[s.var,"var(--forecast)"],[s.cvar,"var(--risk)"]]){
    const x=96+706*(span?(-loss-s.minimum)/span:.5);
    shape("line",{x1:x,x2:x,y1:26,y2:249,stroke:color,"stroke-width":3,"stroke-dasharray":"6 4"});
  }
  out.textContent="選取直條可查閱組距和筆數。虛線由左至右為 CVaR、VaR。";
  root.append(out,modelTable(["樣本","VaR 95%","CVaR 95%","P5","P25","P50","P75","P95"],
    [[num(s.n),pct(s.var),pct(s.cvar),...s.percentiles.map(pct)]]));
  qNote(root,"百分位為報酬。VaR 為第 5 百分位報酬取負值，CVaR 為最差 5% 的平均損失，兩者正值代表損失。");
}
function simulationView(root,q,d){
  qTitle(root,"蒙地卡羅 · 模型條件下的未來情境");
  qNote(root,"須有至少 505 筆有效行情及非固定區塊報酬。每月獨立重抽 21 個交易日的連續對數報酬，未納入新資訊或交易成本。分位數只描述模擬分布，未經區間校準。");
  if(!q.simulated.length){qNote(root,"有效連續行情不足或報酬變異不足。請改用「情境試算」調整假設，暫不估計虧損機率。");return;}
  const unit=d.type==="指數"?"點":d.currency;
  analysisPicker(root,"模擬期間",q.simulated.map(s=>[s.months+" 個月",s]),(view,s)=>{
    qNote(view,s.version+" · "+s.start+" ～ "+s.end+" · "+s.sessions+" 筆日報酬 · "+s.blocks+" 個可重疊區塊 · 年化對數波動 "+num(s.volatility)+"% · 種子 "+s.seed);
    view.append(modelTable(["全樣本路徑","虧損路徑占比","平均報酬","報酬中位數","期末中位等值（"+unit+"）"],
      [[num(s.n),qPercent(s.loss),pct(s.average),pct(s.percentiles[2]),num(s.price*(1+s.percentiles[2]/100))]]));
    qTitle(view,"模擬等值（"+unit+"） · 抽樣 "+s.paths.length+" 條路徑");
    const values=s.paths.flat(),{shape}=plotTraces(view,s,values);
    shape("text",{x:96,y:278},"基期 "+s.end);
    shape("text",{x:802,y:278,"text-anchor":"end"},"未來 "+s.months+" 個月");
    distributionView(view,s,"期末等值分布（"+unit+"／筆）",s.price);
    qNote(view,"以基期 "+num(s.price)+" 換算還原報酬等值。虧損路徑占比為全部路徑期末報酬小於零的比例。未模擬歷史以外的制度變化。");
  });
}
function plotTraces(root,s,values){
  const value=r=>s.price*(1+r/100);
  const {shape,y:scale}=quantAxes(root,"模擬路徑 · 還原報酬等值",value(Math.min(...values)),value(Math.max(...values)),{latest:"期末中位報酬 "+pct(s.percentiles[2]),asof:s.end,scope:"區塊重抽模擬"});
  const y=v=>scale(value(v));
  for(const line of s.paths)shape("polyline",{points:line.map((v,i)=>(96+i*706/s.months)+","+y(v)).join(" "),
    stroke:line.at(-1)<0?"var(--down)":"var(--up)",opacity:.44,"stroke-width":1.5,fill:"none"});
  return {shape};
}
async function portfolioView(root,item,d,blocked){
  qTitle(root,"組合風險 · 本機試算");
  qNote(root,"可加選最多五檔同市場、同幣別且已有快照的標的。依共同起迄日計算最近最多 1,260 筆日報酬，至少需 60 筆。假設每日再平衡，不含交易成本。");
  const choices=latestItems().filter(r=>r.key!==item.key&&r.key.slice(0,2)===item.key.slice(0,2)
    &&(r.latest.type==="指數")===(d.type==="指數")&&archived(r.key).some(v=>v.stamp<=item.stamp));
  const fields=element("div",undefined,"scenario-fields"),view=element("div"),pick=element("select");
  pick.setAttribute("aria-label","加入組合標的");
  pick.add(new Option("加入組合標的",""));
  for(const r of choices)pick.add(new Option(symbolName(r),r.key));
  const members=new Map([[item.key,""]]);
  const versionBox=element("div"),history=element("select"),archive=element("div"),message=element("p");
  history.setAttribute("aria-label","已凍結組合");
  const api=(op,data={})=>request("/api/portfolio",{key:item.key,stamp:item.stamp,op,...data});
  let head=null;
  async function versions(){
    const doc=await api("list");head=doc.head;
    setOptions(history,doc.items.map(r=>[r.id,formatStamp(r.stamp)+" · "+r.version.slice(0,10)]),head);
    versionBox.hidden=!doc.items.length;
  }
  versionBox.append(element("h3","組合版本紀錄"),history,button("查看凍結版本",async()=>{
    const id=history.value;
    try{
      const r=await api("open",{id});
      if(id!==history.value)return;
      const details=element("details");
      details.open=true;
      details.append(element("summary","唯讀 · "+r.saved+" · "+r.report.version.slice(0,12)));
      portfolioResults(details,r.report);archive.replaceChildren(details);
    }catch(e){message.textContent=e.message;}
  }),archive);
  history.onchange=()=>archive.replaceChildren();
  versionBox.hidden=true;
  let serial=0;
  const equal=button("等權試算",()=>{for(const k of members.keys())members.set(k,"");edit();calculate();},"quiet");
  const apply=button("套用權重",()=>calculate());
  function dirty(){
    serial++;
    view.replaceChildren(element("p","權重已變更，請套用權重或選擇等權試算。","muted"));
  }
  function edit(){
    fields.replaceChildren();
    pick.value="";pick.disabled=members.size>=6;
    for(const o of pick.options)o.disabled=members.has(o.value);
    for(const [key,value] of members){
      const cell=element("div"),label=element("label",key+" 權重 %　"),input=element("input");
      input.type="number";input.step="any";input.min=0;input.max=100;
      input.placeholder="等權 "+num(100/members.size);input.value=value;
      input.oninput=()=>{members.set(key,input.value);dirty();};
      label.append(input);cell.append(label);
      if(key!==item.key)cell.append(button("移除 "+key,()=>{members.delete(key);edit();dirty();},"quiet"));
      fields.append(cell);
    }
  }
  async function calculate(){
    const id=++serial,params=new URLSearchParams();
    const custom=[...members.values()].some(v=>v!=="");
    if(custom&&([...members.values()].some(v=>!(Number(v)>0))||
      Math.abs([...members.values()].reduce((a,v)=>a+Number(v),0)-100)>.000001)){
      view.replaceChildren(element("p","各項權重須為正數且合計 100%。","error"));return;
    }
    for(const [k,v] of members){
      if(k!==item.key)params.append("peer",k);
      if(custom)params.append("weight",v);
    }
    view.replaceChildren(element("p","計算共同樣本…"));
    try{
      const p=await request("/api/portfolio/"+item.key+"/"+item.stamp+"?"+params);
      if(id!==serial)return;
      view.replaceChildren();
      if(!p.reason){
        const peers=params.getAll("peer"),weights=custom?params.getAll("weight").map(Number):null;
        const freeze=button("凍結組合與持股",async()=>{
          if(!confirm("保存這版權重、已揭露持股與風險結果至本機？"))return;
          try{
            await api("freeze",{peers,weights,version:p.version,confirm:true,head});
            archive.replaceChildren();await versions();message.textContent="已凍結 "+p.version.slice(0,12);
          }catch(e){message.textContent=e.message;}
        });
        freeze.id="risk-freeze";view.append(freeze);
      }
      portfolioResults(view,p);
    }catch(e){if(id===serial)view.replaceChildren(element("p",e.message,"error"));}
  }
  pick.onchange=()=>{if(pick.value){members.set(pick.value,"");edit();dirty();}};
  if(blocked){
    qNote(root,"行情未通過檢查，暫停新試算。仍可查看已凍結的風險版本。");
    root.append(message,versionBox);await versions();return;
  }
  if(choices.length)root.append(pick);
  else qNote(root,"目前只有單一標的。可先建立其他標的的研究，再更新本次研究後比較。");
  root.append(fields,equal,apply,message,versionBox,view);edit();
  try{await versions();}catch(e){message.textContent=e.message;}
  await calculate();
}
function riskScale(rows){
  const scales=[60,null,rows[2]?.label.startsWith("PB")?10:60,100,100,100,10,100];
  return rows.map((r,i)=>!Number.isFinite(r.value)?null:
    Math.min(100,i===1?10000/Math.max(100,r.value):Math.abs(r.value)*100/scales[i]));
}
function riskIndicators(root,rows,key){
  if(!rows?.length)return;
  qTitle(root,"八大風險指標 · "+key);
  qNote(root,"主標的快照 · 各指標單位不同，分開解讀。資料不足不計為零，利率與匯率未換算個別損益。");
  const grid=element("div",undefined,"risk-grid");
  for(const r of rows){
    const card=element("article"),line=element("div",undefined,"risk-head");
    line.append(element("strong",r.kind),element("small",r.date||"—"));
    const value=element("strong",Number.isFinite(r.value)?num(r.value)+r.unit:r.status,"risk-value");
    if(r.status!=="可觀察")value.classList.add("muted");
    card.append(line,element("div",r.label),value,element("small",r.note));
    if(r.ref?.url)card.append(referenceLink(r.ref.url,r.ref.source||"原始資料"));
    else if(r.ref?.source)card.append(element("small",r.ref.source));
    grid.append(card);
  }
  root.append(grid);
  const radar=element("details");
  radar.append(element("summary","八大風險雷達 · 比例尺與缺口"));
  qNote(radar,"顯示各指標相對於參考刻度的幅度，非機率或綜合分數。滿刻度依序為波動 60%、成交額倒數（每日 100 萬當地幣以下滿刻度）、PE 60 或 PB 10、負債 100%、持股 100%、利率絕對變動 100 基點、匯率絕對變動 10%、政策占比 100%。缺值留空。");
  const scores=riskScale(rows);
  const axes=Object.fromEntries(rows.map((r,i)=>[r.kind,{score:scores[i]}]));
  ratingRadar(radar,axes,Object.fromEntries(rows.map(r=>[r.kind,r.kind])),
    "八大風險雷達 · 各軸相對刻度 0～100，缺值留空");
  root.append(radar);
}
function exposureView(root,x){
  qTitle(root,"穿透曝險與重疊持股");
  qNote(root,"主標的行情日 "+x.date+" · 按試算權重與同日官方持股計算，與下方歷史報酬樣本分開。僅穿透一層，未揭露部位不放大。");
  const summary=element("div",undefined,"risk-grid");
  for(const [label,value] of [["可辨識曝險",x.covered],["未辨識部位",x.unknown],["多個來源持有的已知曝險",x.overlapping]]){
    const cell=element("article");
    cell.append(element("span",label),element("strong",num(value)+"%","risk-value"));
    summary.append(cell);
  }
  root.append(summary);
  for(const s of x.sources){
    const line=element("div");
    datedSource(line,s.ref,s.key+" · "+(s.reason||"持股可辨識 "+num(s.coverage)+"%")+" · 未識別 "+num(s.unknown??100)+"%");
    root.append(line);
  }
  if(!x.rows.length){qNote(root,"無可驗證的穿透部位，請更新持股或確認標的類型。");return;}
  const overlaps=x.rows.filter(r=>Object.keys(r.parts).length>1);
  function table(rows){
    return modelTable(["代號","合計曝險","直接持有","透過 ETF 持有（占組合）"],
      rows.map(r=>[r.key,num(r.weight)+"%",r.parts[r.key]?num(r.parts[r.key])+"%":"—",
        Object.entries(r.parts).filter(([k])=>k!==r.key).map(([k,w])=>k+" "+num(w)+"%").join("、")||"—"]));
  }
  if(overlaps.length)root.append(table(overlaps));
  else qNote(root,"已辨識部位未發現重疊，仍須核對未揭露部分。");
  if(overlaps.length!==x.rows.length){
    const all=element("details");
    all.append(element("summary","全部可辨識部位 · "+x.rows.length+" 檔"),table(x.rows));
    root.append(all);
  }
  qTitle(root,"多成分衝擊試算");
  const controls=element("div",undefined,"risk-controls"),sel=element("select"),shock=element("input");
  const output=element("output"),detail=element("div");
  output.setAttribute("aria-live","polite");
  for(const r of x.rows)sel.add(new Option(r.key+" · "+num(r.weight)+"%",r.key));
  shock.type="number";shock.step="any";shock.min="-100";shock.value="-10";
  for(const [label,field] of [["受衝擊標的",sel],["假設漲跌幅 %",shock]]){
    const box=element("label",label);box.append(field);controls.append(box);
  }
  const saved=new Map();
  function calculate(){
    const row=x.rows[sel.selectedIndex],change=shock.valueAsNumber;
    detail.replaceChildren();
    if(!Number.isFinite(change)||change< -100||change>1000){
      output.textContent="請輸入 −100% 至 1000% 的有限漲跌幅。";return;
    }
    const shocks=new Map(saved);
    shocks.set(row.key,change);
    const parts=[],total=x.rows.reduce((sum,r)=>{
      if(!shocks.has(r.key))return sum;
      const v=shocks.get(r.key);
      for(const [path,w] of Object.entries(r.parts))parts.push([r.key,path,num(w)+"%",num(v)+"%",num(w*v/100)]);
      return sum+r.weight*v/100;
    },0);
    output.textContent=shocks.size+" 個成分 · 合計影響 "+num(total)+" 個百分點 · 未辨識 "+num(x.unknown)+"% 另列";
    detail.append(modelTable(["成分","持有途徑","占組合","漲跌假設","貢獻（百分點）"],parts));
    for(const [k,v] of saved)detail.append(button("移除 "+k+" "+num(v)+"%",()=>{
      saved.delete(k);if(sel.value===k)shock.value=0;calculate();
    },"quiet"));
  }
  sel.onchange=()=>{shock.value=saved.get(sel.value)??0;calculate();};
  shock.oninput=calculate;shock.max="1000";shock.required=true;
  controls.append(button("保留此成分",()=>{
    if(shock.reportValidity()){saved.set(sel.value,shock.valueAsNumber);calculate();}
  }),button("重設衝擊",()=>{saved.clear();sel.selectedIndex=0;shock.value="-10";calculate();},"quiet"));
  root.append(controls,output,detail);
  qNote(root,"預覽含目前選項。保留後可切換成分，同一代號只採最後設定。各途徑占組合比重 × 假設漲跌幅。其他已知成分維持不變，未辨識部位不估算。預設 −10% 供試算，可自行調整，不寫入研究。");
  calculate();
}
function contributionView(root,p){
  qTitle(root,"各部位的年化波動貢獻");
  if(!p.contributions){qNote(root,"組合波動接近零，無法拆解貢獻。");return;}
  root.append(modelTable(["標的","配置比重","年化波動貢獻","占組合波動"],
    p.contributions.map((r,i)=>[p.members[i].key,num(p.members[i].weight)+"%",num(r.points)+" 個百分點",num(r.share)+"%"])));
  qNote(root,"部位權重 × 與組合日報酬的共變異數 ÷ 組合日波動 × √252。負值表示在此樣本抵銷部分波動。各列合計為組合年化波動 "+num(p.risk.at(-1).volatility)+"%。");
}
function portfolioResults(root,p){
  const keys=p.members.map(m=>m.key);
  root.append(modelTable(["標的","比重","可用日報酬","行情截至","快照"],
    p.members.map(m=>[m.key,num(m.weight)+"%",m.observations,m.end,formatStamp(m.stamp)])));
  p.members.forEach(m=>datedSource(root,m.ref,m.key));
  if(p.exposure)exposureView(root,p.exposure);
  if(p.reason){qNote(root,p.reason+"，目前 "+p.n+" 筆。");return;}
  qNote(root,p.start+" ～ "+p.end+" · "+(p.basis==="close"?"指數點位":"還原報酬")+" · 共同樣本 "+p.n+" 筆 · 中斷 "+p.breaks+
    " 處 · 權重平方和 "+num(p.concentration)+"（越接近 1 越集中）");
  contributionView(root,p);
  if(p.tail){
    const r=p.tail;
    qTitle(root,"尾端損失與最差單日歸因");
    qNote(root,"最差 5% 的平均損失按權重分攤，邊界同值等分。正值增加尾損，負值抵銷。最差單日則按帶正負號的報酬列示。");
    qNote(root,r.day.join(" ～ ")+" · 組合最差單日 "+pct(r.worst)+"。僅重播共同歷史，未涵蓋尚未出現的衝擊。");
    root.append(modelTable(["部位","CVaR 貢獻（百分點）","最差日貢獻（百分點）","輸入版本"],
      r.components.map((c,i)=>[keys[i],num(c.tail),num(c.day),p.inputs[i].slice(0,12)])));
  }
  const rows=p.risk;
  qTitle(root,"歷史風險與報酬 · 年化 %");
  qNote(root,"橫軸為日波動乘 √252，縱軸為日算術平均報酬乘 252。重疊的點可在表格查看。");
  const max=Math.max(1,...rows.map(r=>r.volatility))*1.06;
  const {shape,y}=quantAxes(root,"年化波動與年化報酬",Math.min(0,...rows.map(r=>r.annual)),Math.max(0,...rows.map(r=>r.annual)));
  for(let i=0;i<=4;i++)shape("text",{x:96+i*706/4,y:278,"text-anchor":"middle"},num(max*i/4));
  rows.forEach((r,i)=>{
    const x=96+r.volatility*706/max,v=y(r.annual);
    const dot=shape("circle",{cx:x,cy:v,r:8,fill:i===rows.length-1?"var(--forecast)":"var(--accent)",opacity:.8});
    const note=document.createElementNS(dot.namespaceURI,"title");
    note.textContent=r.name+" · "+num(r.volatility)+"% ／ "+pct(r.annual);dot.append(note);
    if(!rows.slice(i+1).some(a=>a.volatility===r.volatility&&a.annual===r.annual))
      shape("text",{x:x+(x>630?-13:13),y:v+5,"text-anchor":x>630?"end":"start"},r.name);
  });
  root.append(modelTable(["標的","年化波動","年化報酬","單日 VaR 95%","單日 CVaR 95%"],
    rows.map(r=>[r.name,num(r.volatility)+"%",pct(r.annual),pct(r.distribution.var),pct(r.distribution.cvar)])));
  if(keys.length>1){
    qTitle(root,"日報酬相關性 · Pearson");
    const map=modelTable(["標的",...keys],p.correlations.map((r,i)=>[keys[i],...r.map(num)]));
    [...map.querySelectorAll("tr")].slice(1).forEach((tr,i)=>{
      p.correlations[i].forEach((v,j)=>tintCell(tr.cells[j+1],v,1));
    });
    root.append(map);chartBrief(root,"日報酬相關矩陣",{latest:p.n+" 筆配對報酬",asof:p.end});qNote(root,"綠色表示正相關，橘色表示負相關。波動為零時無法估計。");
  }
  analysisPicker(root,"壓力測試標的",rows.slice().reverse().map(r=>[r.name,r]),(view,r)=>{
    distributionView(view,r.distribution,"單日歷史報酬分布（%／筆）");
    qTitle(view,"歷史壓力測試 · 最差連續區間");
    qNote(view,"列出觀察期間內各長度的最低複合報酬。視窗可重疊，遇共同日期中斷即停止累積。");
    const observed=r.stress.filter(t=>t.worst),returns=observed.map(t=>t.worst.value);
    const {shape:draw,y:height}=quantAxes(view,"最差連續期間複合報酬（%）",Math.min(0,...returns),Math.max(0,...returns));
    observed.forEach((t,i)=>{
      const x=96+706*(i+.5)/observed.length,v=t.worst.value;
      draw("rect",{x:x-36,y:Math.min(height(v),height(0)),width:72,height:Math.abs(height(v)-height(0)),
        fill:v<0?"var(--down)":"var(--up)"});
      draw("text",{x,y:279,"text-anchor":"middle"},t.length+" 日 · "+pct(v));
    });
    view.append(modelTable(["交易日","有效視窗","起日","迄日","最低報酬"],
      r.stress.map(t=>[t.length,t.trials,t.worst?.start,t.worst?.end,pct(t.worst?.value)])));
  });
}
