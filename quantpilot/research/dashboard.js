(() => {
  "use strict";
  const context = JSON.parse(document.getElementById("chart-context").textContent);
  const charts = JSON.parse(document.getElementById("chart-data").textContent);
  const select = document.getElementById("chart-select");
  const plot = document.getElementById("chart-plot");
  const note = document.getElementById("chart-note");
  const ns = "http://www.w3.org/2000/svg";
  const colors = ["#1679b8", "#d06435", "#15936b", "#8c59bd", "#a78325"];
  function el(tag, attrs, text) {
    const node = document.createElementNS(ns, tag);
    Object.entries(attrs || {}).forEach(([k, v]) => node.setAttribute(k, String(v)));
    if (text !== undefined) node.textContent = text;
    return node;
  }
  function svg(height) {
    const s = el("svg", {viewBox: "0 0 900 " + height, role: "img"});
    plot.appendChild(s);
    return s;
  }
  function label(s, x, y, text, attrs) {
    s.appendChild(el("text", Object.assign({x, y, fill: "currentColor", "font-size": 13}, attrs), text));
  }
  function tip(node, text) { node.appendChild(el("title", {}, text)); }
  function message(text) {
    const p = document.createElement("p"); p.textContent = text; plot.appendChild(p);
  }
  function link(url) {
    if (!/^https:\/\//i.test(url || "")) return;
    const a = document.createElement("a");
    a.href = url; a.textContent = url; a.target = "_blank"; a.rel = "noopener noreferrer";
    return a;
  }
  function list(rows) {
    const ul = document.createElement("ul");
    rows.forEach(r => {
      const li = document.createElement("li");
      li.textContent = [r.date, r.title, r.detail].filter(Boolean).join("　");
      (r.urls || []).forEach(u => { const a = link(u); if (a) { li.append(" "); li.appendChild(a); } });
      ul.appendChild(li);
    });
    plot.appendChild(ul);
  }
  function lines(series) {
    const active = series.filter(s => s.points.length);
    if (!active.length) return message("資料不足，無法繪圖。");
    const keys = [...new Set(active.flatMap(s => s.points.map(p => p.x)))].sort();
    const all = active.flatMap(s => s.points.map(p => p.y));
    let min = Math.min(...all), max = Math.max(...all);
    if (min === max) { min -= 1; max += 1; }
    const x = k => 75 + 790 * keys.indexOf(k) / Math.max(1, keys.length - 1);
    const y = v => 300 - 255 * (v - min) / (max - min);
    const s = svg(360 + 20 * active.length);
    for (let i = 0; i <= 4; i++) {
      const v = min + (max-min)*i/4, yy = y(v);
      s.appendChild(el("line", {x1:75, y1:yy, x2:865, y2:yy, stroke:"#9caabb", opacity:.35}));
      label(s, 65, yy+4, v.toFixed(1), {"text-anchor":"end"});
    }
    [0, Math.floor((keys.length-1)/2), keys.length-1].forEach((i, j) =>
      label(s, x(keys[i]), 324, keys[i], {"text-anchor": j === 0 ? "start" : j === 2 ? "end" : "middle"}));
    active.forEach((a, i) => {
      const pts = [...a.points].sort((p,q) => p.x.localeCompare(q.x));
      const path = el("polyline", {points:pts.map(p => x(p.x)+","+y(p.y)).join(" "),
        fill:"none", stroke:colors[i%colors.length], "stroke-width":2});
      s.appendChild(path);
      const step = Math.max(1, Math.floor(pts.length/100));
      pts.forEach((p,j) => {
        if (j%step !== 0 && j !== pts.length-1) return;
        const dot = el("circle", {cx:x(p.x), cy:y(p.y), r:3, fill:colors[i%colors.length]});
        tip(dot, a.name + " " + p.x + " " + p.y.toFixed(2)); s.appendChild(dot);
      });
      label(s, 75, 350+i*20, a.name, {fill:colors[i%colors.length]});
    });
  }
  function forecast(rows, band) {
    if (!rows.length) return message("資料不足，無法繪圖。");
    const months = [...new Set(rows.map(r => r.months))].sort((a,b) => a-b);
    const values = rows.flatMap(r => [r.low,r.high]).filter(Number.isFinite);
    if (!values.length) return message("資料不足，無法繪圖。");
    let lo = Math.min(...values), hi = Math.max(...values);
    if (lo === hi) { lo--; hi++; }
    const x = m => 75 + 790 * months.indexOf(m)/Math.max(1,months.length-1);
    const y = v => 300 - 255*(v-lo)/(hi-lo);
    const s = svg(360);
    for (let i=0;i<=4;i++) {
      const v=lo+(hi-lo)*i/4;
      s.appendChild(el("line",{x1:75,y1:y(v),x2:865,y2:y(v),stroke:"#9caabb",opacity:.4}));
      label(s,65,y(v)+4,v.toFixed(1),{"text-anchor":"end"});
    }
    months.forEach(m => label(s,x(m),324,m+" 月",{"text-anchor":"middle"}));
    ["Bear","Base","Bull"].forEach((name,i) => {
      const points = rows.filter(r=>r.case===name).sort((a,b)=>a.months-b.months);
      const c = ["#b45b13","#245ece","#8058cb"][i];
      if (band && points.length > 1) {
        const poly = points.map(p=>x(p.months)+","+y(p.low)).concat(
          [...points].reverse().map(p=>x(p.months)+","+y(p.high))).join(" ");
        s.appendChild(el("polygon",{points:poly,fill:c,opacity:.18}));
      }
      s.appendChild(el("polyline",{points:points.map(p=>x(p.months)+","+y((p.low+p.high)/2)).join(" "),
        fill:"none",stroke:c,"stroke-width":2}));
      points.forEach(p=>{
        const dot=el("circle",{cx:x(p.months),cy:y((p.low+p.high)/2),r:4,fill:c});
        tip(dot,name+" "+p.months+" 月 "+p.low.toFixed(2)+"～"+p.high.toFixed(2)); s.appendChild(dot);
        if (band) s.appendChild(el("line",{x1:x(p.months),x2:x(p.months),y1:y(p.low),
          y2:y(p.high),stroke:c,"stroke-width":3}));
      });
      label(s,75+i*150,350,name,{fill:c});
    });
  }
  function bars(rows) {
    if (!rows.length) return message("資料不足，無法繪圖。");
    const total = rows.reduce((a,b)=>a+b.value,0);
    const s = svg(55*rows.length+30);
    rows.forEach((r,i)=>{
      const yy=20+i*55, width=650*r.value/Math.max(1,total);
      label(s,75,yy+20,r.title);
      const rect=el("rect",{x:145,y:yy,width,height:28,rx:4,fill:colors[i%colors.length]});
      tip(rect,r.value+" 筆"); s.appendChild(rect);
      label(s,155+width,yy+20,(100*r.value/Math.max(1,total)).toFixed(1)+"%");
    });
  }
  function radar(rows) {
    if (rows.length < 3) return message("至少需要三項有來源的風險評估。");
    const s=svg(420), cx=450,cy=205,r=150;
    const point=(i,v)=>[cx+r*v/5*Math.sin(2*Math.PI*i/rows.length),
                         cy-r*v/5*Math.cos(2*Math.PI*i/rows.length)];
    const poly=v=>rows.map((_,i)=>point(i,v).join(",")).join(" ");
    for(let n=1;n<=5;n++) s.appendChild(el("polygon",{points:poly(n),fill:"none",stroke:"#9caabb",opacity:.6}));
    s.appendChild(el("polygon",{points:rows.map((r,i)=>point(i,r.value).join(",")).join(" "),
      fill:colors[1], "fill-opacity":.25,stroke:colors[1],"stroke-width":2}));
    rows.forEach((r,i)=>{
      const p=point(i,5.7); label(s,p[0],p[1],r.title+" "+r.value,{"text-anchor":"middle"});
    });
  }
  function chain(data) {
    const rows=data.nodes;
    if (!rows.length) return message("尚無可驗證的供應鏈關係。");
    const upstream=rows.filter(r=>r.role==="上游");
    const downstream=rows.filter(r=>r.role==="下游");
    const other=rows.filter(r=>!["上游","下游","本公司"].includes(r.role));
    const height=Math.max(200,80+Math.max(upstream.length,downstream.length)*55);
    const s=svg(height);
    label(s,130,24,"上游",{"text-anchor":"middle"});
    label(s,770,24,"下游",{"text-anchor":"middle"});
    const cy=height/2;
    function box(x,y,name,color,detail) {
      s.appendChild(el("rect",{x:x-105,y:y-18,width:210,height:36,rx:7,fill:color,"fill-opacity":.2,
        stroke:color}));
      label(s,x,y+5,name.length>20?name.slice(0,20)+"…":name,{"text-anchor":"middle"});
      if(detail) {
        const area=el("rect",{x:x-105,y:y-18,width:210,height:36,fill:"transparent"});
        tip(area,detail); s.appendChild(area);
      }
    }
    [[upstream,130],[downstream,770]].forEach(([items,x])=>items.forEach((r,i)=>{
      const y=58+i*55;
      s.appendChild(el("line",{x1:x<450?235:665,y1:y,x2:x<450?345:555,y2:cy,
        stroke:"#8294a3","stroke-width":1.5}));
      box(x,y,r.name,colors[0],r.relation+" "+(r.urls||[]).join(" "));
    }));
    box(450,cy,data.center,colors[2],"研究標的");
    if(other.length) list(other.map(r=>({title:r.name,detail:r.role+" "+r.relation,urls:r.urls})));
  }
  function compare(rows) {
    if(!rows.length) return message("沒有同口徑比較數據。");
    const groups=[...new Set(rows.map(r=>[r.metric,r.unit,r.period].join("｜")))];
    const select=document.createElement("select");
    groups.forEach(g=>{const opt=document.createElement("option");opt.textContent=g;select.appendChild(opt);});
    plot.appendChild(select);
    const pane=document.createElement("div");plot.appendChild(pane);
    function draw() {
      pane.replaceChildren();
      const selected=rows.filter(r=>[r.metric,r.unit,r.period].join("｜")===select.value);
      const max=Math.max(1,...selected.map(r=>Math.abs(r.value)));
      const s=el("svg",{viewBox:"0 0 900 "+(selected.length*50+30),role:"img"});
      pane.appendChild(s);
      selected.forEach((r,i)=>{
        const y=15+i*50, w=290*Math.abs(r.value)/max, x=r.value<0?475-w:475;
        label(s,15,y+20,r.title);
        const bar=el("rect",{x,y,width:w,height:27,fill:r.value<0?colors[1]:colors[0],rx:3});
        tip(bar,(r.urls||[]).join(" "));s.appendChild(bar);
        label(s,790,y+20,r.value.toFixed(2)+" "+r.unit);
      });
      s.appendChild(el("line",{x1:475,x2:475,y1:5,y2:selected.length*50+5,stroke:"#9caabb"}));
    }
    select.addEventListener("change",draw);draw();
  }
  function timeline(rows) {
    if(!rows.length) return message("資料不足，無法繪圖。");
    const sorted=[...rows].sort((a,b)=>a.date.localeCompare(b.date)).slice(0,30);
    const s=svg(35+sorted.length*37);
    s.appendChild(el("line",{x1:120,x2:120,y1:10,y2:sorted.length*37+10,stroke:colors[0]}));
    sorted.forEach((r,i)=>{
      const y=24+i*37;
      label(s,5,y+4,r.date);
      const dot=el("circle",{cx:120,cy:y,r:5,fill:colors[0]});
      tip(dot,r.title);s.appendChild(dot);
      label(s,140,y+4,r.title.length>70?r.title.slice(0,70)+"…":r.title);
    });
    list(sorted);
  }
  function render() {
    const c=charts[Number(select.value)];
    plot.replaceChildren(); note.textContent=c.note;
    if(c.kind==="line") lines(c.data);
    else if(c.kind==="forecast" || c.kind==="band") forecast(c.data,c.kind==="band");
    else if(c.kind==="bar") c.data.length ? bars(c.data) : message("資料不足，無法繪圖。");
    else if(c.kind==="radar") radar(c.data);
    else if(c.kind==="chain") chain(c.data);
    else if(c.kind==="compare") compare(c.data);
    else if(c.kind==="timeline") timeline(c.data);
    else c.data.length ? list(c.data) : message("資料不足，無法繪圖。");
    const series=c.kind==="line"?c.data.find(s=>s.points.length):null;
    const rows=c.kind==="chain"?c.data.nodes:c.data;
    const meta={context,limit:c.note,latest:rows.length+" 筆或系列"};
    if(series){
      Object.assign(meta,chartObservation(series.points.map(p=>({date:p.x,value:p.y}))));
      meta.latest=series.name+" · "+meta.latest;
    }else if(c.kind==="forecast"||c.kind==="band"){
      const base=rows.find(r=>r.case==="Base"&&r.months===12)||rows.find(r=>r.case==="Base");
      if(base)meta.latest=base.months+" 個月基準假設 "+base.low.toFixed(2)+" ～ "+base.high.toFixed(2);
      meta.scope="模型假設，非實際報酬";
    }else if(c.kind==="bar")meta.latest=rows.map(r=>r.title+" "+r.value).join(" · ");
    if(!rows.length||c.kind==="line"&&!series){meta.scope="資料不足，無可用圖形";meta.latest="未取得";}
    chartBrief(plot,c.title,meta);
  }
  charts.forEach((c,i)=>{
    const option=document.createElement("option"); option.value=i;
    option.textContent=(i+1)+". "+c.title; select.appendChild(option);
  });
  select.addEventListener("change",render); render();
})();
