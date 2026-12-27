"use strict";

const gapRepair=(()=>{
  const note=(text,cls="muted")=>element("p",text,cls);
  function action(text,handler,cls="secondary"){
    const node=element("button",text,cls);
    node.type="button";node.onclick=handler;
    return node;
  }
  function download(doc){
    const file=new Blob([JSON.stringify(doc,null,2)],{type:"application/json"});
    transferDesk.save(file,doc.key+"-"+doc.start+"-"+doc.end+"-repair.json");
  }
  function options(result,id,index){
    const plan=result.repair, box=element("section",undefined,"repair-panel");
    const row=element("div",undefined,"row"), input=element("input"), error=note("","quality-block");
    input.type="file";input.accept=".json,application/json";input.multiple=true;
    input.setAttribute("aria-label",result.key+" 指定日線補件 JSON");
    error.setAttribute("role","alert");
    const scope=plan.ranges.map(([a,b])=>a===b?a:a+" 至 "+b);
    const list=element("details");
    list.append(element("summary","待核對 "+plan.days.length+" 個開市日 · "+scope.length+" 段"+(result.customStrategy?"（含策略暖機期）":"")),
      note(scope.join("、")));
    if(scope.length<=3)list.open=true;
    const start=async online=>{
      error.textContent="";
      const files=[...input.files];
      if(files.length>20||files.some(f=>f.size>8*1024**2)||files.reduce((s,f)=>s+f.size,0)>16*1024**2){
        error.textContent="每批最多 20 份 JSON，每檔上限 8 MiB，合計上限 16 MiB。";return;
      }
      if(online&&!confirm(result.key+" 將透過 Yahoo Finance 取得本機仍缺少的日線及相鄰核對日。最多 "+
          Math.min(scope.length,plan.limit)+" 個區間，檔案內容不會送出。確認本次連網？"))return;
      for(const b of row.querySelectorAll("button"))b.disabled=true;
      try{
        const docs=[];
        for(const f of files)docs.push({name:f.name,content:await f.text()});
        await taskCenter.repair({id,index,files:docs,fingerprint:plan.fingerprint,public:online,confirmPublic:online});
        $("task-center").scrollIntoView({block:"start"});
      }catch(e){error.textContent=e.message;}
      finally{for(const b of row.querySelectorAll("button"))b.disabled=false;}
    };
    row.append(action("一鍵補足資料",()=>start(false),"repair-local"),input,
      action("下載缺口範本",async()=>{
        try{download(await request("/api/data-tasks",{op:"template",id,index}));}
        catch(e){error.textContent=e.message;}
      },"secondary repair-template"),action("另行連網補取",()=>start(true)));
    box.append(element("h3","補足日線 · "+plan.currency),list,
      note("預設只查本機快照與指定檔案。通過重驗後另存回測版本，原始研究不變。"),row,error,
      note("可指定區間交換 JSON 或填妥的缺口範本。請提供開高低收、還原價、成交量、來源連結與含時區的取得時間。公司行動 actions 只有確認無事件才填 []。"));
    return box;
  }
  let pending=null;
  function take(version){
    const cfg=pending&&pending.version===version?pending.config:null;
    pending=null;
    return cfg;
  }
  function result(doc){
    const card=element("article",undefined,"card repair-result");
    const line=element("div",undefined,"row");
    card.append(element("h2",doc.key+"　補足與重驗結果"),
      element("strong","缺漏 "+doc.before+" 日 → "+doc.remaining.length+" 日　新增 "+doc.added.length+
        " 日　連續樣本 "+doc.beforeSample.count+" → "+doc.sample.count+" 日"),
      note("公開來源請求 "+doc.publicCalls+" 次。原始研究、正式預測與已結算紀錄維持原樣。"));
    if(doc.version){
      const link=element("a","以補後版本開啟策略回測","button repair-open");
      link.href=researchContext.href("backtest",{key:doc.key,stamp:doc.stamp,version:doc.version});
      link.onclick=()=>{pending={version:doc.version,config:doc.config};};
      card.append(note("凍結版本 "+doc.version,"quality-state"));
      line.append(link);
    }else card.append(note("本次沒有另存新版本。請核對未補原因再重試。","quality-warn"));
    if(doc.template)line.append(action("下載剩餘缺口範本",()=>download(doc.template),"secondary repair-template"));
    line.append(action("返回原健檢",()=>taskCenter.open(doc.parent),"secondary repair-return"));
    card.append(line);
    if(doc.warnings.length)card.append(note(doc.warnings.join("。"),"quality-warn"));
    if(doc.remaining.length)card.append(element("h3","未補原因"),
      modelTable(["開市日","狀態","原因"],doc.remaining.map(day=>[day,doc.conflicts[day]?"衝突":"缺漏",doc.reasons[day]])));
    card.append(element("h3",doc.configured?"原策略設定預檢":"預設策略行情門檻"),
      note(doc.configured?"逐項檢查原期間與策略條件，不執行回測。":"僅檢查交易日行情及暖機需求，實際執行仍須核對資金、成本與公司行動。"),
      modelTable(["策略","補足前","補足後"],doc.strategies.map(s=>[s.strategy,s.before||"通過",
        s.reason||(s.before?"已解鎖":"通過")])));
    if(doc.added.length)card.append(element("h3","新增日線來源"),
      modelTable(["日期","出處","來源","原始連結","取得時間"],doc.added.map(d=>{
        const e=doc.evidence[d];return [d,e.origin,e.source,e.url,e.obtained];
      })));
    return card;
  }
  return {options,result,take};
})();
