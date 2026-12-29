"use strict";

const hybridUI=(()=>{
  const specs={
    qualityTrend:["⑬ 基本面＋技術面",["基本面","growth","value"],["技術面","ma","rsi","macd","bands","momentum"]],
    sectorMood:["⑭ 產業趨勢＋市場情緒",["產業趨勢","cycle"],["市場情緒","mood"]]
  };
  const labels={growth:"成長",value:"估值",ma:"均線",rsi:"RSI",macd:"MACD",bands:"布林",momentum:"動能",cycle:"景氣階段",mood:"情緒與熱度"};
  const forms={}, version="hybrid-v1", storage="quantpilot."+version;
  const field=id=>document.getElementById("bt-"+id);
  const selected=key=>field("fields").querySelector('[name="strategy"][value="'+key+'"]');
  function control(root,title,max){
    const label=element("label",title), node=element(max?"input":"select");
    if(max){
      node.type="number";node.min=1;node.max=max;node.required=true;
    }else setOptions(node,[["AND","AND 全部"],["OR","OR 任一"]],"AND");
    label.append(node);root.append(label);return node;
  }
  function editor(key,[title,...domains]){
    const box=element("fieldset",undefined,"mix-card"), grid=element("div",undefined,"bt-grid");
    box.append(element("legend",title),grid);
    const entry=control(grid,"跨組進場"),exit=control(grid,"跨組退出"),cap=control(grid,"配置上限 %",100);
    const weight=control(grid,domains[0][0]+"權重 %",99);
    const pair=element("div",undefined,"mix-pair"), output=element("output",undefined,"mix-preview");
    const groups=domains.map(([label,...keys])=>{
      const area=element("div"),head=element("strong"),row=element("div",undefined,"row"),ops=element("div",undefined,"bt-grid");
      area.append(head,row,ops);pair.append(area);
      const leaves=keys.map(k=>{
        const l=element("label"),b=element("input");b.type="checkbox";b.value=k;
        b.disabled=keys.length===1;l.append(b," "+labels[k]);row.append(l);return b;
      });
      const buy=control(ops,"組內進場"),sell=control(ops,"組內退出");
      return {label,head,leaves,buy,sell,ops};
    });
    const reset=button("恢復預設條件",()=>{restore();field("form").dispatchEvent(new Event("input"));},"quiet");
    reset.type="button";
    box.append(pair,output,reset);field("mix-editors").append(box);
    function restore(tree){
      entry.value=tree?.entry||"AND";exit.value=tree?.exit||"OR";
      cap.value=tree?.cap??100;weight.value=tree?.groups[0].weight??60;
      groups.forEach((g,i)=>{
        const saved=tree?.groups[i];
        g.buy.value=saved?.entry||"OR";g.sell.value=saved?.exit||"OR";
        g.leaves.forEach((b,j)=>b.checked=saved?saved.signals.includes(b.value):j===0);
      });
      update();
    }
    function read(){
      return {version,entry:entry.value,exit:exit.value,cap:+cap.value,
        groups:groups.map((g,i)=>({weight:i?100-weight.value:+weight.value,entry:g.buy.value,exit:g.sell.value,
          signals:g.leaves.filter(b=>b.checked).map(b=>b.value)}))};
    }
    function update(){
      const enabled=selected(key).checked;
      box.disabled=box.hidden=!enabled;
      const t=read();
      groups.forEach((g,i)=>{
        const part=t.groups[i];g.head.textContent=g.label+" · "+part.weight+"%";
        g.ops.hidden=part.signals.length<2;
        g.leaves[0].setCustomValidity(part.signals.length?"":"每組至少保留一個條件");
      });
      const formula=side=>t.groups.map(g=>"("+(g.signals.map(k=>labels[k]).join(" "+g[side]+" ")||"待選")+")").join(" "+t[side]+" ");
      const top=Math.min(+field("allocation").value,t.cap);
      output.textContent="進場 "+formula("entry")+"　／　退出 "+formula("exit")+"　·　兩組命中最多配置 "+btNum(top)+"%"+
        (t.entry==="OR"?"，單組命中分別為 "+t.groups.map(g=>btNum(g.weight*top/100)+"%").join("、"):"");
    }
    return {update,restore,read};
  }
  function update(){
    field("mix").hidden=!Object.keys(specs).some(k=>selected(k).checked);
    for(const form of Object.values(forms))form.update();
  }
  function read(){
    return Object.fromEntries(Object.keys(specs).filter(k=>selected(k).checked).map(k=>[k,forms[k].read()]));
  }
  function restore(config){
    for(const k of Object.keys(specs))forms[k].restore(config.hybrids?.[k]);
    update();
  }
  function init(){
    for(const [k,s] of Object.entries(specs))forms[k]=editor(k,s);
    restore({});
    const note=field("mix-note");
    const params="allocation fast slow growthFloor cheap duration moodFloor heatFloor rsiDays rsiLow rsiHigh signalDays bandDays bandWidth lookback skip threshold stop take".split(" ");
    field("mix-save").onclick=()=>{
      try{
        if(!Object.keys(read()).length)throw Error("請先勾選 ⑬ 或 ⑭");
        for(const input of [...field("mix").querySelectorAll("input"),...params.map(field)]){
          if(!input.checkValidity()){input.reportValidity();return;}
        }
        const values=Object.fromEntries(params.map(k=>[k,field(k).value]));
        localStorage.setItem(storageKey(storage),JSON.stringify({hybrids:read(),values}));
        note.textContent="已覆寫本瀏覽器的混合策略範本，未保存標的或資金。";
      }catch(e){note.textContent=e.message;}
    };
    field("mix-load").onclick=()=>{
      try{
        const draft=JSON.parse(localStorage.getItem(storageKey(storage)));
        if(!draft)throw Error("此瀏覽器尚未儲存範本");
        for(const k of Object.keys(specs))selected(k).checked=!selected(k).disabled&&!!draft.hybrids[k];
        for(const k of params)field(k).value=draft.values[k];
        restore(draft);field("form").dispatchEvent(new Event("input"));
        note.textContent="已套用混合策略與共用參數，請核對其他策略的條件。";
      }catch(e){note.textContent=e.message;}
    };
  }
  function table(board,run){
    const label={total:"總報酬 %",sharpe:"Sharpe",calmar:"Calmar"}[board.objective];
    const root=element("div");
    root.append(element("p",board.period+" · "+board.start+" 至 "+board.end+" · "+board.currency+" · "+board.funding+
      " · 入金 "+board.deposits+" 日 · 依 "+label+" 由高至低，同值並列。","muted"),
      modelTable(["名次","策略",label,"最大回撤 %","成本","成交","執行 ID","未排名原因"],
        board.rows.map(r=>[r.rank??"—",r.name,btNum(r.score),btNum(r.mdd),btNum(r.cost),r.count,(r.run||run).slice(0,8),r.reason||"—"])));
    return root;
  }
  function ranking(doc){
    const root=panel("同條件策略排名"), controls=element("div",undefined,"row bt-saved");
    const select=element("select"),note=element("p",undefined,"muted"),area=element("div");
    const choices=[...field("library").options].filter(o=>o.value&&o.value!==doc.run);
    select.setAttribute("aria-label","合併排名的另一份回測");
    setOptions(select,[["","僅顯示本次回測"],...choices.map(o=>[o.value,o.textContent])],"");
    const local=()=>area.replaceChildren(table(doc.ranking,doc.run));
    select.onchange=async()=>{
      local();note.textContent="";
      if(!select.value)return;
      select.disabled=true;note.textContent="正在核對兩份回測…";
      try{
        const groups=await request("/api/backtest",{op:"groups",runs:[doc.run,select.value]});
        area.replaceChildren(...groups.flatMap(g=>[
          element("h4","基準 "+g.benchmark+" · "+g.profile+" · "+g.start+" ～ "+g.end+" · "+g.basis.slice(0,12)),
          table(g,doc.run)]));
        note.textContent=(groups.length>1?"口徑不同，已分組，各組獨立排名。":"已合併兩份紀錄。")+"匯出仍以本次回測為準。";
      }catch(e){note.textContent=e.message+"。下方保留本次排名。";}
      finally{select.disabled=false;}
    };
    controls.append(element("strong","跨紀錄比較"),select);
    root.append(element("p","僅合併相同標的、版本、期間、幣別、入金、成本、基準及驗證口徑的結果。基準與保留集另列。","muted"),controls,note,area);
    local();return root;
  }
  return {init,update,read,restore,ranking,table};
})();
