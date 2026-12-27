"use strict";

const maintenanceDesk=(()=>{
  const el=id=>$("mt-"+id);
  const post=(op,args={})=>request("/api/maintenance",{op,...args});
  const p=(s,cls="muted")=>element("p",s,cls);
  const size=n=>n>=1048576?num(n/1048576)+" MiB":n>=1024?num(n/1024)+" KiB":num(n)+" B";
  const when=v=>v?new Date(v).toLocaleString("zh-TW"):"未記錄";
  const rate=(n,d)=>d?num(n*100/d)+"%（"+n+" / "+d+"）":"無樣本";
  const short=v=>v?v.slice(0,12):"未留存";
  const diff=v=>v?["新增 "+(v.added.join("、")||"無"),"移除 "+(v.removed.join("、")||"無")].join(" · "):"無可比欄位";
  const report=r=>link({url:"/report/"+r.key+"/"+r.stamp},r.key+" · "+formatStamp(r.stamp)+" 報告 ↗");
  let busy=false,tab="health";
  function fold(title,...children){
    const d=element("details");d.append(element("summary",title),...children);return d;
  }
  async function run(fn){
    if(busy)return;
    busy=true;el("error").textContent="";el("status").textContent="正在核對本機資料…";
    el("card").setAttribute("aria-busy","true");
    try{await fn();}
    catch(e){el("error").textContent=e.message;el("status").textContent="未完成，請重新核對"; }
    finally{busy=false;el("card").setAttribute("aria-busy","false");}
  }
  function download(text,filename){
    transferDesk.save(new Blob([text],{type:"text/plain;charset=utf-8"}),filename);
    el("status").textContent="已送出原件下載";
  }
  function batch(b){
    const actions=element("div",undefined,"row");
    actions.append(button("下載匯入原件",()=>run(async()=>{
      const data=await request("/api/imports",{op:"read",version:b.version});
      download(data.original.content,"import-"+short(b.version)+".txt");
    })),...b.reports.map(report));
    const row=fold(b.kind+" · "+b.name+" · "+b.total+" 筆 · "+when(b.created),
      p("批次 "+b.version+" · "+b.assets.join("、")+" · "+size(b.bytes)),
      p("前版 "+short(b.previous)+" · "+diff(b.columns)+" · "+b.changes+" 筆既有資料對照"),
      p("原件 SHA-256　"+b.hash),
      p(b.reports.length?"快照中明確引用此批次":"沒有找到明確批次引用，仍保留原件。"),actions);
    if(b.legacy)row.append(p("舊版僅能按來源名稱、市場及資料類型對照，請核實。","quality-warn"));
    if(b.examples.length)row.append(fold("既有資料差異 · 最多 5 筆",element("pre",JSON.stringify(b.examples,null,2))));
    return row;
  }
  function source(s){
    const row=element("div",undefined,"mt-source");
    row.append(element("strong",s.title),element("small",[s.provider,s.date?"發布 "+s.date:"發布日未載",
      s.obtained?"取得 "+s.obtained:null].filter(Boolean).join(" · ")));
    if(s.version)row.append(p("來源版本 "+s.version));
    if(s.raw&&s.version){
      row.append(p("原件 "+s.raw),button("下載封存原件",()=>run(async()=>{
        const doc=await post("raw",{version:s.version});
        if(doc.hash!==s.raw)throw Error("原件版本不符，請重新盤點");
        download(doc.text,"source-"+short(doc.hash)+".txt");
      })));
    }else row.append(element("small","未留存原件"));
    if(s.url)row.append(link(s,"外部來源 ↗"));
    return row;
  }
  function version(v){
    const box=element("div",undefined,"mt-version");
    box.append(report(v),p("報告 SHA-256　"+v.fingerprint),p("資料集　"+(v.dataset||"舊版未記錄")));
    const labels={prices:"行情",actions:"公司行動",input:"完整輸入",benchmark:"基準"};
    if(v.previous)box.append(p("前次快照 "+formatStamp(v.previous)));
    if(v.changes.length)box.append(modelTable(["序列","前版","此版"],v.changes.map(c=>[labels[c.name]||c.name,c.before,c.after])));
    else box.append(p(v.comparable?"沒有序列版本異動":"缺少可比較的同標的前版或資料集。"));
    if(v.sources.length){
      const d=fold("同版原始來源 · "+v.sources.length+" 項");
      d.ontoggle=()=>{if(d.open&&d.children.length===1)d.append(...v.sources.map(source));};
      box.append(d);
    }else box.append(p("此快照未記錄來源，不推測原件。"));
    return box;
  }
  function history(doc,root){
    const picker=element("select"),detail=element("div");
    picker.setAttribute("aria-label","查看報告版本");
    for(const v of doc.versions)picker.append(new Option(v.key+" · "+formatStamp(v.stamp),String(picker.length)));
    picker.onchange=()=>{
      const v=doc.versions[picker.selectedIndex];
      detail.replaceChildren(version(v));
      if(v.checks.length)detail.append(modelTable(["項目","狀態","資料日","影響","欄位變化"],
        v.checks.map(c=>[c.name,c.status,c.dataDate,c.impact,c.change?diff(c.change):"—"])));
    };
    if(doc.versions.length){picker.onchange();root.append(picker,detail);}
    else root.append(p("尚無本機研究報告。"));
  }
  function health(doc,root){
    root.append(element("h3","自訂來源"),
      p("擷取率計算讀到非空內容的次數，驗證率計算通過試匯的次數。重設來源後重新累計。舊版只有驗證紀錄。每日、週、月、季依上次通過後 1、7、31、92 天提示過期。"));
    if(!doc.profiles.length)root.append(p("尚未設定自訂來源。可在下方「資料來源管理」新增。"));
    for(const r of doc.profiles){
      const related=doc.batches.filter(b=>b.source===r.id);
      const d=fold(r.name+" · "+(r.alerts.join("、")||r.status)+" · 擷取 "+rate(r.received,r.fetches)+" · "+r.freshness,
        p(r.market+" · "+r.frequency+" · 最近嘗試 "+when(r.lastAttempt)+" · 最近取得 "+when(r.lastReceived)),
        p("驗證通過 "+rate(r.successes,r.attempts)+" · 最近成功 "+when(r.lastSuccess)));
      if(r.alerts.length)d.className="mt-alert";
      if(r.change)d.append(p("最近欄位異動 "+when(r.change.at)+" · "+diff(r.change),"quality-warn"));
      d.append(...related.map(batch));
      if(!related.length)d.append(p("沒有已確認批次。未另存的測試內容不會持久保留。"));
      root.append(d);
    }
    root.append(element("h3","內建來源擷取紀錄"),
      p("依已保存報告的主機名稱統計。成功指收到非空內容且未超過大小限制，未包含快取、未保存的研究、權限檢查失敗或舊版無紀錄的報告。"));
    if(!doc.hosts.length)root.append(p("尚無擷取紀錄，無法估計成功率。"));
    for(const h of doc.hosts){
      const d=fold(h.host+" · 擷取 "+rate(h.received,h.attempts)+" · 最近取得 "+when(h.lastReceived));
      if(h.history[0].received<h.history[0].attempts)d.className="mt-alert";
      d.ontoggle=()=>{
        if(!d.open||d.children.length>1)return;
        for(const entry of h.history){
          const v=doc.versions.find(x=>x.key===entry.key&&x.stamp===entry.stamp);
          const detail=fold(entry.key+" · "+formatStamp(entry.stamp)+" · 擷取 "+rate(entry.received,entry.attempts));
          detail.ontoggle=()=>{
            if(detail.open&&detail.children.length===1)detail.append(version(v));
          };
          d.append(detail);
        }
      };
      root.append(d);
    }
    const controls=element("div",undefined,"row"),asset=element("select"),filter=element("select");
    asset.setAttribute("aria-label","篩選研究標的");filter.setAttribute("aria-label","篩選來源狀態");
    asset.append(new Option("全部標的",""),...[...new Set(doc.groups.map(g=>g.key))].sort().map(k=>new Option(k,k)));
    filter.append(new Option("全部狀態",""),new Option("僅顯示待核對","warn"));
    controls.append(asset,filter);
    const groups=element("div");
    function draw(){
      groups.replaceChildren();
      for(const g of doc.groups){
        const c=g.history[0],warn=!!c.change||!["已取得","尚未支援","需權限","本機補充"].includes(c.status);
        if((asset.value&&g.key!==asset.value)||(filter.value&&!warn))continue;
        const d=fold(g.key+" · "+g.name+" · "+c.status+(c.change?" · 格式異動":"")+" · 完整率 "+rate(g.success,g.total));
        if(warn)d.className="mt-alert";
        d.ontoggle=()=>{
          if(!d.open||d.children.length>1)return;
          d.append(p("最近完整快照 "+(g.lastSuccess?formatStamp(g.lastSuccess):"未記錄")));
          for(const entry of g.history){
            const v=doc.versions.find(x=>x.key===entry.key&&x.stamp===entry.stamp);
            const detail=fold(formatStamp(entry.stamp)+" · "+entry.status+" · 資料日 "+(entry.dataDate||"未知"),
              p("影響 "+(entry.impact||"未記錄")+(entry.change?" · "+diff(entry.change):"")),version(v));
            d.append(detail);
          }
        };
        groups.append(d);
      }
      if(!groups.children.length)groups.append(p("沒有符合的研究來源。"));
    }
    asset.onchange=filter.onchange=draw;draw();
    root.append(element("h3","研究快照來源"),p("完整率為已取得的快照數除以有結果的快照數。部分異常、失敗、需核對與日期未知列入分母。缺資料、未支援及需權限不列入。格式比較採非空資料的標準化欄位。"),controls,groups);
  }
  function space(doc,root){
    root.append(modelTable(["使用位置","檔案大小"],Object.entries(doc.sizes).map(([k,v])=>[k,size(v)])),
      p("僅統計本環境的報告目錄直屬檔案、兩個 SQLite 庫及日誌、任務和目錄備份。凍結輸入、封存原件、引用版本及備份均不清理。"),
      element("h3","相同內容 · "+doc.duplicates.length+" 組"),
      p("按原件 SHA-256 核對。封存原件可由多個版本共用，不等於可釋放容量。"));
    for(const r of doc.duplicates)root.append(fold(r.kind+" · "+r.versions.length+" 個版本 · "+short(r.hash),
      p("原件 SHA-256　"+r.hash),element("pre",r.versions.join("\n")),
      p(r.reports.length?"引用報告":"查無明確報告引用"),...r.reports.map(report)));
  }
  function render(doc){
    const total=Object.values(doc.sizes).reduce((a,b)=>a+b,0);
    const tabs=element("div",undefined,"row"),body=element("div");
    const views={health:["來源健康度",health],history:["報告版差",history],imports:["匯入版本",(data,root)=>{
      if(!data.batches.length)root.append(p("尚無正式匯入版本。"));
      root.append(...data.batches.map(batch));
    }],space:["空間與重複資料",space]};
    function choose(key){
      tab=key;
      for(const b of tabs.children)b.setAttribute("aria-pressed",String(b.value===key));
      body.replaceChildren();views[key][1](doc,body);
    }
    for(const [k,[name]] of Object.entries(views)){
      const b=button(name,()=>choose(k));b.value=k;tabs.append(b);
    }
    el("summary").replaceChildren(element("strong",doc.versions.length+" 份報告　"+doc.batches.length+" 個匯入版本　"+
      doc.frozen+" 個凍結版本　"+size(total)),...doc.issues.map(x=>p(x,"quality-warn")));
    el("body").replaceChildren(tabs,body);choose(tab);
    el("status").textContent="盤點時間 "+when(doc.asof);
  }
  async function refresh(){
    el("review").replaceChildren();el("summary").replaceChildren();el("body").replaceChildren();
    render(await post("inventory"));
  }
  async function preview(){
    const review=el("review");
    review.replaceChildren();
    const data=await post("preview");
    el("status").textContent="可清理 "+data.rows.length+" 份 · "+size(data.bytes);
    review.append(p("僅清理已完成且全數重複的交換檔比對暫存。逐份保留一份相同原件與全部結果，不清理正式版本。預覽有效 5 分鐘。"));
    if(!data.rows.length){review.append(p("目前沒有可安全移除的重複暫存。"));return;}
    review.append(modelTable(["檔名","待移除任務／項次","保留任務／項次","原件","大小"],data.rows.map(r=>[
      r.source,r.task+" / "+(r.index+1),r.keepTask+" / "+(r.keepIndex+1),short(r.hash),size(r.bytes)])));
    const clean=button("確認清理 "+data.rows.length+" 份",()=>run(async()=>{
      if(!confirm("確定移除以上 "+data.rows.length+" 份重複暫存（"+size(data.bytes)+"）？此操作無法復原。")){
        el("status").textContent="已取消，沒有移除檔案";return;
      }
      clean.disabled=true;
      const result=await post("clean",{token:data.token,confirm:true});
      await refresh();
      review.append(p("已移除 "+result.removed+" 份 · "+size(result.bytes)+"。尚未移除 "+result.remaining+" 份。"));
    }),"danger");
    clean.id="mt-clean";review.append(clean);
  }
  function init(){
    el("card").ontoggle=()=>{if(el("card").open)run(refresh);};
    el("refresh").onclick=()=>run(refresh);
    el("preview").onclick=()=>run(preview);
    el("verify").onclick=()=>run(async()=>{
      el("review").replaceChildren();
      const {backups}=await post("verify");
      el("status").textContent="已檢查 "+backups.length+" 份目錄備份";
      el("review").append(backups.length?modelTable(["備份","雜湊與 SQLite 完整性"],backups.map(b=>[b.file,b.status])):p("尚無目錄備份。"));
    });
  }
  return {init};
})();
