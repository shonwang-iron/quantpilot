"use strict";
// Display only values from this snapshot. A missing observation leaves a gap.
function moodTrend(root,mood,days){
  const rows=(mood.timeline||[]).slice(-days).map(r=>{
    const index=r.count>=5?r.index:null;
    return {...r,index,values:[-100,100],
      note:"當日 "+r.observed+" 件 · 近 7 日有效 "+r.count+" 筆 · 指數 "+(index==null?"未評估":num(index))};
  });
  if(!rows.length)return;
  const start=rows[0].date, end=rows.at(-1).date;
  root.append(element("h3","近 7 日滾動情緒與每日事件量"),
    element("small",start+" 至 "+end+" · 上圖為指數，斷點表示樣本不足。下方直條為去重事件數，僅涵蓋快照收錄來源。","muted"));
  const peak=Math.max(...rows.map(r=>r.observed));
  if(rows.some(r=>Number.isFinite(r.index))||peak){
    observations(root,rows,{title:"滾動情緒指數與每日事件量",paint({x,y,w,line,shape,label}){
      for(const level of [-100,0,100]){
        line(87,y(level),825,y(level),"var(--line)");
      }
      label(80,255,peak+" 件","end");
      rows.forEach((r,i)=>{
        if(r.observed)line(x(i),266,x(i),266-36*r.observed/peak,"var(--base)",Math.min(24,w*.65));
        if(!Number.isFinite(r.index))return;
        if(i&&Number.isFinite(rows[i-1].index))line(x(i-1),y(rows[i-1].index),x(i),y(r.index),"var(--accent)",2);
        shape("circle",{cx:x(i),cy:y(r.index),r:3,fill:"var(--accent)"});
      });
    }});
  }else root.append(element("p","此期間未收錄事件，無法判斷討論熱度。","muted"));
  root.append(element("p",mood.method||"快照未附取樣方法，請查閱原始報告。","muted"));
  const events=(mood.events||[]).filter(e=>e.date>=start&&e.date<=end);
  if(!events.length)return;
  const list=element("details",undefined,"review-events");
  list.append(element("summary","事件與原始來源 · "+events.length+" 件"));
  for(const e of events){
    const row=element("div",undefined,"event");
    row.append(element("small",[e.level,e.category,e.status,e.source,"發布 "+(e.timing?.local_time||e.date),e.timing?.session,
      "可反應 "+(e.timing?.effective_session||"未知"),"首次取得 "+(e.first||"未保存"),"系統可用 "+(e.signalAt||"時間不足"),"發生 "+(e.actual||"未提供")].filter(Boolean).join(" · ")),
      referenceLink(e.url,e.title),element("p","推估方向 "+e.direction+" · "+(e.method||"方法未載明")+" · 價格反映 "+(e.priced||"未知"),"muted"));
    list.append(row);
  }
  root.append(list);
}

function scenarioRanges(root,d,group){
  const rows=d.prices.filter(r=>r[0]<=d.quoteDate).slice(-60);
  const end=rows.at(-1), bands=group.bands;
  if(!end||end[0]!==d.quoteDate||bands.length!==3||bands.some(b=>![b.low_price,b.high_price].every(Number.isFinite)))return;
  const prices=rows.map(r=>r[1]).concat(bands.flatMap(b=>[b.low_price,b.high_price]));
  const lo=Math.min(...prices),hi=Math.max(...prices);
  const y=p=>240-190*(p-lo)/(hi-lo||1),x=i=>440-345*(rows.length-i-1)/Math.max(1,rows.length-1);
  const {shape}=canvas(root,"歷史收盤與 "+group.months+" 個月後的三情境假設區間 · "+d.currency,300,
    {latest:"基期 "+num(end[1])+" "+d.currency,asof:end[0],scope:"左側歷史收盤，右側為期末假設"});
  const label=(x,y,t,anchor="middle")=>shape("text",{x,y,"text-anchor":anchor},t);
  const line=(x1,y1,x2,y2,stroke,width=1,dash="none")=>shape("line",{x1,y1,x2,y2,stroke,"stroke-width":width,"stroke-dasharray":dash});
  shape("rect",{x:440,y:33,width:390,height:225,fill:"var(--tint)"});
  for(let i=0;i<=(lo===hi?0:4);i++){
    const p=lo+i*(hi-lo)/4;
    label(85,y(p)+5,num(p),"end");line(90,y(p),830,y(p),"var(--line)");
  }
  label(95,20,"歷史收盤 · "+d.currency,"start");
  label(635,20,group.months+" 個月後 · 三種假設範圍");
  shape("polyline",{points:rows.map((r,i)=>x(i)+","+y(r[1])).join(" "),fill:"none",stroke:"var(--accent)","stroke-width":2});
  line(440,32,440,258,"var(--muted)",1,"4 3");
  shape("circle",{cx:440,cy:y(end[1]),r:4,fill:"var(--accent)"});
  label(95,280,rows[0][0],"start");label(440,280,end[0]);
  const colors={Bear:"var(--risk)",Base:"var(--base)",Bull:"var(--forecast)"};
  bands.forEach((b,i)=>{
    const cx=535+i*116, color=colors[b.case];
    for(const v of [b.low_price,b.high_price]){
      line(440,y(end[1]),cx,y(v),color,1,"4 5");
      line(cx-13,y(v),cx+13,y(v),color,3);
    }
    line(cx,y(b.low_price),cx,y(b.high_price),color,7);
    label(cx,280,cases[b.case]);
  });
  root.append(element("small","本機快照 · 左側為實際收盤，右側為同一期末的假設區間。虛線僅連接上下界，不表示預測路徑或機率。","muted"));
}

