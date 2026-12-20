"use strict";
// Deterministic sensitivity paths only. No probability distribution or calibrated coverage.
function revenueValue(sales,growth,margin,pe,months){
  return sales>0&&growth>-100&&margin>0&&margin<=100&&pe>0?
    sales*(1+growth/100)**(months/12)*margin/100*pe:NaN;
}
function scenarioFactor(p,etf){
  if(!etf)return 1+p.annual/100;
  const blended=p.coverage>0?p.annual+(p.earnings-p.annual)*p.coverage/100:p.annual;
  const rate=blended+p.tilt*p.concentration/100-p.fee+p.tracking;
  return (1+rate/100)*(1+p.fx/100)*(1+p.repricing/100);
}
function scenarioPath(price,factor,vol,months){
  return Array.from({length:months+1},(_,m)=>{
    const years=m/12,center=price*factor**years,spread=vol/100*Math.sqrt(years);
    return {m,center,low:center*Math.exp(-spread),high:center*Math.exp(spread)};
  });
}
function scenarioFan(root,history,points,currency){
  const last=history.at(-1),date=Date.parse(last[0]);
  function future(m){
    const d=new Date(date),month=d.getUTCMonth()+m;
    d.setUTCMonth(month,1);
    d.setUTCDate(Math.min(new Date(date).getUTCDate(),new Date(Date.UTC(d.getUTCFullYear(),d.getUTCMonth()+1,0)).getUTCDate()));
    return d.getTime();
  }
  const end=future(points.at(-1).m);
  const past=history.filter(([stamp])=>Date.parse(stamp)>=date-Math.min(366*86400000,Math.max(90*86400000,end-date)));
  const start=Date.parse(past[0][0]),x=t=>100+716*(t-start)/(end-start);
  const data=[...past.map(r=>r[1]),...points.flatMap(r=>[r.low,r.high])];
  const lo=Math.min(...data),hi=Math.max(...data),y=v=>hi===lo?158:271-222*(v-lo)/(hi-lo);
  const {shape,svg}=canvas(root,"歷史收盤與未來情境扇形圖，橫軸為日曆日期，左右鍵查閱假設",335,
    {asof:last[0],latest:"假設期末中線 "+num(points.at(-1).center)+" "+currency,scope:"左側實際收盤，右側為試算"});
  svg.classList.add("scenario-fan");svg.setAttribute("tabindex","0");
  const text=(x,y,s,anchor="middle")=>shape("text",{x,y,"text-anchor":anchor},s);
  const line=(x1,y1,x2,y2,stroke,dash="")=>shape("line",{x1,y1,x2,y2,stroke,"stroke-dasharray":dash});
  const boundary=x(date);
  shape("rect",{x:boundary,y:30,width:816-boundary,height:252,fill:"var(--tint)"});
  for(let i=0;i<=(hi===lo?0:4);i++){
    const v=lo+(hi-lo)*i/4;
    text(92,y(v)+4,num(v).length>10?v.toExponential(2):num(v),"end");line(100,y(v),816,y(v),"var(--line)");
  }
  text(100,19,"歷史 · "+currency,"start");text(816,19,"假設區間","end");
  line(boundary,26,boundary,294,"var(--muted)","4 4");
  const xy=(p,k)=>x(future(p.m))+","+y(p[k]);
  shape("polygon",{points:[...points.map(p=>xy(p,"low")),...points.slice().reverse().map(p=>xy(p,"high"))].join(" "),
    fill:"var(--forecast)",opacity:.16});
  shape("polyline",{points:past.map(([day,v])=>x(Date.parse(day))+","+y(v)).join(" "),fill:"none",stroke:"var(--accent)","stroke-width":2});
  shape("circle",{cx:boundary,cy:y(last[1]),r:4,fill:"var(--accent)"});
  for(const [k,color] of [["center","base"],["high","forecast"],["low","risk"]]){
    shape("polyline",{points:points.map(p=>xy(p,k)).join(" "),stroke:"var(--"+color+")",fill:"none","stroke-width":2,"stroke-dasharray":"5 3"});
  }
  text(100,323,past[0][0],"start");text(boundary,302,last[0]);text(816,323,new Date(end).toISOString().slice(0,10),"end");
  const cursor=line(0,35,0,273,"var(--base)","2 4"),readout=element("div",undefined,"readout");
  root.append(readout);let index;
  function focus(i){
    index=Math.max(0,Math.min(points.length-1,i));
    const p=points[index],t=future(p.m);
    cursor.setAttribute("x1",x(t));cursor.setAttribute("x2",x(t));
    readout.textContent=new Date(t).toISOString().slice(0,10)+" · 第 "+p.m+" 月　下緣 "+num(p.low)+"　基準 "+num(p.center)+"　上緣 "+num(p.high)+" "+currency;
  }
  svg.onpointermove=svg.onclick=e=>{
    const box=svg.getBoundingClientRect(),at=(e.clientX-box.left)*840/box.width;
    focus(points.reduce((n,p)=>Math.abs(x(future(p.m))-at)<Math.abs(x(future(n))-at)?p.m:n,0));
  };
  svg.onkeydown=e=>{
    const keys={Home:0,End:points.length-1,ArrowLeft:index-1,ArrowRight:index+1};
    if(Object.hasOwn(keys,e.key)){e.preventDefault();focus(keys[e.key]);}
  };
  focus(points.length-1);
}
function scenarioLab(root,a,d){
  const history=a.history;
  if(!history.length){root.append(element("p","情境試算暫停。"+(d.quality.blocks.join("、")||"缺少歷史收盤價。"),"quality-warn"));return;}
  const etf=d.type==="ETF",stock=d.type==="股票",model=d.model||{},dcf=model.dcf;
  const base=history.at(-1),controls={},fields=element("div",undefined,"scenario-fields");
  const output=element("div"),valueOutput=element("div");
  datedSource(root,a.ref,"實際收盤 "+base[0]+" · "+num(base[1])+" "+d.currency);
  root.append(element("p","情境試算獨立於正式預測。年報酬以零為初始假設，波動優先採最近 "+a.sample+" 筆日對數報酬年化值。未校準，不代表機率或信賴區間。","muted"));
  function control(key,label,initial,min,max,group=fields){
    const box=element("label",label),input=element("input");
    input.type="number";input.min=min;input.max=max;input.step=key==="months"?"1":"any";input.required=true;
    input.defaultValue=Number.isFinite(initial)?String(+initial.toFixed(6)):"";
    input.placeholder="待輸入";input.setAttribute("aria-label",label);input.oninput=update;
    box.append(input);group.append(box);controls[key]=input;
  }
  control("price",d.type==="指數"?"起始點位":"起始價格 · "+d.currency,base[1],.000001,1e9);
  control("months","試算月數（1～36）",12,1,36);
  control("annual",etf?"指數年報酬 %":"假設年化報酬 %",0,-99,500);
  control("vol","年化波動 %",a.volatility,0,1000);
  if(etf){
    const hold=a.fund.positions.at(-1),e=a.fund.earnings;
    control("coverage","成分獲利假設權重 %",0,0,100);
    control("earnings","成分股加權 EPS 年增率 %",e?.growth,-99,500);
    root.append(element("h3","成分股獲利假設"),element("p","預設權重 0%，沿用指數年報酬。輸入權重後，該部分改用成分股加權 EPS 年增率，剩餘部位沿用指數年報酬。這是假設獲利等比例反映於報酬的敏感度試算。","muted"));
    if(e){
      const detail=element("details");
      detail.append(element("summary","本機同日成分股研究 · "+e.date+" · 財期 "+e.period+" · 可用權重 "+num(e.coverage)+"% · 加權年增 "+pct(e.growth)),
        modelTable(["代號","持股比重","近四季 EPS 年增"],e.rows.map(r=>[r.symbol,pct(r.weight),pct(r.growth)])),
        element("p","僅計同財期且有可比資料的成分，持股比重乘年增率後加總，再除以可用權重。歷史年增率僅供試算。"));
      root.append(detail,button("套用可用成分權重",()=>{controls.coverage.value=Math.min(e.coverage,100);controls.earnings.value=e.growth;update();},"quiet"));
      datedSource(root,a.fund.holdingRef,"發行商持股");
    }else root.append(element("p","缺同日持股及同財期個股 EPS。可自行輸入年增率與假設權重，無資料時不推算。","quality-warn"));
    control("concentration","前十大集中度 %",hold?.hhi!=null?hold.top:null,0,100);
    control("tilt","前十大相對指數年報酬差（百分點）",0,-100,500);
    control("repricing","指數估值額外年變動 %",0,-99,300);
    control("fee","年費率 %",a.fund.fee,0,100);
    if(a.fund.feeRef?.url)datedSource(root,a.fund.feeRef,"費用假設來源 · "+(a.fund.feeRef.published||"生效日待核對"));
    control("tracking","扣費前追蹤差距（百分點）",0,-100,100);
    control("fx","外幣兌本幣年變動 %",0,-99,300);
    root.append(element("p","追蹤 "+(d.profile?.index||"指數待確認")+"。年報酬為依上述權重混合的報酬加上前十大權重乘相對報酬差，再加扣費前追蹤差距並扣年費，最後複合匯率及額外估值變動。若已含估值變動請維持 0%。未揭露費用或完整持股時需手動輸入。","muted"));
  }
  root.append(fields,button("還原全部假設",()=>{
    for(const input of Object.values(controls))input.value=input.defaultValue;
    update();
  }),output);
  const normal=stock&&model.profile!=="金融業";
  if(normal){
    const g=element("div",undefined,"scenario-fields");
    const sales=model.salesBasis;
    control("sales","年度每股營收 · "+d.currency,sales?.perShare,.000001,1e9,g);
    control("salesGrowth","營收年成長率 %",sales?.growth,-99,500,g);
    control("margin","期末淨利率 %",sales?.margin,.000001,100,g);
    root.append(element("p",(sales?"快照財報 "+sales.period+" · 每股營收為年度營收除以同期末股數。":"缺完整同年度營收、淨利或股數，請自行輸入。")+
      "營收試算採每股營收 × (1＋營收年成長率)^(月數／12) × 期末淨利率 × 期末 PE，假設股數固定。與 EPS 及 DCF 分開計算。","muted"));
    control("eps","近四季 EPS",model.trailing,.000001,1e8,g);
    control("pe","期末本益比",model.multiples?.pe?.quantiles?.[2]??model.multiples?.pe?.current,.01,10000,g);
    control("growth","EPS 年成長率 %",model.growth??0,-99,500,g);
    control("cash","每股現金流",dcf?.cash,.000001,1e8,g);
    control("growthCF","現金流年成長率 %",dcf?.growth??0,-99,200,g);
    control("discount","年折現率 %",dcf?.rate??10,.1,100,g);
    control("terminal","終值成長率 %",dcf?.terminal??2,-50,50,g);
    root.append(element("h3","估值敏感度 · "+d.currency),element("p","PE 試算沿用上方月數。DCF 使用五年現金流及終值，獨立於年報酬扇形圖。無觀測值時成長、折現及終值預設為示範假設。","muted"),g,valueOutput);
  }
  function update(){
    const p=Object.fromEntries(Object.entries(controls).map(([k,c])=>[k,c.validity.valid?c.valueAsNumber:NaN]));
    output.replaceChildren();valueOutput.replaceChildren();
    const factor=scenarioFactor(p,etf);
    if((etf&&!Number.isFinite(p.coverage))||![p.price,p.months,p.vol,factor].every(Number.isFinite)||factor<=0){
      output.append(element("p","請填入有效的參數，含費用及匯率後的年報酬必須高於 −100%。","quality-warn"));
    }else{
      const points=scenarioPath(p.price,factor,p.vol,p.months),last=points.at(-1);
      scenarioFan(output,history,points,d.currency);
      output.append(element("small","實線為實際收盤，虛線從試算起價開始。中線按假設年報酬 "+pct(100*(factor-1))+" 複利，上下緣乘以 exp（± 年化波動 × √年數）。不假定報酬分布。","muted"),
        modelTable(["期末假設","下緣","基準","上緣"],[["價格 · "+d.currency,...[last.low,last.center,last.high].map(num)],
          ["累積報酬",...[last.low,last.center,last.high].map(v=>pct(100*(v/p.price-1)))]]));
      if(etf){
        const value=(offset,fee)=>p.price*scenarioFactor({...p,annual:p.annual+offset,fee},true)**(p.months/12);
        const fees=[Math.max(0,p.fee-.1),p.fee,p.fee+.1];
        const grid=modelTable(["指數年報酬／年費率",...fees.map(pct)],[-5,0,5].map(v=>[pct(p.annual+v),
          ...fees.map(f=>value(v,f)>0&&scenarioFactor({...p,annual:p.annual+v,fee:f},true)>0?num(value(v,f)):"—")]));
        output.append(heatmap(grid,last.center,d.currency,p.months));
      }
    }
    if(!normal)return;
    const grid=(title,labels,rows,base)=>{
      valueOutput.append(element("h3",title));
      if(!(base>0)){valueOutput.append(element("p",title.startsWith("DCF")?"請補齊現金流，折現率須高於終值成長率。":"請補齊有效數據和假設，虧損情境不適用 PE。","muted"));return;}
      const table=modelTable(labels,rows.map(([name,...values])=>[name,...values.map(v=>v>0?num(v):"—")]));
      rows.forEach((row,i)=>row.slice(1).forEach((v,j)=>{if(v>0)tintCell(table.querySelector("table").rows[i+1].cells[j+1],v/base-1,.4);}));
      chartBrief(table,title,{latest:"中心 "+num(base)+" "+d.currency,scope:"可編輯假設，並非公司財測"});
      valueOutput.append(table,element("small","中心 "+num(base)+" "+d.currency+" · 綠色高於中心，橘色低於中心，無效組合留空。","muted"));
    };
    const offsets=[-2,-1,0,1,2];
    const target=(g,m)=>g>-100?p.eps*(1+g/100)**(p.months/12)*m:NaN;
    const multiples=offsets.map(j=>p.pe*(1+j*.1));
    grid("EPS × PE · "+num(p.months)+" 個月",["年成長／倍數",...multiples.map(num)],
      offsets.map(i=>[pct(p.growth+i*5),...multiples.map(m=>target(p.growth+i*5,m))]),target(p.growth,p.pe));
    const salesValue=(growth,margin)=>revenueValue(p.sales,growth,margin,p.pe,p.months);
    grid("營收成長 × 淨利率 · "+num(p.months)+" 個月",["營收年增／淨利率",...offsets.map(j=>pct(p.margin+j))],
      offsets.map(i=>[pct(p.salesGrowth+i*5),...offsets.map(j=>salesValue(p.salesGrowth+i*5,p.margin+j))]),
      salesValue(p.salesGrowth,p.margin));
    function pv(r,t){
      if(!(r>t&&r>0))return NaN;
      const ratio=(100+p.growthCF)/(100+r);
      return p.cash*([1,2,3,4,5].reduce((n,i)=>n+ratio**i,0)+ratio**5*(100+t)/(r-t));
    }
    const rates=offsets.map(i=>p.discount+i);
    grid("DCF · 每股折現值",["終值成長／折現率",...rates.map(pct)],
      offsets.map(i=>[pct(p.terminal+i),...rates.map(r=>pv(r,p.terminal+i))]),pv(p.discount,p.terminal));
  }
  update();
}
