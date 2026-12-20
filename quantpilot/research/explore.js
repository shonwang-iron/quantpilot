"use strict";
// Native SVG, shared page helpers from desk.js and ui.js. Only local snapshots are read.
function referenceLink(url,label){
  const a=element("a",label||url);
  try{
    const u=new URL(url);
    if(u.protocol!=="https:"||u.username||u.password)throw new Error();
    a.href=u.href;a.target="_blank";a.rel="noopener noreferrer";
    return a;
  }catch{return element("span",label||"來源未提供");}
}
function heatmap(grid,target,currency,months=12){
  for(const cell of grid.querySelectorAll("td:not(:first-child)")){
    const value=Number(cell.textContent.replaceAll(",",""));
    if(!Number.isFinite(value))continue;
    const delta=(value/target-1)*100;
    cell.style.background="color-mix(in srgb, var("+(delta>=0?"--accent":"--red")+") "+Math.min(32,Math.abs(delta)*2)+"%, var(--card))";
    cell.append(element("small"," "+(delta>0?"+":"")+num(delta)+"%"));
  }
  chartBrief(grid,"估值敏感度",{latest:"中心 "+num(target)+" "+currency,scope:months+" 個月假設，百分比相對中心"});
  grid.prepend(element("small",months+" 個月情境 · "+currency+" · 色階及百分比為相對中心假設的差距"));
  return grid;
}
function canvas(root,label,height=300,meta={}){
  const wrap=element("div",undefined,"scroll figure"),ns="http://www.w3.org/2000/svg";
  const svg=document.createElementNS(ns,"svg");
  svg.setAttribute("viewBox","0 0 840 "+height);
  svg.setAttribute("aria-label",label);
  wrap.append(svg);root.append(wrap);chartBrief(root,label.split("，")[0],meta);
  function shape(tag,attrs,text){
    const a=document.createElementNS(ns,tag);
    for(const [key,v] of Object.entries(attrs))a.setAttribute(key,v);
    if(text!=null)a.textContent=text;
    svg.append(a);return a;
  }
  return {svg,shape};
}
function holdingMap(root,entries,title){
  const total=entries.reduce((a,b)=>a+b[1],0);
  if(!(total>0&&total<=101)){root.append(element("p","缺少有效持股權重。"));return;}
  const out=element("p",undefined,"readout");
  root.append(element("small",title+" · 面積按圖內合計 "+num(total)+"% 正規化，未揭露部位不在圖內。"),out);
  const {shape}=canvas(root,title,250,{latest:"已揭露合計 "+num(total)+"%"});
  function split(list,x,y,w,h){
    if(list.length>1){
      const sum=list.reduce((a,b)=>a+b[1],0);
      let i=1,part=list[0][1];
      while(i<list.length-1&&part<sum/2)part+=list[i++][1];
      const t=part/sum;
      if(w>h){
        split(list.slice(0,i),x,y,w*t,h);split(list.slice(i),x+w*t,y,w*(1-t),h);
      }else{
        split(list.slice(0,i),x,y,w,h*t);split(list.slice(i),x,y+h*t,w,h*(1-t));
      }
      return;
    }
    const [key,value]=list[0],label=key+" · "+num(value)+"%";
    const rect=shape("rect",{x,y,width:w,height:h,fill:"var(--accent)",opacity:.25+.65*Math.sqrt(value/total),
      stroke:"var(--card)",tabindex:0,"aria-label":label});
    rect.onfocus=rect.onpointerenter=rect.onclick=()=>out.textContent=label;
    if(w>label.length*9&&h>24)shape("text",{x:x+w/2,y:y+h/2+5,"text-anchor":"middle","pointer-events":"none"},label);
  }
  split(entries,0,0,840,250);out.textContent=entries[0][0]+" · "+num(entries[0][1])+"%";
}
function observations(root,rows,config){
  if(!rows.length){root.append(element("p","這份快照缺少可比較的資料。","muted"));return;}
  const out=element("div",undefined,"readout");
  out.setAttribute("aria-live","polite");root.append(out);
  const observation=chartObservation(rows,r=>Object.hasOwn(r,"index")?r.index:r.c??r.values[0]);
  const last=rows.at(-1),meta={...observation,source:last.ref?.source||last.events?.find(e=>e.level==="來源")?.source};
  if(last.note)meta.latest=last.note;
  if(last.bands)Object.assign(meta,{asof:null,trend:"不同期限的假設",change:"各期限獨立比較",scope:"情境估值"});
  const {shape,svg}=canvas(root,config.title+"，左右鍵查閱資料",300,meta);
  const values=rows.flatMap(r=>r.values).filter(Number.isFinite);
  if(!values.length){root.append(element("p","無有效觀測值。"));return;}
  const lo=Math.min(...values),hi=Math.max(...values),span=hi-lo||1;
  const w=738/rows.length,x=i=>87+w*(i+.5),y=v=>215-183*(v-lo)/span;
  const line=(x1,y1,x2,y2,stroke,width=1)=>shape("line",{x1,y1,x2,y2,stroke,"stroke-width":width});
  const label=(x,y,t,anchor="middle")=>shape("text",{x,y,"text-anchor":anchor},t);
  for(let i=0;i<=(lo===hi?0:4);i++){
    const v=lo+(hi-lo)*i/4;
    const axisText=Math.abs(v)>=1e12?num(v/1e12)+"兆":Math.abs(v)>=1e7?num(v/1e8)+"億":Math.abs(v)>=1e4?num(v/1e4)+"萬":num(v);
    line(87,y(v),825,y(v),"var(--line)");label(80,y(v)+4,axisText,"end");
  }
  if(lo<0&&hi>0)line(87,y(0),825,y(0),"var(--muted)");
  label(87,288,rows[0].date,"start");
  if(rows.length>1)label(825,288,rows.at(-1).date,"end");
  config.paint({rows,w,x,y,shape,line,label});
  const cursor=line(0,14,0,267,"var(--muted)");
  cursor.setAttribute("stroke-dasharray","3 3");
  let pos=rows.length-1;
  function focus(index){
    pos=Math.max(0,Math.min(rows.length-1,index));
    cursor.setAttribute("x1",x(pos));cursor.setAttribute("x2",x(pos));
    out.replaceChildren(element("strong",rows[pos].date+"　"),document.createTextNode(rows[pos].note));
    for(const e of rows[pos].events||[])out.append(referenceLink(e.url,e.level+" · "+e.source+" · "+e.title));
  }
  svg.setAttribute("tabindex","0");
  svg.onpointermove=svg.onclick=e=>{
    const box=svg.getBoundingClientRect();
    focus(Math.floor(((e.clientX-box.left)*840/box.width-87)/w));
  };
  svg.onkeydown=e=>{
    if(["ArrowRight","ArrowLeft","Home","End"].includes(e.key)){
      e.preventDefault();
      focus(e.key==="Home"?0:e.key==="End"?rows.length-1:pos+(e.key==="ArrowRight"?1:-1));
    }
  };
  focus(pos);
}
function seriesPlot(root,rows,title,colors,levels){
  observations(root,rows,{title,paint({rows,x,y,shape,line}){
    if(levels)for(let j=1;j<levels.length;j++){
      shape("rect",{x:87,y:y(levels[j]),width:738,height:y(levels[j-1])-y(levels[j]),
        fill:j<=2?"var(--accent)":"var(--warn)",opacity:j===1||j===4?.22:.09});
    }
    if(rows.length>180){
      colors.forEach((color,j)=>{
        let d="",pen=false;
        rows.forEach((r,i)=>{
          const v=r.values[j];
          if(Number.isFinite(v))d+=(pen?"L":"M")+x(i).toFixed(2)+" "+y(v).toFixed(2);
          pen=Number.isFinite(v);
        });
        shape("path",{d,stroke:color,"stroke-width":2,fill:"none"});
      });
      return;
    }
    rows.forEach((r,i)=>colors.forEach((c,j)=>{
      const v=r.values[j];
      if(!Number.isFinite(v))return;
      if(i&&Number.isFinite(rows[i-1].values[j]))line(x(i-1),y(rows[i-1].values[j]),x(i),y(v),c,2);
      shape("circle",{cx:x(i),cy:y(v),r:3,fill:c});
    }));
  }});
}
function candles(root,d,days){
  const bars=d.candles.slice(-days),rows=[];
  root.append(element("small",(d.type==="指數"?"點位 · 成交量依來源":d.currency+"／股 · 下方成交量（股）")+" · "+
    (d.market==="TW"?"紅漲綠跌":"綠漲紅跌")+" · ◆ 當日發布 L2／L3"));
  if(!bars.length){root.append(element("p",d.quality.blocks.join("、")||"沒有可用日線。"));return;}
  for(const [date,o,h,l,c,v] of bars){
    const ok=[o,h,l,c].every(n=>Number.isFinite(n)&&n>0)&&h>=Math.max(o,c)&&l<=Math.min(o,c);
    rows.push({date,o,h,l,c,v,ok,values:ok?[h,l]:[c],events:d.events.filter(e=>e.date===date),
      note:(ok?"開 "+num(o)+"　高 "+num(h)+"　低 "+num(l):"開高低資料不足")+"　收 "+num(c)+"　量 "+num(v)});
  }
  const max=Math.max(1,...rows.map(r=>r.v||0));
  observations(root,rows,{title:"日 K 線與成交量",paint({w,x,y,line,shape,label}){
    label(80,253,"成交量","end");
    rows.forEach((r,i)=>{
      const color=!r.ok||r.o===r.c?"var(--muted)":r.c>r.o?"var(--up)":"var(--down)";
      if(r.ok)line(x(i),y(r.h),x(i),y(r.l),color);
      line(x(i),y(r.c),x(i),r.ok&&r.c!==r.o?y(r.o):y(r.c)+1,color,Math.min(16,w*.68));
      if(r.v>0)line(x(i),268,x(i),268-40*r.v/max,color,Math.min(16,w*.68));
      if(r.events.length)label(x(i),y(r.ok?r.h:r.c)-6,"◆");
    });
  }});
  const missing=d.events.filter(e=>e.date>=rows[0].date&&!rows.some(r=>r.date===e.date));
  if(missing.length){
    const details=element("details");details.append(element("summary","未對應交易日的公告與新聞 · "+missing.length));
    for(const e of missing)details.append(referenceLink(e.url,e.date+" · "+e.title));
    root.append(details);
  }
}
function forecastBands(root,d){
  const colors=["var(--risk)","var(--base)","var(--forecast)"];
  root.append(element("small","未來情境 · "+d.currency+" · 每組由左至右為悲觀、基準、樂觀。上下界顯示情境範圍，非信賴區間。各期等距排列。"));
  const order={Bear:0,Base:1,Bull:2};
  const rows=d.selected.filter(g=>g.bands?.length===3)
    .map(g=>({...g,bands:[...g.bands].sort((a,b)=>order[a.case]-order[b.case])}))
    .sort((a,b)=>a.months-b.months).map(g=>({
    date:g.months+" 月",values:g.bands.flatMap(b=>[b.low_price,b.high_price]),bands:g.bands,
    note:[g.method,g.basis==="adjusted"?"還原報酬等值":g.basis==="close"?"價格":"舊快照口徑待核對",
      ...g.bands.map(b=>cases[b.case]+" "+num(b.low_price)+"～"+num(b.high_price))].join(" · ")
  })).filter(r=>r.values.every(Number.isFinite));
  observations(root,rows,{title:"未來三情境",paint({w,x,y,line,label}){
    rows.forEach((r,i)=>{
      label(x(i),250,r.date);
      r.bands.forEach((b,j)=>{
        const xx=x(i)+(j-1)*w*.23;
        line(xx,y(b.low_price),xx,y(b.high_price)+1,colors[j],Math.min(25,w*.18));
      });
    });
  }});
}