function ratingRadar(root,items,labels,title="評分雷達 · 各軸 0 至 100 分，未評估留空"){
  const axes=Object.keys(items), points=[];
  const {shape}=canvas(root,title,530,
    {latest:axes.map(k=>labels[k]+" "+num(items[k].score)).join(" · ")});
  const point=(i,r)=>{
    const a=2*Math.PI*i/axes.length-Math.PI/2;
    return [420+Math.cos(a)*r,260+Math.sin(a)*r];
  };
  for(const r of [47,94,141,188]){
    shape("polygon",{points:axes.map((_,i)=>point(i,r).join(",")).join(" "),stroke:"var(--line)",fill:"none"});
  }
  axes.forEach((key,i)=>{
    const [x,y]=point(i,188), [tx,ty]=point(i,226), value=items[key].score;
    shape("line",{x1:420,y1:260,x2:x,y2:y,stroke:"var(--line)"});
    shape("text",{x:tx,y:ty+7,"text-anchor":tx<395?"end":tx>445?"start":"middle"},labels[key]);
    if(!Number.isFinite(value))return;
    const [cx,cy]=point(i,1.88*value);
    points.push(cx+","+cy);
    shape("circle",{cx,cy,r:6,fill:"var(--accent)"});
  });
  if(points.length===axes.length)shape("polygon",{points:points.join(" "),fill:"var(--accent)","fill-opacity":.14,stroke:"var(--accent)","stroke-width":3});
}

function scorePanel(d){
  const root=panel("綜合評分"),r=d.rating, review=d.scoreReview||{}, prev=review.previous;
  root.id="score-panel";
  if(!r?.items||!Object.keys(r.items).length){
    root.append(element("p",r?.label||"快照缺少評分依據。","muted"));return root;
  }
  const keys=Object.keys(r.items);
  root.append(element("h3",(r.total==null?"":num(r.total)+" 分 · ")+r.label+"　涵蓋率 "+num(r.coverage)+"%"),
    element("p",d.date+" · "+d.scoreVersion+" · "+(r.reason||(r.weights?"沿用原始快照權重。":"舊版未保存權重，僅列原始分數。")),"muted"));
  if(r.evidence) root.append(element("p",r.evidence,"muted"));
  if(r.horizon&&r.evidence) root.append(element("small","分級下限 · 90 高度正向、80 正向、70 偏正向、60 中立、50 偏負向，低於 50 負向。","muted"));
  if(r.missing?.length) root.append(element("p","待補項目 · "+r.missing.map(k=>r.labels[k]).join("、"),"quality-warn"));
  const layout=element("div",undefined,"rating-layout"),radar=element("div"),bars=element("div");
  layout.append(radar,bars);root.append(layout);
  ratingRadar(radar,r.items,r.labels);
  radar.append(element("small","每軸 0～100 分，每圈 25 分。未評估的軸留空，涵蓋率不足時不計總分。","muted"));
  const reasons=[];
  for(const k of keys){
    const item=r.items[k], value=item.score, row=element("div",undefined,"rating-row");
    const track=element("span"),bar=element("i");
    if(Number.isFinite(value)){bar.style.width=value+"%";track.append(bar);}
    const weight=r.weights?.[k];
    row.append(element("span",r.labels[k]+(weight==null?"":" · "+weight+"%")),track,element("strong",value==null?"未評估":num(value)));
    bars.append(row);
    const prior=prev?.dimensions?.[k];
    const delta=Number.isFinite(prior)&&Number.isFinite(value)?(value>prior?"+":"")+num(value-prior):"—";
    const before=review.changes?.[k]?.prior;
    reasons.push([r.labels[k],...(review.comparable?[num(prior),num(value),delta]:[]),
      before?"前次 "+before+"\n本次 "+item.rationale:item.rationale]);
  }
  chartBrief(bars,"評分維度",{latest:r.label+" · 涵蓋率 "+num(r.coverage)+"%"});
  if(prev){
    const msg=review.comparable?"同版本，僅比較有完整數值的項目。":"評分版本不同，僅並列，不計差值。";
    root.append(element("p","前次 "+prev.date+" · "+(prev.score_version||"舊版")+" · "+(prev.score==null?"未完整評分":num(prev.score)+" 分")+"。"+msg));
  }
  const table=modelTable(["維度",...(review.comparable?["前次","本次","差值"]:[]),"本次依據與資料缺口"],reasons);
  table.classList.add("rating-evidence");root.append(table);
  const trail=[...(review.history||[]),{date:d.date,score:d.score,coverage:d.coverage}];
  if(trail.length>1){
    root.append(element("h3","同版研究趨勢"),element("small","本機快照依研究順序等距排列 · 綠色為總分，藍色為涵蓋率（%）。未完整評分時總分留空。","muted"));
    seriesPlot(root,trail.map(p=>({date:p.date,values:[p.score,p.coverage,0,100],
      note:"研究總分 "+num(p.score)+" · 涵蓋率 "+num(p.coverage)+"%"})),"同版研究趨勢",["var(--accent)","var(--base)"]);
  }else root.append(element("small","尚無同版歷史可比較。","muted"));
  return root;
}
