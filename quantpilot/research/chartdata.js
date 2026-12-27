"use strict";

// One rectangular dataset per view. The chart, inspector and downloads share the same slice.
const chartData=(()=>{
  const titles=["",...btTitles,"月／年報酬熱圖","日報酬分布","情緒與股價","產業景氣與股價",
    "事件前後異常報酬","預測與實際","預測誤差變化","三情境報酬區間","蒙地卡羅扇形圖",
    "參數敏感度熱圖","樣本內外比較","投資風險雷達","多策略排名","預測模型排名"];
  const categories=["","backtest","backtest","backtest","backtest","backtest","backtest","backtest",
    "events","events","events","tracking","tracking","tracking","tracking","backtest","backtest","overview","backtest","tracking"];
  const series=(headers,rows,count,legend,more={})=>({headers,rows,count,legend,timed:true,...more});
  const matrix=(headers,rows,legend)=>({headers,rows,legend,kind:"heat"});
  const fail=message=>{throw Error(message);};
  const atDate=(list,key,format)=>{
    const result=new Map();
    for(const item of list){
      const day=item[key];
      if(!result.has(day))result.set(day,[]);
      result.get(day).push(format(item));
    }
    return day=>result.get(day)?.join("、")||"";
  };

  function ledger(id,b,r){
    const c=b.config,unit=b.benchmark.asset.currency,base=b.benchmark.equity;
    const ma=["MA"+c.fast,"MA"+c.slow],ref=b.reference?.values;
    const side=t=>(t.side==="buy"?"買":"賣")+t.qty+"股";
    const signals=atDate(r.signals,"signal",t=>side(t)+" "+t.reason);
    const fills=atDate(r.fills,"date",t=>side(t)+" @ "+t.price);
    const labels=[
      ["開","高","低","收",...ma,"成交量（股）","訊號","成交"],
      ["收盤","訊號","成交"],["策略 %","基準 %",...(ref?[b.reference.name+" %"]:[])],
      ["權益","基準","本金"],["策略回撤 %","基準回撤 %"]];
    const legends=["歷史 K 線 · 橙 "+ma[0]+"、紫 "+ma[1]+"，缺開高低僅標收盤",
      "青線收盤價 · 訊號日與成交日分列","累積報酬 % · 青線策略、橙線基準"+(ref?"、紫線 "+b.reference.name:""),
      "青線權益、橙線基準、灰線本金","回撤 % · 紅線策略、橙線基準"];
    const rows=b.bars.map((bar,i)=>{
      const d=bar.date,e=r.equity[i],other=base[i],m=r.indicators[i];
      if(id===1)return [d,bar.open,bar.high,bar.low,bar.close,m.fast,m.slow,bar.volume,signals(d),fills(d)];
      if(id===2)return [d,bar.close,signals(d),fills(d)];
      if(id===3)return [d,+e.returnPct,+other.returnPct,...(ref?[ref[i]]:[])];
      if(id===4)return [d,+e.equity,+other.equity,+e.principal];
      return [d,e.drawdown,other.drawdown];
    });
    const key=legends[id-1]+(id<3?" · ○ 訊號、藍 ▲ 模擬買進、橙 ▼ 模擬賣出":"");
    return series(["交易日",...labels[id-1]],rows,0,key,{
      kind:"ledger",draw:(lo,hi)=>btPlot(b,r,id-1,lo,hi,null,800),
      primary:id===1?4:1,limit:id===2&&!r.fills.length?"期間沒有成交，請核對訊號、資金與交易限制。":
        "歷史試算，報價以 "+unit+" 表示。縮放不重設本金、回撤高點或報酬起點。"});
  }

  function performance(id,b,r){
    if(id<=5)return ledger(id,b,r);
    if(id===6){
      const years=Object.keys(r.periods||{}).filter(k=>k.length===4).sort();
      const months=Array.from({length:12},(_,i)=>String(i+1).padStart(2,"0"));
      return matrix(["年度",...months,"全年"],years.map(y=>[y,...months.map(m=>r.periods[y+"-"+m]),r.periods[y]]),
        "時間加權報酬 % · 首末年月僅含可見交易日");
    }
    if(id===7)return series(["交易日","日報酬 %"],(r.daily||[]).map((x,i)=>[r.equity[i+1].date,x]),0,
      "時間加權日報酬 % · 左閉右開，最後一組含最大值。匯出逐日觀測。",{kind:"hist"});
    if(id===15){
      const trials=(b.experiment?.trials||[]).filter(t=>t.strategy===r.strategy&&["敏感度","訓練"].includes(t.phase));
      if(!trials.some(t=>Number.isFinite(t.total)))fail("沒有有效試驗。請開啟參數敏感度或切分驗證，並檢查候選的暖機日數。");
      const key=t=>validationUI.params(t.params),params=[...new Set(trials.map(key))];
      const rows=[...new Set(trials.map(t=>t.fold))].map(f=>{
        const subset=trials.filter(t=>t.fold===f),sample=subset[0];
        return [(f===null?"探索":f?"第 "+f+" 折":"最終訓練")+" · "+sample.start+"～"+sample.end,
          ...params.map(p=>subset.find(t=>key(t)===p)?.total)];
      });
      return matrix(["區間",...params],rows,"各候選訓練或探索報酬 % · 未納入最終保留集");
    }
    if(id===16){
      const folds=(b.experiment?.comparisons||[]).filter(t=>t.strategy===r.strategy&&t.fold);
      if(!folds.length)fail("沒有前推驗證折。請在策略回測選擇切分驗證，再執行回測。");
      return matrix(["驗證窗","樣本內 %","樣本外 %","基準差（百分點）"],folds.map(t=>{
        const f=b.experiment.plan.folds.find(x=>x.index===t.fold);
        return ["第 "+t.fold+" 折 · "+f.start+"～"+f.end,t.train?.total,t.test?.total,t.test?.excess];
      }),"逐折重設本金 · 樣本內外長度可能不同。未揭露最終保留集。");
    }
    const board=b.ranking;
    if(!board)fail("舊版回測沒有同條件排名，請重新執行多策略回測。");
    const metric={total:"總報酬 %",sharpe:"Sharpe",calmar:"Calmar"}[board.objective];
    return {kind:"rank",legend:board.period+" · "+board.funding+" · 入金 "+board.deposits+" 日 · "+
      b.bars.length+" 個交易日 · "+metric+" 高者優先，同值並列",basis:board.basis,
      headers:["策略",metric,"名次","最大回撤 %","成本 "+board.currency,"成交筆數","未排名原因"],
      rows:board.rows.map(t=>[t.name,t.score,t.rank,t.mdd,t.cost,t.count,t.reason])};
  }

  async function snapshotCandles(item,pick,read){
    const {key,stamp}=item;
    const months=pick("months","行情期間",[1,3,6,12,36,60].map(m=>[String(m),m+" 個月"]),"12");
    const pair=pick("averages","均線組合",["5/20","20/60","60/120","120/240"].map(p=>[p,p+" 日"]));
    const [fast,slow]=pair.split("/");
    const data=await read("/api/series/"+key+"/"+stamp+"?months="+months+"&basis=adjusted");
    if(!data.rows.length)fail("沒有通過資料檢核的行情。請前往研究總覽檢查或補取歷史行情。");
    const bars=data.rows.map(([date,open,high,low,close])=>({date,open,high,low,close}));
    const indicators=data.technical.map(t=>({fast:t.ma[fast],slow:t.ma[slow]}));
    const rows=data.rows.map((row,i)=>[...row,indicators[i].fast,indicators[i].slow,data.technical[i].rsi,data.technical[i].histogram]);
    return {source:data.source||"研究快照日線",version:stamp,asof:bars[0].date+" ～ "+data.end,
      scope:"歷史實際 · 還原行情 "+(key.startsWith("TW-")?"TWD":"USD")+" · 無模擬交易或成本",
      ...series(["交易日","開","高","低","收","成交量（股）","MA"+fast,"MA"+slow,"RSI 14","MACD 柱"],
        rows,0,"橙線 MA"+fast+" · 紫線 MA"+slow+" · 缺開高低僅標收盤",{
          kind:"ledger",primary:4,limit:"均線與指標需連續交易日暖機。還原價不等同當日成交價。"+
            (data.partial?"資料未涵蓋完整期間。":""),
          draw:(lo,hi)=>btPlot({bars,config:{key}},{indicators,signals:[],fills:[]},0,lo,hi,null,800)})};
  }

  async function backtest(id,item,pick,read,context){
    const runs=(await read("/api/backtest",{op:"list"})).filter(t=>t.key===item.key&&t.stamp===item.stamp)
      .sort((a,b)=>b.created.localeCompare(a.created));
    const preferred=context.run||runs.find(t=>context.version&&t.version===context.version)?.run;
    if(context.version&&!preferred)fail("此凍結版本沒有已保存的回測，請先執行或切換版本。");
    if(preferred&&!runs.some(t=>t.run===preferred))fail("指定回測不屬於目前標的或快照。");
    if(!runs.length&&id!==1)fail("這份研究快照還沒有保存的回測。請先在策略回測執行一次，選兩種以上策略即可比較。");
    const choices=runs.map(t=>[t.run,(t.title||"自動保存")+" · "+new Date(t.created).toLocaleString("zh-TW")+" · "+t.run.slice(0,8)]);
    if(id===1)choices.push(["","研究快照 · 還原行情"]);
    const run=pick("run",id===1?"行情來源":"回測紀錄",choices,preferred);
    if(!run)return snapshotCandles(item,pick,read);
    const b=await read("/api/backtest",{op:"open",run}),c=b.config;
    if(c.key!==item.key||b.run!==run||b.sources[0].stamp!==item.stamp||(context.version&&context.version!==c.version))fail("紀錄與所選標的不符，請重新整理。");
    const strategy=id===18?null:pick("strategy","策略",b.results.map(t=>[t.strategy,t.name]));
    const r=id===18?null:b.results.find(t=>t.strategy===strategy);
    const source=b.sources.map(s=>s.key+" "+s.source).join("、");
    return {source,warning:b.sources.flatMap(s=>s.warnings||[]).join("。"),asof:c.start+" ～ "+b.periodEnd,run,version:c.version,
      scope:"歷史回測 · "+(r?r.name+" · ":"")+"基準 "+b.benchmark.name+" · "+b.benchmark.asset.currency+
        " · 手續費／稅／滑價 "+[c.fee,c.tax,c.slip].join("/")+" 基點，最低費 "+c.minimum,
      ...performance(id,b,r)};
  }

  async function events(id,{key,stamp},pick,read,context){
    const kind=id===10?pick("kind","事件類別",[["sentiment","市場情緒"],["industry","產業指標"],["source","官方與傳聞"]]):"sentiment";
    const mood=id===10&&kind==="sentiment";
    const threshold=mood?+pick("threshold","情緒指數超過",[20,40,60].map(v=>[String(v),"±"+v])):20;
    const heat=mood?+pick("heat","熱度至少增加",[0,50,100,200].map(v=>[String(v),v?v+"%":"不限熱度"])):0;
    const proxies=(context.proxies||[]).filter(p=>p.key!==key&&p.key.slice(0,2)===key.slice(0,2));
    const selected=id===10?pick("proxy","報酬控制",[["","僅大盤"],...proxies.map(p=>[p.key,"大盤＋"+p.key])]):"";
    const proxy=proxies.find(p=>p.key===selected)||null;
    if(selected&&!proxy)fail("指定產業代理無法使用，請重新選擇報酬控制。");
    const doc=await read("/api/events",{op:"view",key,stamp,kind,threshold,heat,proxy});
    const meta={source:doc.market+" · "+stamp,version:doc.studyVersion,asof:doc.end,scope:"歷史觀測 · 未扣成本"};
    if(id!==10)return {...meta,...comparison(id,doc)};
    const width=pick("window","前後交易日",doc.windows.map(w=>[String(w.width),"± "+w.width]));
    const w=doc.windows.find(t=>t.width===+width),list=w.rows.filter(t=>t.daily?.length);
    if(!list.length)fail("沒有可估計的事件窗。請縮短視窗、切換類別或補齊價格與至少 60 筆配對控制資料。"+(w.rows[0]?.controlGap||""));
    const options=list.map((t,i)=>[eventKey(list,i),t.session+" · "+t.group+" · "+t.title]);
    const selectedEvent=pick("event","事件",options);
    const t=list[options.findIndex(([id])=>id===selectedEvent)];
    if(!t)fail("找不到指定事件，請從目前可估計的事件中重新選擇。");
    meta.event={kind,threshold,heat,proxy,width:w.width,session:t.session,title:t.title,
      id:t.eventId,estimation:t.estimation,overlap:t.overlap,filings:t.filings,control:doc.control,
      ar0:t.ar0,windowCAR:t.windowCAR,postCAR:t.car,testLimit:w.summary.testLimit};
    meta.scope+=" · "+t.session+" 前後 "+width+" 日 · "+doc.controls+
      (proxy?" · 代理 "+proxy.key+" "+proxy.stamp:"")+(mood?" · 情緒超過 ±"+threshold+"、熱度門檻 "+heat+"%":"");
    return {...meta,...abnormal(doc,w,t)};
  }

  function eventKey(list,i){
    return list[i].eventId;
  }

  function abnormal(doc,w,t){
    const [start,end,n]=t.estimation;
    const limit=[t.group,t.title,doc.control.label,doc.control.note,
      "估計期 "+start+" ～ "+end+"（"+n+" 筆）",t.overlap?"重疊，排除於統計":"未重疊",
      "同期財報 "+t.filings.length+" 件",w.summary.testLimit,"無法推定因果。"].join(" · ");
    return series(doc.pathHeaders,t.path,2,
      "青線每日 AR · 橙線全窗 CAR 自 "+t.start+" 累計 · 事件後 CAR 自第 +1 日累計 · 反應日 "+t.session,
      {marker:w.width,mark:"事件日",limit});
  }

  function comparison(id,doc,trace=doc.trace){
    const cycle=id===9,k=cycle?"cycle":"rolling",rows=trace.filter(t=>t.price>0);
    if(!rows.some(t=>Number.isFinite(t[k])))fail(cycle?"請補充連續三季且有發布日的產業營收年增率。":"近七個交易日內需至少五筆可分類新聞，請核對樣本涵蓋。");
    const label=cycle?"產業營收年增率 %":"七日情緒指數";
    return series(["交易日","股價變化 %",label,"收盤 "+doc.currency,...(cycle?["階段"]:["發布日取樣","未分類筆數"])],
      rows.map(t=>[t.date,null,t[k],t.price,...(cycle?[t.stage]:[t.newsState,t.unclassified])]),2,"上圖為區間起點以來漲跌 % · 下圖為"+label,
      {rebase:true,limit:"共用交易日，兩列各自標示量尺，只比較變化時點。缺值不補零，不推論因果。"+(cycle?"":"情緒指數介於 −100 與 100。")});
  }

  function slice(data,lo=0,hi=data.rows.length-1){
    const rows=data.rows.slice(lo,hi+1);
    if(data.rebase)for(let i=0;i<rows.length;i++){
      rows[i]=[...rows[i]];rows[i][1]=100*(rows[i][3]/rows[0][3]-1);
    }
    const count=rows.length+(data.id===19?" 種模型":data.id===18?" 種策略":" 筆");
    const d={...data,rows,range:(data.timed?rows[0][0]+" ～ "+rows.at(-1)[0]+" · ":"")+count};
    if(data.marker!=null)d.marker=data.marker>=lo&&data.marker<=hi?data.marker-lo:-1;
    if(d.rebase&&!rows.some(r=>Number.isFinite(r[2])))d.warning="選取區間沒有可比指標，請擴大範圍。";
    if(d.kind==="rank"&&!rows.some(r=>r[2]!=null))d.warning=[d.warning,"目前無可排名項目，請查看未排名原因。"].filter(Boolean).join(" ");
    return d;
  }

  function forecastRanks(doc,pick){
    const v=doc.view,c=v.comparison;
    if(!c||!doc.rankings)fail("請選擇交易日試算，月期封存沒有共同測試排名。");
    const metrics={mae:"MAE 百分點",rmse:"RMSE 百分點",direction:"方向命中率 %"};
    const k=pick("metric","排名指標",Object.entries(metrics));
    const rows=doc.rankings[k],dates=c.testOrigins;
    return {kind:"rank",origins:dates,legend:"共同獨立測試 "+dates.length+" 筆／門檻 "+c.minimum+
        (dates.length?" · 起算日 "+dates[0]+" ～ "+dates.at(-1):"")+" · "+metrics[k]+(k==="direction"?" 高":" 低")+"者優先，同值並列",
      headers:["模型",metrics[k],"名次","共同測試筆數","版本","未排名原因"],
      rows:rows.map(t=>[t.method,t.score,t.rank,t.n,t.version,t.reason]),
      limit:"同標的、期限、口徑與版本。各模型均已離開校準期的共同起算日才納入。未達門檻只列觀測值。方向分漲、跌、平。"};
  }

  async function tracking(id,{key,stamp},pick,read,context){
    const list=await read("/api/tracking",{op:"list",key});
    const run=pick("study","預測資料",[["","最新快照重播"],...list.studies.filter(s=>s.stamp===stamp).map(s=>[s.run,s.term+" · "+s.run.slice(0,8)])]);
    if((run&&!list.studies.some(s=>s.run===run&&s.stamp===stamp))||(context.study&&run!==context.study))fail("指定的封存試算不屬於此快照，請重新選擇預測資料。");
    let doc;
    if(run)doc=await read("/api/tracking",{op:"open",key,run});
    else{
      const [unit,length]=pick("term","預測期限",[
        ...[5,20,60,120,250].map(n=>["sessions-"+n,n+" 個交易日"]),
        ...[1,3,6,12,36].map(n=>["months-"+n,n+" 個月"])
      ]).split("-");
      const extra=unit==="sessions"?pick("extra","延伸模型",[["none","僅核心模型"],["forest","Random Forest"],["xgb","XGBoost"],["lstm","LSTM"]]):"none";
      const basis=pick("basis","報酬口徑",[["adjusted","還原含息"],["close","收盤價格"]]);
      doc=await read("/api/tracking",{op:"preview",key,stamp,length:+length,basis,unit,extra});
    }
    const v=doc.view, future=id===13||id===14;
    if(v.key!==key||v.stamp!==stamp)fail("預測標的或版本不符，請改選同版試算。");
    const meta={asof:v.start+" ～ "+v.origin,version:v.fingerprint,run,source:v.source+" · "+v.stamp,
      scope:(future?"未來情境 · 基期 "+v.origin+" → "+(v.target||"日曆未涵蓋"):"歷史重播 · 非正式結算")+
      " · "+v.length+(v.unit==="sessions"?" 交易日":" 個月")+" · "+(v.basis==="adjusted"?"還原含息":"收盤價格")+" · 未扣成本",
      warning:v.blocked?"正式登記限制 · "+v.blocked:""};
    meta.forecast={term:v.unit+"-"+v.length,basis:v.basis,extra:v.recipe?.extra||"none"};
    if(id===19)return {...meta,...forecastRanks(doc,pick)};
    if(id===13){
      if(!v.bands.length)fail("至少需要 "+v.minimum+" 筆訓練樣本，請補齊行情或縮短期限。");
      return {...meta,kind:"bands",headers:["情境","下限 %","上限 %","等值下限 "+v.currency,"等值上限 "+v.currency],
        rows:v.bands.map(t=>[t.label,t.low,t.high,t.lowPrice,t.highPrice]),
        legend:"歷史分位 P10／35／65／90 · "+v.train+" 筆 · 未分配情境機率"};
    }
    if(id===14){
      const f=v.fan;
      if(f.reason)fail(f.reason);
      return {...meta,...series(["交易日","P05 %","P25 %","P50 %","P75 %","P95 %"],
        f.points.map(t=>["第 "+t.day+" 日",...t.values]),5,"淺色 P05～95、深色 P25～75、實線 P50 · 報酬 % · "+
          f.paths+" 條路徑 · 區塊 "+f.block+" 日 · 種子 "+f.seed,
        {kind:"fan",primary:3,marker:0,mark:"基期",limit:f.start+" 至 "+f.end+" 歷史重抽，分位帶未經機率校準。"})};
    }
    const model=pick("model","預測模型",v.models.map(m=>[m.model,m.method+" · "+m.points.length+" 筆"]),"median");
    meta.forecast.model=model;
    const m=v.models.find(m=>m.model===model),tests=new Set(v.comparison?.testOrigins);
    const common=v.comparison&&pick("sample","重播範圍",[["all","完整歷史"],["test","僅共同獨立測試"]])==="test";
    const points=m.points.filter(t=>!common||tests.has(t.origin));
    if(!points.length)fail(m.failure||"沒有符合條件的重播，請切換模型、縮短期限或改選完整歷史。");
    const error=id===12;
    const rows=points.map(t=>[t.maturity,...(error?[t.error]:[t.center,t.actual]),t.origin,
      v.comparison?(tests.has(t.origin)?"共同獨立測試":"其他重播"):"月期重播"]);
    const marker=points.findIndex(t=>tests.has(t.origin));
    return {...meta,...series(["到期日",...(error?["誤差（百分點）"]:["預測 %","實際 %"]),"起算日","樣本"],
      rows,error?1:2,m.method+" · "+m.version+" · "+(error?"預測減實際（百分點）":"紫色虛線預測、青線實際報酬 %"),
      {kind:"forecast",marker,mark:"首筆共同測試",limit:"逐期樣本外預測。共同測試日期逐筆標示，缺日不插補，正式預測請至預測追蹤核對。"})};
  }

  async function risk(id,{key,stamp},pick,read){
    const q=await read("/api/quant/"+key+"/"+stamp),data=q.indicators||[],scores=riskScale(data);
    if(!scores.some(Number.isFinite))fail("缺少可觀察的風險指標，請先更新行情與財報。");
    return {kind:"radar",source:"研究快照 · "+stamp+" · 各軸來源見明細",asof:q.origin||formatStamp(stamp),
      scope:"歷史觀測 · 未換算交易成本",legend:"風險幅度 0～100 · 缺值留空，不計總分",
      limit:"滿刻度依序為波動 60%、日成交額 100 萬以下、PE 60 或 PB 10、負債及持股各 100%、利率變動 100 基點、匯率變動 10%、政策占比 100%。",
      headers:["風險","相對刻度","指標","原值","單位","日期","狀態","說明","來源","連結"],
      rows:data.map((r,i)=>[r.kind,scores[i],r.label,r.value,r.unit,r.date,r.status,r.note,r.ref?.source,r.ref?.url])};
  }

  async function get(id,item,pick,read,context={}){
    const source={backtest,events,tracking,overview:risk}[categories[id]];
    const data=await source(id,item,pick,read,context);
    if(!data.rows.length)fail("這份紀錄沒有可呈現的資料，請更新或改選紀錄。");
    return {...data,title:titles[id],id,key:item.key};
  }
  return {get,titles,categories,slice,comparison,abnormal,eventKey};
})();