function chooser(root,title,options,render){
  if(!options.length){root.append(element("p","快照中沒有可用的"+title+"資料。","muted"));return;}
  const select=element("select"),area=element("div");
  select.setAttribute("aria-label",title);
  setOptions(select,options);
  select.onchange=()=>{area.replaceChildren();render(area,select.value);};
  root.append(select,area);select.onchange();
}
function industryEditor(item){
  const details=element("details"),message=element("p"),input=element("textarea");
  details.append(element("summary","編輯本機產業資料 · 下次研究套用"));
  let version;
  input.rows=12;input.setAttribute("aria-label","產業資料 JSON");input.disabled=true;
  const save=button("儲存產業資料",async()=>{
    save.disabled=true;
    try{
      const res=await request("/api/industry",{key:item.key,version,content:input.value});
      version=res.version;message.textContent="已儲存。更新研究後會產生新快照。";
    }catch(e){message.textContent=e.message;}
    finally{save.disabled=false;}
  });
  save.disabled=true;
  details.ontoggle=async()=>{
    if(!details.open||version)return;
    try{
      const res=await request("/api/industry",{key:item.key});
      input.value=res.content;version=res.version;input.disabled=false;save.disabled=false;
    }catch(e){message.textContent=e.message;}
  };
  details.append(element("p","這是 "+item.key+" 的 industry.json，儲存會取代本機輸入。切換圖表前請儲存。"),
    element("small","各筆必填 source、date（發布日）、url（HTTPS）。nodes 填 role、name、relation，可加 key。series 填 period（季末）、value（產業營收年增 %）。非曆年制另填 fiscal_period（YYYY-Q1 至 Q4）及 fiscal_url（財季佐證）。outlook 填 years、text。peers 填 name、metric、period、unit、value。完整規格見 RESEARCH.md。"),
    element("small","進階 indicators 每筆另填 metric、name、unit、period（觀測日）、value、note（口徑與假設）。可補產業規模、市占率、供給、需求、庫存、資本支出、總經、評級、市場預期、年費率、經理費率、地區權重、外資持股、大戶持股、融資餘額、融券餘額。"),
    input,save,message);
  return details;
}
function industryView(root,d,item){
  const sector=d.industry;
  root.append(element("h3",sector.sector+"　·　"+sector.cycle),element("p",sector.reason,"muted"));
  if(sector.series.length)seriesPlot(root,sector.series.map(r=>({date:r.period,values:[r.value],
    note:"產業營收年增 "+num(r.value)+"% · "+r.source+" "+r.date})),"產業營收年增率（%）",["var(--accent)"]);
  const chain=element("div",undefined,"chain"),detail=element("div",undefined,"readout");
  const refs=(target,r)=>{
    target.append(element("small",[r.status||"本機補充，待核實",r.source,r.date||"發布日未知"].join(" · ")));
    for(const u of r.urls||[r.url])target.append(referenceLink(u));
  };
  let first;
  for(const role of ["上游","研究標的","下游","競爭者","相關企業"]){
    const group=element("div"),nodes=sector.nodes.filter(n=>n.role===role);
    if(!nodes.length&&["競爭者","相關企業"].includes(role))continue;
    group.append(element("small",role==="上游"?"上游 →":role==="下游"?"→ 下游":role));
    if(role==="研究標的")group.append(element("strong",d.name));
    else if(!nodes.length)group.append(element("span","待補證據","muted"));
    for(const n of nodes){
      const b=button(n.name,()=>{
        chain.querySelectorAll("button").forEach(x=>x.setAttribute("aria-pressed",String(b===x)));
        detail.replaceChildren(element("strong",n.name+" · "+n.role),element("p",n.relation));refs(detail,n);
        const related=latestItems().find(x=>x.key===n.key);
        if(related)detail.append(link(related,"查看 "+n.key+" 的最新研究 ↗"));
      });
      first??=b;group.append(b);
    }
    chain.append(group);
  }
  root.append(chain,detail);
  if(first)first.click();
  else detail.textContent="尚無附來源的企業關係。可在下一次研究前補充 industry.json。";
  root.append(element("small","節點顯示發布當時的關係，請回查原文。不同來源可能有出入。"));
  if(sector.impacts.length)root.append(modelTable(["因素","方向","程度","期間","可能性","價格反映","論點影響"],
    sector.impacts.map(r=>[r.name,r.direction,r.impact,r.timing,r.likelihood,r.priced_in,r.thesis_effect])));
  for(const y of [1,3,5]){
    const list=sector.outlook.filter(o=>o.years===y);
    if(!list.length)kv(root,y+" 年展望（推論）","未評估");
    for(const r of list)kv(root,y+" 年展望 · "+r.status,r.text);
  }
  const docs=element("details");docs.append(element("summary","指標、同業及展望來源"));
  for(const r of [...sector.series,...sector.impacts,...sector.peers,...sector.outlook]){
    docs.append(element("p",r.name||r.period||r.years+" 年"));refs(docs,r);
  }
  if(docs.children.length>1)root.append(docs);
  root.append(industryEditor(item));
  const events=d.events.filter(e=>sector.nodes.some(n=>e.title.toLowerCase().includes(n.name.toLowerCase())));
  if(events.length){
    root.append(element("h3","近期新聞標題提及關聯企業"));
    for(const e of events)root.append(referenceLink(e.url,e.date+" · "+e.source+" · "+e.title));
  }
}
function peers(root,d){
  const rows=d.industry.peers;
  if(rows.length)root.append(modelTable(["企業","指標","期間","數值","來源（待核實）"],
    rows.map(r=>[r.name,r.metric,r.period,num(r.value)+r.unit,r.source])));
  const periods=[...new Set(rows.map(r=>r.period))];
  chooser(root,"同業期間",periods.map(p=>[p,p]),(target,period)=>{
    const current=rows.filter(r=>r.period===period);
    const names=[...new Set(current.map(r=>r.name))];
    const axes=new Map();
    for(const r of current){
      const id=JSON.stringify([r.metric,r.unit]);
      if(!axes.has(id))axes.set(id,{label:r.metric+" ("+r.unit+")",values:new Map()});
      const val=axes.get(id).values;
      val.set(r.name,val.has(r.name)?null:r.value);
    }
    const shared=[...axes.values()].filter(a=>names.every(n=>Number.isFinite(a.values.get(n))));
    if(shared.length<3||names.length<2){
      target.append(element("p","雷達圖需至少兩家企業及三項同期間、同單位且不重複的共同指標。"));return;
    }
    target.append(element("small","同軸按本組最小至最大值縮放，相同值置中。距中心較遠僅表示數字較大。"));
    const {shape}=canvas(target,"同業指標雷達圖",330);
    function point(i,r){
      const t=i*2*Math.PI/shared.length;
      return [420+Math.sin(t)*r,165-Math.cos(t)*r];
    }
    shared.forEach((a,i)=>{
      const [x,y]=point(i,145);
      shape("line",{x1:420,y1:165,x2:x,y2:y,stroke:"var(--line)"});
      shape("text",{x,y,"text-anchor":"middle"},a.label);
    });
    names.forEach((n,j)=>{
      const color="hsl("+(165+j*137)%360+" 60% 48%)";
      const points=shared.map((a,i)=>{
        const v=[...a.values.values()],min=Math.min(...v),span=Math.max(...v)-min;
        return point(i,18+105*(span?(a.values.get(n)-min)/span:.5)).join(",");
      });
      const poly=shape("polygon",{points:points.join(" "),stroke:color,"stroke-width":2,fill:color,"fill-opacity":.08});
      const toggle=button(n,()=>{poly.hidden=!poly.hidden;poly.style.display=poly.hidden?"none":"";toggle.setAttribute("aria-pressed",String(!poly.hidden));});
      toggle.style.borderColor=color;toggle.setAttribute("aria-pressed","true");target.append(toggle);
    });
    for(const r of current)target.append(referenceLink(r.urls[0],r.name+" · "+r.metric+" · "+r.source+" ↗"));
  });
}
function explorer(item,d){
  const card=panel("互動圖表"),fund=d.type==="ETF",accent="var(--accent)";
  card.classList.add("explorer");
  card.append(element("small",item.key+" · 研究日 "+d.date+" · 移動游標或聚焦圖表後用 ← → 查閱。窄螢幕可左右滑動。"));
  const plots={
    "三情境預測區間":root=>forecastBands(root,d),
    "預測與實際":root=>{
      const recent=d.performance?.recent||[];
      root.append(element("small","來源 · 本機到期追蹤（%） · 綠色為原預估中樞，橙色為到期實際報酬。"));
      const keys=[...new Set(recent.map(r=>r.method+" · "+r.months+" 月"))];
      chooser(root,"到期模型",keys.map(k=>[k,k]),(node,k)=>seriesPlot(node,recent.filter(r=>r.method+" · "+r.months+" 月"===k)
        .sort((a,b)=>a.maturity.localeCompare(b.maturity)).map(r=>({date:r.maturity,values:[r.center,r.actual],
          note:r.issued+" 預估 "+num(r.center)+"% · 到期 "+num(r.actual)+"%"})),k,[accent,"var(--warn)"]));
    }
  };
  if(item.key.startsWith("TW-")&&d.type!=="指數")plots["法人買賣超"]=root=>{
    root.append(element("small","歷次研究觀測日 · 單位股 · 缺日不補值。"));
    const keys=[...new Set(d.flows.flatMap(r=>Object.keys(r.net_shares)))];
    chooser(root,"法人",keys.reverse().map(k=>[k,k]),(node,k)=>{
      const rows=d.flows.filter(r=>Number.isFinite(r.net_shares[k])).map(r=>({date:r.date,values:[r.net_shares[k],0],
        note:num(r.net_shares[k])+" 股 · "+(r.evidence?.source||"法人快照")}));
      observations(node,rows,{title:k,paint({rows,x,y,w,line}){
        rows.forEach((r,i)=>line(x(i),y(0),x(i),y(r.values[0]),r.values[0]<0?"var(--red)":accent,Math.min(36,w*.6)));
      }});
    });
  };
  if(fund){
    plots["ETF 持股矩形圖"]=root=>{
      root.append(element("small",(d.model.holdings_date||"持股日期未知")+" · "+(d.holdingsSource||"持股快照")+(d.model.complete?"":" · 揭露不完整")));
      holdingMap(root,Object.entries(d.holdings).sort((a,b)=>b[1]-a[1]),"已揭露權重（%）");
    };
  }else if(d.type==="股票"){
    plots["本益比河流圖"]=root=>{
      const pe=d.model.multiples.pe,q=pe.quantiles;
      root.append(element("small","近 60 筆歷史月末 PE（倍） · FinMind 或本機快照 · "+
        (q?"全樣本 P10／25／50／75／90 分界 "+q.map(num).join("／")+"，僅供回顧。":"不足 12 個月不畫分位帶。")));
      seriesPlot(root,(pe.points||[]).map(([date,v])=>({date,values:[v,...(q||[])],note:num(v)+" 倍"})),"本益比（倍）",[accent],q);
    };
    plots["營收與 EPS 成長"]=root=>{
      const label=r=>(r.metric==="eps"?"EPS":"營收")+" · "+r.basis+" · "+r.unit;
      const keys=[...new Set(d.growth.map(label))];
      chooser(root,"財報",keys.map(k=>[k,k]),(node,k)=>{
        const rows=d.growth.filter(r=>label(r)===k).reverse();
        node.append(element("small","實際數值 · 同期增幅在游標列顯示，缺基期不推算。"));
        seriesPlot(node,rows.map(r=>({date:r.period,values:[r.value],
          note:num(r.value)+r.unit+" · 年增 "+num(r.yoy)+"% · "+(r.source||"財報快照")})),k,[accent]);
      });
    };
    plots["同業比較雷達"]=root=>peers(root,d);
  }
  if(d.type!=="指數")plots["產業週期與供應鏈"]=root=>industryView(root,d,item);
  chooser(card,"互動圖表",Object.keys(plots).map(k=>[k,k]),(node,k)=>{
    try{plots[k](node);chartContext(node,k,d);}catch(error){node.textContent="圖表無法顯示，請核對快照。"+error.message;}
  });
  return card;
}

