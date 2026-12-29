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
  function audit(root,inputs,before){
    if(!inputs)return;
    const report=inputs.facts;
    const change=(a,b)=>a==null?String(b):a+" → "+b;
    const box=element("div",undefined,"dh-stats input-audit");
    function stat(title,count,caption){
      const cell=element("div");
      cell.append(element("small",title),element("strong",count),element("small",caption));
      box.append(cell);
    }
    if(inputs.templates.prices)stat("待核對成交量",change(before?.volume.length,inputs.volume.length)+" 日",
      inputs.volume.slice(0,3).join("、")||"區間內沒有缺量紀錄");
    if(inputs.templates.actions)stat("股息缺入帳日",change(before?.payments.length,inputs.payments.length)+" 日",
      inputs.payments.length?"未核實僅列應收，不能再投入":"區間內沒有待補入帳日");
    if(report){
      stat("全快照財務事實",change(before?.facts?.total,report.total)+" 筆","行情基準 "+report.cutoff);
      stat("基準日採用",change(before?.facts?.used,report.used)+" 筆","其中具可得時間 "+report.replay+" 筆");
    }
    root.append(box);
    if(report){
      const details=element("details",undefined,"input-facts");
      const counts=Object.entries(report.counts);
      details.append(element("summary","財務事實逐類對帳 · "+counts.reduce((n,[,v])=>n+v,0)+" ／ "+report.total),
        note("對帳涵蓋整份原始財報及已套用修訂。下載時間不替代發布時間。歷史訊號另查可用時間及策略門檻。"),
        modelTable(["分類","筆數"],counts),modelTable(["來源","分類","筆數"],report.groups));
      root.append(details);
    }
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
    box.append(element("h3","本機補件與資料核對 · "+plan.currency));
    audit(box,result.inputs);
    const templates=element("div",undefined,"row");
    for(const [kind,rows] of Object.entries(result.inputs?.templates||{})){
      if(rows.length)templates.append(importDesk.gapButton(result,{kind},rows));
    }
    if(templates.childElementCount)box.append(templates,
      note("待填 CSV 已帶入快照欄位。請核對原件，補齊證據後從「標準資料匯入」試匯、另存，再回此重驗。"));
    row.append(action("一鍵補足資料",()=>start(false),"repair-local"));
    if(plan.days.length){
      box.append(list,note("缺日日線可另附交換 JSON 或缺口範本。需開高低收、還原價、成交量、來源網址與取得時間。公司行動 actions 只有確認無事件才填 []。"));
      row.append(input,action("下載缺口範本",async()=>{
        try{download(await request("/api/data-tasks",{op:"template",id,index}));}
        catch(e){error.textContent=e.message;}
      },"secondary repair-template"),action("另行連網補取",()=>start(true)));
    }
    box.append(note("預設離線核對本機來源。通過重驗後僅另存回測版本，原始研究不變。"),row,error);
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
    audit(card,doc.afterInputs,doc.beforeInputs);
    const labels={prices:"成交量",actions:"股息入帳日",facts:"財報"};
    if(doc.applied?.length){
      const table=modelTable(["類型","日期或指標","補入值","來源","文件","原件版本","證據明細"],
        doc.applied.map(({kind,label,value,unit,evidence:e})=>[labels[kind],label,
          [value,unit].filter(v=>v!=null).join(" "),e.source,e.file_id,e.version_id,""]));
      table.classList.add("input-evidence");
      table.querySelectorAll("tr").forEach((tr,i)=>{
        if(!i)return;
        const e=doc.applied[i-1].evidence;
        tr.cells[3].replaceChildren(referenceLink(e.url,e.source));
        const details=element("details"),list=element("dl");
        for(const [title,field] of [["發布","published_at"],["可用","available_at"],["修訂","revised_at"],
                                     ["取得","obtained"],["匯入批次","batch"]]){
          if(e[field])list.append(element("dt",title),element("dd",e[field]));
        }
        details.append(element("summary","時間與批次"),list);
        tr.cells[6].append(details);
      });
      card.append(element("h3","已套用的原件證據 · "+doc.applied.length+" 筆"),note("由使用者核對原件，未連網查證。"),table);
    }
    if(doc.skipped?.length)card.append(element("h3","未套用的補件"),
      modelTable(["類型","日期或指標","原因"],doc.skipped.map(r=>[labels[r.kind],r.label,r.reason])));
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
    if(doc.provider)card.append(note("公開日線 · "+doc.provider.status+" · 最近核對日 "+
      (doc.provider.watermark||"未知")+" · 累計 "+(doc.provider.versions??"未知")+" 筆版本"));
    if(doc.warnings.length)card.append(note(doc.warnings.join("。"),"quality-warn"));
    if(doc.remaining.length)card.append(element("h3","未補原因"),
      modelTable(["開市日","狀態","原因"],doc.remaining.map(day=>[day,doc.conflicts[day]?"衝突":"缺漏",doc.reasons[day]])));
    const unlocked=doc.strategies.filter(r=>r.before&&!r.reason).map(r=>r.strategy);
    if(doc.configured&&unlocked.length)card.append(note("本次解除限制 · "+unlocked.join("、"),"quality-state"));
    if(!doc.configured)card.append(note("若要核對個別策略是否解鎖，請從策略回測帶入期間與參數。"));
    if(doc.strategies.length)card.append(element("h3",doc.configured?"原策略設定預檢":"預設策略行情門檻"),
      note(doc.configured?"逐項檢查原期間與策略條件，不執行回測。":"僅檢查交易日行情及暖機需求，實際執行仍須核對資金、成本與公司行動。"),
      modelTable(["策略","補足前","補足後"],doc.strategies.map(s=>[s.strategy,s.before||"通過",
        s.reason||(s.before?(doc.configured?"已解鎖":"行情通過"):"通過")])));
    if(doc.added.length)card.append(element("h3","新增日線來源"),
      modelTable(["日期","出處","來源","原始連結","取得時間"],doc.added.map(d=>{
        const e=doc.evidence[d];return [d,e.origin,e.source,e.url,e.obtained];
      })));
    return card;
  }
  return {options,result,take};
})();
