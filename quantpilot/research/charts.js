"use strict";
// Each panel shares one trading-session coordinate system, including keyboard navigation.
const studyColors=["var(--accent)","var(--base)","var(--forecast)","var(--risk)","var(--gold)","var(--muted)"];
const averages=[5,10,20,60,120,240];
const optionalStudies=["EMA20","布林通道","斐波那契","KD","ADX","ATR","OBV","量價分布"];
function studyControls(root,hidden,redraw){
  const row=element("div",undefined,"row switches study-switches");
  for(const [i,key] of [...averages.map(n=>"MA"+n),"支撐壓力","消息","訊號","成交量","MACD","RSI","回撤","波動率",...optionalStudies].entries()){
    const b=button(key,()=>{
      if(hidden.has(key))hidden.delete(key);else hidden.add(key);
      b.setAttribute("aria-pressed",String(!hidden.has(key)));redraw();
    },"quiet");
    if(i<6)b.style.borderBottom="3px solid "+studyColors[i];
    b.setAttribute("aria-pressed",String(!hidden.has(key)));row.append(b);
  }
  root.append(row);
}
function studyChart(root,bars,points,hidden,unit){
  const show=k=>!hidden.has(k), is=Number.isFinite;
  const rows=bars.map(([date,o,h,l,c,v],i)=>({...points[i],date,o,h,l,c,v:is(v)&&v>=0?v:null}));
  const names=["成交量","MACD","RSI","回撤","波動率","KD","ADX","ATR","OBV"].filter(show);
  const out=element("div",undefined,"readout"),news=element("div",undefined,"study-news");
  out.setAttribute("aria-live","polite");
  root.append(out);
  const height=352+names.length*102;
  const {svg,shape}=canvas(root,"技術與風險共用時間軸，左右鍵逐日查閱，Home 和 End 跳至首尾",height,chartObservation(rows,r=>r.c," "+unit));
  svg.classList.add("studies");svg.setAttribute("tabindex","0");
  const w=730/rows.length,x=i=>90+w*(i+.5);
  const line=(x1,y1,x2,y2,stroke,dash="")=>shape("line",{x1,y1,x2,y2,stroke,"stroke-dasharray":dash});
  const label=(x,y,t,anchor="end")=>shape("text",{x,y,"text-anchor":anchor},t);
  const path=(d,stroke,width=1.6,dash="")=>shape("path",{d,stroke,"stroke-width":width,fill:"none","stroke-dasharray":dash});
  const up="var(--up)",down="var(--down)",gold="var(--gold)",risk="var(--risk)",grid="var(--line)";
  const series=(get,y,color,dash)=>{
    let pen=false,d="";
    rows.forEach((r,i)=>{
      const v=get(r);
      if(is(v))d+=(pen?"L":"M")+x(i).toFixed(2)+" "+y(v).toFixed(2);
      pen=is(v);
    });
    path(d,color,1.6,dash);
  };
  function axis(top,size,values,title,format=num){
    const nums=values.filter(is);
    label(80,top-11,title);
    if(!nums.length){label(100,top+size/2,"樣本不足","start");return null;}
    const lo=Math.min(...nums),hi=Math.max(...nums),span=hi-lo||1;
    const y=v=>top+size*(hi===lo?.5:(hi-v)/span);
    for(const v of hi===lo?[hi]:size>100?[lo,lo+span/4,lo+span/2,hi-span/4,hi]:[lo,hi]){
      line(90,y(v),820,y(v),grid);label(80,y(v)+5,format(v));
    }
    if(lo<0&&hi>0)line(90,y(0),820,y(0),"var(--muted)","3 4");
    return y;
  }
  const mas=averages.filter(n=>show("MA"+n));
  const range=rows.flatMap(r=>[r.c,r.h,r.l,r.o,...mas.map(n=>r.ma[n]),...(show("支撐壓力")?[r.support,r.resistance]:[])]);
  if(show("布林通道"))for(const r of rows)range.push(r.upper,r.lower);
  if(show("EMA20"))for(const r of rows)range.push(r.ema20);
  const y=axis(48,220,range,unit);
  const ceiling=Math.max(...rows.map(r=>r.h??r.c)),floor=Math.min(...rows.map(r=>r.l??r.c));
  if(show("量價分布")){
    const bins=Array(15).fill(0),step=(ceiling-floor||1)/bins.length;
    for(const r of rows)if(is(r.v))bins[Math.max(0,Math.min(14,Math.floor((r.c-floor)/step)))]+=r.v;
    const max=Math.max(...bins);
    if(max&&ceiling>floor)bins.forEach((n,j)=>{
      const bottom=floor+j*step,top=bottom+step;
      const a=shape("rect",{x:90,y:y(top),width:n/max*155,height:Math.max(1,y(bottom)-y(top)-1),fill:"var(--base)",opacity:.24});
      const tip=document.createElementNS(svg.namespaceURI,"title");
      tip.textContent=num(bottom)+"～"+num(top)+" · 量 "+num(n);a.append(tip);
    });
    else label(100,64,"缺少成交量或價格區間","start");
  }
  if(show("斐波那契")&&ceiling>floor)for(const ratio of [.236,.382,.5,.618,.786]){
    const v=ceiling-(ceiling-floor)*ratio;
    line(90,y(v),820,y(v),gold,"3 5");label(815,y(v)-3,num(100*ratio)+"% · "+num(v));
  }
  const full=r=>[r.o,r.h,r.l].every(is)&&r.h>=Math.max(r.o,r.c)&&r.l<=Math.min(r.o,r.c);
  const color=r=>r.c===r.o||!full(r)?"var(--muted)":r.c>r.o?up:down;
  for(const col of [up,down,"var(--muted)"]){
    let wick="",body="";
    rows.forEach((r,i)=>{
      if(col!==color(r))return;
      if(full(r))wick+="M"+x(i)+" "+y(r.l)+"V"+y(r.h);
      const start=full(r)?y(r.o):y(r.c);
      body+="M"+x(i)+" "+start+"V"+(y(r.c)===start?start+1:y(r.c));
    });
    path(wick,col,Math.min(1,w));path(body,col,Math.max(.45,Math.min(w*.7,13)));
  }
  if(show("支撐壓力")){
    series(r=>r.support,y,"var(--base)","5 4");series(r=>r.resistance,y,risk,"5 4");
  }
  for(const n of mas)series(r=>r.ma[n],y,studyColors[averages.indexOf(n)]);
  if(show("EMA20"))series(r=>r.ema20,y,gold,"7 2");
  if(show("布林通道"))for(const key of ["upper","lower"])series(r=>r[key],y,"var(--forecast)","3 3");
  for(const high of [true,false]){
    const values=rows.map(r=>full(r)?(high?r.h:r.l):r.c);
    const v=high?Math.max(...values):Math.min(...values),i=values.indexOf(v);
    label(x(i),y(v)+(high?-8:17),(high?"高 ":"低 ")+num(v),i<rows.length/2?"start":"end");
  }
  const relevant=r=>(show("訊號")&&r.flags.length)||(show("消息")&&r.events.length);
  const jump=element("select");jump.setAttribute("aria-label","跳至事件或技術訊號");
  jump.append(new Option("事件與訊號定位",""));
  rows.forEach((r,i)=>{
    const flags=show("訊號")?r.flags:[],events=show("消息")?r.events:[];
    if(!relevant(r))return;
    if(events.length)shape("circle",{cx:x(i),cy:12,r:4,fill:gold});
    if(flags.length)shape("path",{d:"M"+x(i)+" 305l-4 -7h8Z",fill:risk});
    const titles=[...flags,...events.map(e=>e.title)];
    jump.add(new Option(r.date+" · "+titles.join("／").slice(0,70),String(i)));
  });
  names.forEach((k,i)=>{
    const top=330+102*i;
    const keys={"成交量":["v"],MACD:["histogram","dif","signal"],RSI:["rsi"],"回撤":["drawdown"],"波動率":["volatility"],
      KD:["k","d"],ADX:["adx"],ATR:["atr"],OBV:["obv"]}[k];
    const vals=rows.flatMap(r=>keys.map(key=>r[key])).filter(is);
    const y=axis(top,70,vals.length?[...vals,...(k==="OBV"?[]:[0]),...(["RSI","KD","ADX"].includes(k)?[100]:[])]:[],k+(["回撤","波動率"].includes(k)?" %":""),
      ["成交量","OBV"].includes(k)?v=>Math.abs(v)>=1e6?num(v/1e6)+"M":num(v):num);
    if(!y)return;
    if(k==="RSI")for(const level of [30,70])line(90,y(level),820,y(level),gold,"4 4");
    if(k==="成交量"||k==="MACD"){
      const grouped=new Map();
      rows.forEach((r,j)=>{
        const v=r[keys[0]];
        if(!is(v))return;
        const c=k==="成交量"?color(r):v>=0?up:down;
        grouped.set(c,(grouped.get(c)||"")+"M"+x(j)+" "+y(0)+"V"+y(v));
      });
      for(const [c,d] of grouped)path(d,c,Math.max(.45,Math.min(w*.66,12)));
    }
    if(k==="MACD"){series(r=>r.dif,y,"var(--base)");series(r=>r.signal,y,gold);}
    else if(k==="KD"){series(r=>r.k,y,"var(--base)");series(r=>r.d,y,gold);}
    else if(k!=="成交量")series(r=>r[keys[0]],y,k==="RSI"?"var(--forecast)":risk);
  });
  label(90,height-10,rows[0].date,"start");label(820,height-10,rows.at(-1).date);
  if(rows.length>=12)for(const ratio of [.25,.5,.75]){
    const i=Math.floor(rows.length*ratio);
    label(x(i),height-10,rows[i].date);
  }
  const cursor=line(0,6,0,height-34,"var(--muted)","4 3");
  let pos=-1;
  function focus(i){
    i=Math.max(0,Math.min(rows.length-1,i));
    if(pos===i)return;
    pos=i;
    cursor.setAttribute("x1",x(i));cursor.setAttribute("x2",x(i));
    const r=rows[i],parts=["開 "+num(r.o),"高 "+num(r.h),"低 "+num(r.l),"收 "+num(r.c)];
    if(show("成交量"))parts.push("量 "+num(r.v));
    if(show("布林通道"))parts.push("布林上下界 "+num(r.upper)+" / "+num(r.lower));
    if(show("KD"))parts.push("K／D "+num(r.k)+" / "+num(r.d));
    for(const k of ["EMA20","ADX","ATR","OBV"])if(show(k))parts.push(k+" "+num(r[k.toLowerCase()]));
    for(const n of mas)parts.push("MA"+n+" "+num(r.ma[n]));
    if(show("支撐壓力"))parts.push("支撐 "+num(r.support),"壓力 "+num(r.resistance));
    if(show("MACD"))parts.push("DIF／訊號／柱 "+[r.dif,r.signal,r.histogram].map(num).join(" / "));
    if(show("RSI"))parts.push("RSI "+num(r.rsi));
    if(show("回撤"))parts.push("回撤 "+pct(r.drawdown));
    if(show("波動率"))parts.push("年化波動 "+(is(r.volatility)?num(r.volatility)+"%":"—"));
    out.replaceChildren(element("strong",r.date+" · "+(r.trend||"趨勢未評估")),...parts.map(t=>element("span",t)));
    news.replaceChildren();
    if(show("訊號")&&r.flags.length)news.append(element("strong",r.flags.join(" · "),"quality-warn"));
    if(show("消息"))for(const e of r.events)news.append(referenceLink(e.url,[e.local_time||e.date,e.session,e.effective_session!==e.date?"反應日 "+e.effective_session:"",e.kind,e.title,e.source].filter(Boolean).join(" · ")));
    jump.value=relevant(r)?String(i):"";
  }
  svg.onpointermove=svg.onclick=e=>{
    const box=svg.getBoundingClientRect();
    focus(Math.floor(((e.clientX-box.left)*840/box.width-90)/w));
  };
  svg.onkeydown=e=>{
    const keys={ArrowLeft:pos-1,ArrowRight:pos+1,Home:0,End:rows.length-1};
    if(Object.hasOwn(keys,e.key)){e.preventDefault();focus(keys[e.key]);}
  };
  jump.onchange=()=>{if(jump.value!=="")focus(+jump.value);};
  root.append(element("small","金點 · 消息與財報　橘三角 · 技術訊號　藍／橘虛線 · 支撐／壓力　MACD 藍線 DIF／金線訊號"));
  if(jump.options.length>1)root.append(jump);
  root.append(news);
  if(optionalStudies.some(show))root.append(element("p","EMA20 採指數平滑，布林為 MA20 上下兩倍標準差。KD 取 9 日，藍 K 金 D。ATR、ADX 採 14 日 Wilder 平滑。OBV 缺量後重新起算。斐波那契由可見高點向低點回推。量價分布按每日收盤價分箱加總全日量，無逐價成交資料。","muted"));
  focus(rows.length-1);
  const rules=element("details");
  rules.append(element("summary","指標定義、訊號與限制"),
    element("p","收盤高於 MA20 且 MA20 高於 MA60 為上升，反向為下降。MA20 穿越 MA60 標示黃金或死亡交叉。均線方向與 MACD（12、26、9）柱值方向相反時另列提醒。"),
    element("p","支撐與壓力取前 20 個交易日收盤低、高點。跌破低點標示跌破支撐。突破高點且成交量達前 20 日均量 1.5 倍為放量突破；若近 5 日均量較此前 5 日縮小則標示量價背離。"),
    element("p","RSI 14 自下向上穿越 30 或自上向下穿越 70 為反轉候選。回撤自所選期間起算，縮放保留原高點。波動率取近 20 日對數報酬標準差，按 252 日年化。"),
    element("p","成交量沿用來源單位，M 表示百萬。缺開高低時只畫收盤記號。消息按發布日標示，休市順延至下一筆交易日，未區分盤前盤後。訊號僅供交叉檢視。"));
  root.append(rules);
}