function compareReplies(history){
  const root=panel("AI 回覆比較與核對"),controls=element("div",undefined,"reply-select"),body=element("div");
  root.classList.add("audit");
  root.append(element("small","從同一份研究選 1～4 筆。所有回覆均未查證，結果不影響正式論點或評分。"),controls,body);
  const boxes=history.map((r,i)=>{
    const label=element("label"),box=element("input");
    box.type="checkbox";box.checked=i<2;box.onchange=display;
    label.append(box,document.createTextNode("#"+(i+1)+" "+(r.source||"未標示")+" · "+new Date(r.saved).toLocaleString("zh-TW")));
    controls.append(label);return box;
  });
  function display(){
    const selected=history.map((r,i)=>({...r,id:"#"+(i+1)})).filter((r,i)=>boxes[i].checked);
    body.replaceChildren();
    boxes.forEach(b=>b.disabled=!b.checked&&selected.length>=4);
    if(!selected.length)return;
    const labels=selected.map(r=>r.id+" "+(r.source||"未標示"));
    const fields=selected.map(r=>r.review.fields);
    const rows=[];
    for(const key of ["資料日期","幣別","摘要","投資論點","基本面","產業展望","利多","風險","補充回答"]){
    const values=fields.map((f,i)=>f[key]||(key==="摘要"?selected[i].answer.slice(0,600):""));
      if(values.some(x=>x.length))rows.push([key,...values.map(v=>Array.isArray(v)?v.join("\n"):v)]);
    }
    const shared=new Map(),concerns=[];
    function add(label,text,index){
      const value=text.trim().replace(/\s+/g," ");
      if(!value)return;
      const key=label+" · "+value;
      if(!shared.has(key))shared.set(key,new Set());
      shared.get(key).add(selected[index].id);
    }
    for(const [i,r] of selected.entries()){
      const f=fields[i];
      for(const label of ["利多","風險"])for(const v of f[label]||[])add(label,v,i);
      for(const u of r.review.urls){
        let url;
        try{url=new URL(u);}catch{continue;}
        url.hash="";
        for(const k of [...url.searchParams.keys()])if(/^utm_/i.test(k))url.searchParams.delete(k);
        add("共同引用",url.href,i);
      }
      for(const s of [f["摘要"],f["投資論點"],...(!f["摘要"]?r.answer.split(/\n/).slice(0,100):[])])
        if(s?.trim().length>=4)add("相同敘述",s,i);
      for(const b of f["情境"]||[])rows.push([r.id+" · "+b["月數"]+" 月 "+b["類型"],
        ...fields.map((_,j)=>j!==i?"":(b["價格下限"]==null?"未估價":(f["幣別"]||"幣別未知")+" "+b["價格下限"]+"～"+b["價格上限"])+" · "+b["假設"])]);
      for(let j=0;j<i;j++){
        const g=fields[j],pair=selected[j].id+"／"+r.id+"　";
        for(const [a,b] of [[g,f],[f,g]]){
          const risks=new Set((b["風險"]||[]).map(x=>x.trim()));
          for(const v of a["利多"]||[])if(risks.has(v.trim()))concerns.push(pair+"同一事項分列多空 · "+v);
        }
        if(!r.review.comparable||!selected[j].review.comparable)continue;
        for(const a of f["主張"]||[])for(const b of g["主張"]||[]){
          if(["指標","期間","單位"].every(k=>a[k]===b[k])&&a["數值"]!==b["數值"])
            concerns.push(pair+a["指標"]+" "+a["期間"]+" · "+b["數值"]+" 與 "+a["數值"]+a["單位"]);
        }
        for(const a of f["情境"]||[])for(const b of g["情境"]||[]){
          if(a["月數"]===b["月數"]&&a["類型"]===b["類型"]&&a["價格下限"]!=null&&b["價格下限"]!=null&&
             (a["價格上限"]<b["價格下限"]||b["價格上限"]<a["價格下限"]))
            concerns.push(pair+a["月數"]+" 月"+a["類型"]+"價格區間無交集");
        }
      }
    }
    if(selected.length>1){
      if(new Set(selected.map(r=>r.review.digest)).size>1)body.append(element("p","提示詞版本不同，請先核對所選資料與研究方向。","quality-warn"));
      if(selected.some(r=>!r.review.comparable))body.append(element("p","資料日期、幣別或格式不完整或不一致的回覆，已排除數值互比。","quality-warn"));
      const common=[...shared].filter(([,ids])=>ids.size>1).map(([k,ids])=>[...ids].join("／")+"　"+k);
      for(const [title,list] of [["相同敘述與重複引用",common],["需複核的分歧",concerns]]){
        body.append(element("h3",title+" · "+list.length));
        for(const note of list.slice(0,30))body.append(element("p",note));
      }
      body.append(element("small","僅比對相同文字、網址、同期間同單位的數值與同類情境。最多列前 30 項。引用相同無法視為獨立佐證，未偵測到分歧也不代表一致。"));
    }
    body.append(modelTable(["研究項目",...labels],rows));
    for(const [i,r] of selected.entries()){
      body.append(element("h3",labels[i]+" · 快照同網址 "+r.review.matched+"／"+r.review.urls.length));
      for(const w of r.review.warnings)body.append(element("p",w));
      const details=element("details");details.append(element("summary","查看引用網址"));
      for(const u of r.review.urls)details.append(referenceLink(u));
      if(r.review.urls.length)body.append(details);
    }
  }
  display();return root;
}
