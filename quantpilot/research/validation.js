"use strict";

const validationUI=(()=>{
  const names=["factorFloor","growthFloor","cheap","duration","moodFloor","heatFloor","rsiDays","rsiLow","rsiHigh","signalDays","bandDays","bandWidth","lookback","skip","threshold","stop","take","stress","riskFree","mar","train","window","folds","reserve","horizon","gap"];
  const namesZH={factorFloor:"多因子門檻",growthFloor:"最低年增 %",cheap:"進場分位",duration:"持有日",moodFloor:"情緒門檻",allocation:"配置 %",day:"投入日",fast:"短均線",rsiDays:"RSI 天數",signalDays:"訊號線",bandWidth:"通道倍數",
    lookback:"動能回看",slip:"滑價",fee:"費率",minimum:"最低費",stop:"停損 %",take:"停利 %",takeFirst:"雙觸先停利"};
  const field=k=>document.getElementById("bt-"+k);
  const pct=v=>v==null?"—":btNum(v)+"%";
  const params=p=>Object.entries(p).map(([k,v])=>(namesZH[k]||k)+" "+(v===true?"是":btNum(v))).join("、");
  const label={total:"總報酬 %",sharpe:"Sharpe",calmar:"Calmar"};
  function update(){
    const mode=field("mode").value, simple=mode==="explore", single=mode==="split";
    field("windows").hidden=simple;
    for(const input of field("windows").querySelectorAll("input"))input.disabled=simple;
    field("folds").disabled=single||simple;
    const n=k=>Number(field(k).value);
    const ai=document.querySelector('[name="strategy"][value="factorAI"]').checked;
    field("factor").hidden=!ai;
    field("factorFloor").disabled=!ai;
    const required=n("train")+n("window")*(single?1:n("folds"))+n("reserve")+n("gap")+Math.max(ai?5:1,n("horizon"));
    field("split-note").textContent=simple?"使用完整區間探索。若要保留未見資料，請在首次執行前選擇切分方式。":
      "至少 "+required+" 個交易日，另需指標暖機。只依各折訓練期選參，先移除標籤跨界資料。最後 "+n("reserve")+" 日須另行確認才會揭露。";
  }
  function restore(c){
    for(const k of names)field(k).value=c[k]??field(k).defaultValue;
    field("mode").value=c.mode||"explore";field("objective").value=c.objective||"total";
    field("sensitivity").checked=!!c.sensitivity;
    update();
  }
  function read(c){
    for(const k of names)c[k]=Number(field(k).disabled?field(k).defaultValue:field(k).value);
    if(!c.strategies.includes("factorAI"))delete c.factorFloor;
    c.mode=field("mode").value;c.objective=field("objective").disabled?"total":field("objective").value;c.sensitivity=field("sensitivity").checked;
  }
  function marketLegend(key){
    return key.startsWith("TW-")?"台股紅漲、綠跌":"美股綠漲、紅跌";
  }
  function direction(key,v){
    if(!v)return "neutral";
    return (v>0)===key.startsWith("TW-")?"red":"green";
  }
  function marketColor(key,v){
    return {red:"#d45656",green:"#159a91",neutral:"#8190a2"}[direction(key,v)];
  }
  const signed=v=>(v>0?"+":"")+btNum(v);
  function heat(headers,rows,key){
    const table=modelTable(headers,rows.map(r=>[r[0],...r.slice(1).map(signed)]));
    const max=Math.max(.001,...rows.flatMap(r=>r.slice(1).map(v=>Math.abs(v||0))));
    table.querySelectorAll("tr").forEach((tr,i)=>{
      if(!i)return;
      tr.dataset.row=i-1;
      [...tr.cells].slice(1).forEach((cell,j)=>{
        const v=rows[i-1][j+1];
        if(!Number.isFinite(v)||!v)return;
        cell.style.backgroundColor="rgba("+(direction(key,v)==="red"?"214,77,64":"21,164,139")+","+(0.06+.34*Math.abs(v)/max)+")";
        cell.title=rows[i-1][0]+" · "+headers[j+1]+" · "+(v>0?"+":"")+v.toFixed(4)+(headers[j+1].includes("百分點")?" 百分點":"%");
      });
    });
    return table;
  }
  function bars(data,key){
    const box=element("div",undefined,"bt-histogram");
    const min=Math.min(...data), span=Math.max(...data)-min;
    const n=span?10:1, step=span/n, counts=Array(n).fill(0);
    const bins=data.map(v=>span?Math.min(n-1,Math.floor((v-min)/step)):0);
    bins.forEach(i=>counts[i]++);
    box.bins=bins;
    counts.forEach((count,i)=>{
      const line=element("div",undefined,"bt-bin"), bar=element("span");
      const a=min+step*i,b=min+step*(i+1);
      const range=signed(a)+(span?" ～ "+signed(b):"")+"%";
      const sign=a>=0?b:b<=0?a:0;
      const color=marketColor(key,sign);
      if(count)line.dataset.row=bins.indexOf(i);
      bar.style.cssText="display:inline-block;min-height:12px;background:"+color+";width:"+100*count/Math.max(...counts)+"%";
      const track=element("div");track.append(bar);
      line.append(element("small",range),track,element("strong",count+" 日"));line.title=range+" · "+count+" 日";
      box.append(line);
    });
    return box;
  }
  function render(doc,r,print=false){
    const root=element("div",undefined,"validation-results");
    if(!r.metrics)return root;
    const exp=doc.experiment, plan=exp?.plan, cfg=doc.config;
    const table=(title,headers,rows)=>{root.append(element("h3",title),modelTable(headers,rows));};
    const chart=(title,content,scope)=>{
      const block=element("details");block.open=print||!!plan;
      block.append(element("summary",title),element("p",cfg.start+" ～ "+doc.periodEnd+" · "+r.name+" · "+scope,"muted"),content);
      const src=doc.sources[0];
      chartBrief(block,title,{scope,asof:doc.periodEnd,source:src.key+" · "+src.source+" · "+doc.run,
        limit:"單一標的歷史試算，含成本。標的選擇可能有偏差，未涵蓋未來風險。"});
      root.append(block);
    };
    const formatted=m=>m.value==null?m.reason:btNum(m.value)+" "+m.unit;
    const m=element("details");m.open=print;
    m.append(element("summary","19 項績效 · "+r.name),
      element("p","年化採 252 個交易日，CAGR 與 XIRR 採實際日數／365。無風險利率 "+cfg.riskFree+"%，最低要求報酬 "+cfg.mar+"%。只按完整平倉計算勝負。","muted"),
      modelTable(["指標",r.name,doc.benchmark.name],r.metrics.map((v,i)=>[v.label,formatted(v),formatted(doc.benchmark.metrics[i])])));
    root.append(m);
    const years=Object.keys(r.periods).filter(d=>d.length===4).sort();
    const months=Array.from({length:12},(_,i)=>String(i+1).padStart(2,"0"));
    chart("月／年報酬熱圖",heat(["年度",...months,"全年"],years.map(y=>[y,...months.map(v=>r.periods[y+"-"+v]),r.periods[y]]),cfg.key),
      "時間加權報酬 % · "+marketLegend(cfg.key)+"。首末年月僅計可見期間。");
    chart("日報酬分布",bars(r.daily,cfg.key),"日報酬率 % 與交易日數 · "+marketLegend(cfg.key)+"，跨零灰色 · 左閉右開，最右端包含最大值。");
    if(!exp){
      root.append(element("p","如需參數敏感度與樣本內外比較，請在上方開啟成本壓力或切分驗證。","muted"));return root;
    }
    const trials=exp.trials.filter(t=>t.strategy===r.strategy);
    const groups=trials.filter(t=>["敏感度","訓練"].includes(t.phase));
    const labels=[...new Set(groups.map(t=>params(t.params)))];
    const rows=[...new Set(groups.map(t=>t.fold))].map(k=>[k===null?"探索":k?"第 "+k+" 折":"最終訓練",
      ...labels.map(p=>groups.find(t=>t.fold===k&&params(t.params)===p)?.total)]);
    chart("參數敏感度熱圖",heat(["區間",...labels],rows,cfg.key),marketLegend(cfg.key)+" · 各候選的訓練或探索報酬 %。選參主指標為 "+label[exp.objective]+"，缺值見試驗紀錄。");
    if(!plan)root.append(element("p","已開啟探索敏感度。若要比較樣本內外，請改選切分驗證並保留新的未見期間。","muted"));
    const stress=trials.filter(t=>t.fold===null&&t.phase!=="敏感度");
    table("成本與出場壓力測試",["情境","條件","報酬","回撤","總成本","雙觸次數"],
      [["原設定","目前選定",pct(r.summary.returnPct),pct(r.maxDrawdown),btNum(r.summary.costs),r.signals.filter(s=>s.ambiguous).length],
      ...stress.map(t=>[t.phase,params(t.params),t.error||pct(t.total),pct(t.drawdown),btNum(t.cost),t.ambiguous])]);
    if(plan){
      const shocks=trials.filter(t=>t.fold && !["驗證","訓練"].includes(t.phase));
      const detail=element("details");detail.open=print;
      detail.append(element("summary","各折樣本外壓力測試"),
        modelTable(["折","情境","參數","報酬","回撤","總成本","雙觸次數"],
          shocks.map(t=>[t.fold,t.phase,params(t.params),t.error||pct(t.total),pct(t.drawdown),btNum(t.cost),t.ambiguous])));
      root.append(detail);
      const compare=exp.comparisons.filter(c=>c.strategy===r.strategy&&c.fold);
      const tests=exp.tests.find(t=>t.strategy===r.strategy);
      const plot=heat(["折次","樣本內","樣本外","樣本外基準差"],compare.map(c=>["第 "+c.fold+" 折",c.train?.total,c.test?.total,c.test?.excess]),cfg.key);
      chart("樣本內外比較",plot,marketLegend(cfg.key)+" · 每折獨立重置本金。報酬單位 %，基準差為百分點。期間長度可能不同。");
      root.append(element("p",tests.wins+"／"+tests.folds+" 個非平手驗證窗優於基準 · "+
        exp.candidateCount+" 組候選 · 單尾符號檢定經 Bonferroni 校正 p 值 "+
        (tests.adjusted==null?"樣本不足":tests.adjusted.toPrecision(3))+"。折間可能相依，僅供探索。","muted"));
      const folds=element("details");folds.open=print;
      folds.append(element("summary","逐折時點核對與選參"),
        element("p","只用過去資料。先保留驗證前間隔，再移除訓練標籤跨界樣本。純前推不取後段訓練資料。","muted"),
        modelTable(["折","訓練起迄","有效日","清除","間隔","後段隔離","最晚可用","最晚標籤","驗證／保留","選定參數","基準行情"],
        [...plan.folds,plan.final].map(f=>{
          const t=compare.find(c=>c.fold===f.index), p=f.index?t?.train?.params:exp.winners[r.strategy];
          return [f.index||"最終",f.trainStart+" ～ "+f.trainEnd,f.size,f.purged,f.gap,f.embargo,
            f.maxAvailable,f.maxLabel,f.start+" ～ "+f.end,p?params(p):"無有效候選",t?.test?.regime];
        })));
      root.append(folds);
    }
    const all=element("details");all.open=print;
    all.append(element("summary","試驗紀錄 · "+trials.length+" 筆"),
      modelTable(["階段","折","參數","狀態","主指標","報酬","回撤","成交","說明"],
      trials.map(t=>[t.phase,t.fold===0?"最終":t.fold,params(t.params),t.status,btNum(t.objective),pct(t.total),pct(t.drawdown),t.fills,t.error])));
    root.append(all);
    return root;
  }
  function holdout(doc,reopen){
    const exp=doc.experiment, root=element("div",undefined,"bt-validation");
    if(!exp?.plan)return element("p","不列獨立績效 · "+(doc.validationEligibility?.reason||"未提供獨立保留集"),"muted");
    const f=exp.plan.final, out=exp.released;
    root.append(element("h3","最終保留集 · "+f.start+" ～ "+f.end),
      element("p","只用各策略最後訓練窗選定的參數。首次揭露會登記使用期間，之後僅可驗證相同結果。開啟次數含一致性核對。","muted"));
    root.append(element("p",(exp.independentEligible?"可列獨立績效":"不列獨立績效")+" · "+exp.validationStatus+
      "。資格依本機回測紀錄判定，無法排除外部曾查看的資料。",exp.independentEligible?"muted":"quality-warn"));
    if(exp.blocked){root.append(element("p","此期間已使用或早於其他已揭露期間。請重開原紀錄核對或改用後續未見區間。","quality-warn"));return root;}
    if(exp.previouslyExplored)root.append(element("p","此期間曾用於本機探索或其他實驗的開發資料，結果無法視為獨立驗證。","quality-warn"));
    if(!Object.keys(exp.winners).length){root.append(element("p","無可用的訓練候選，未揭露保留集。"));return root;}
    if(out){
      root.append(element("p",(out.previouslyExplored?"期間曾用於探索，不能視為獨立證據。":"本機紀錄未發現先前探索重疊。")+" · 已使用 "+exp.accesses+" 次 · "+out.created),
        modelTable([exp.independentEligible?"獨立驗證":"已揭露試算","選定參數","報酬","回撤","基準差（百分點）","成交"],
          doc.results.map(r=>{const x=out.results[r.strategy];return [r.name,x?params(x.params):"未評估",x?.error||pct(x?.total),pct(x?.drawdown),btNum(x?.excess),x?.fills];})));
    }
    if(!reopen)return root;
    const msg=element("p");msg.setAttribute("role","status");
    const action=button(out?"核對首次結果":"確認揭露最終保留集",async()=>{
      if(!window.confirm(out?"以原凍結資料及原參數核對首次結果？":"揭露 "+f.start+" 至 "+f.end+" 的最終結果？此期間會被記為已使用，後續調參需另選新的未見期間。"))return;
      action.disabled=true;
      try{
        await request("/api/backtest",{op:"reveal",confirm:true,run:doc.run});
        await reopen(doc.run);
      }catch(e){msg.textContent=e.message;action.disabled=false;}
    });
    action.id="bt-release";root.append(action,msg);return root;
  }
  return {read,restore,update,render,holdout,heat,bars,params,marketLegend,direction,marketColor};
})();
