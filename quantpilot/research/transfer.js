"use strict";

const environmentId=document.querySelector('meta[name="quantpilot-environment"]').content;
function storageKey(name,id=environmentId){
  return id==="original"?name:"qp:env:"+id+":"+name;
}

const transferDesk=(()=>{
  const el=k=>$("tr-"+k);
  const post=(op,data={})=>request("/api/transfer",{op,...data});
  const size=n=>num(Math.ceil(n/1024))+" KiB";
  let preview=null, busy=false, state=null;
  const message=(s,bad=false)=>{
    el("message").textContent=s;
    el("message").className=bad?"quality-block":"quality-state";
  };
  function save(blob,name){
    const link=element("a");
    link.href=URL.createObjectURL(blob);
    link.download=name;
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),60000);
  }
  async function action(fn){
    if(busy)return;
    busy=true;
    el("controls").disabled=true;
    try{await fn();}
    catch(e){message(e.message,true);}
    finally{busy=false;el("controls").disabled=false;}
  }
  function browserSettings(){
    const out={},prefix=storageKey("");
    for(let i=0;i<localStorage.length;i++){
      const full=localStorage.key(i);
      if(!full?.startsWith(prefix))continue;
      const key=full.slice(prefix.length);
      if(["qp:theme","qp:modes:v1:etf","qp:modes:v1:stock","quantpilot.hybrid-v1"].includes(key)
         ||key.startsWith("qp:draft:v1:/report/"))out[key]=localStorage.getItem(full);
    }
    return out;
  }
  async function binary(path,body,type,headers={}){
    const response=await fetch("/api/transfer"+path,{method:"POST",body,
      headers:{"X-Quantpilot-Token":token,"Content-Type":type,...headers}});
    if(!response.ok)throw Error((await response.json()).error||"操作失敗");
    return response;
  }
  async function backup(){
    const data={op:"export",confirm:true};
    if(el("include").checked){
      data.includeBrowser=true;
      data.browser=browserSettings();
    }
    message("正在建立一致性副本及校驗清單，請勿關閉此頁。");
    const response=await binary("",JSON.stringify(data),"application/json");
    save(await response.blob(),"QuantPilot-"+new Date().toISOString().replace(/[:.]/g,"-")+".zip");
    el("include").checked=false;
    message("已送出完整 ZIP 下載。請保管於安全位置，並先試還原。");
  }
  function clearPreview(){
    preview=null;
    el("preview").replaceChildren();
    el("trial").disabled=true;
  }
  async function inspect(){
    clearPreview();
    const file=el("file").files[0];
    if(!file)throw Error("請先選擇完整備份 ZIP。");
    message("正在核對檔案大小、路徑與校驗值…");
    const r=await (await binary("/preview",file,"application/zip")).json();
    const info=el("preview");
    const labels={reports:"報告",assets:"標的",watchlist:"自選",runs:"執行",web_backtests:"回測",
      frozen_inputs:"凍結資料",forecasts:"正式預測",settlements:"結算",forward_log:"前向日誌",
      signal_inputs:"事件補充",observations:"觀測",sources:"來源"};
    info.append(element("h3","備份預覽 · "+new Date(r.created).toLocaleString("zh-TW")),
      element("p","QuantPilot "+r.app+" · SQLite 結構 v"+r.schema+" · "+r.files+" 個檔案"),
      element("p",r.legacy?"V1 備份 · 僅在試還原副本升級，原環境維持不變。":
        "V2 備份 · 核對執行清單與交易紀錄，日曆版本 "+r.contracts.calendar+"。"),
      modelTable(["資料類別","目前環境","備份內容","筆數差額"],Object.entries(labels).map(([k,label])=>{
        const delta=r.counts[k]-r.current[k];
        return [label,num(r.current[k]),num(r.counts[k]),(delta>0?"+":"")+num(delta)];
      })),
      modelTable(["ZIP 大小","解壓後","預估所需空間","可用空間"],[[size(file.size),size(r.size),size(r.required),size(r.free)]]),
      element("p","研究檔差異　備份獨有 "+r.added+" · 內容不同 "+r.changed+" · 目前環境獨有 "+r.onlyHere),
      element("p",r.browser?"含瀏覽器設定，切換時可選擇套用。":"未包含瀏覽器資料。"),
      element("h3","排除項目與限制"));
    for(const item of r.excluded)info.append(element("p",String(item),"muted"));
    preview={file,signature:r.signature};
    el("trial").disabled=false;
    message("封裝校驗通過。試還原會另建目錄，並檢查資料庫、回測及報告。");
  }
  function choice(){
    const record=state?.choices.find(c=>c.id===el("target").value);
    el("switch").disabled=!record||record.id===state.active;
    el("apply").checked=false;
    el("apply-label").hidden=!record?.browser||record.id===state.active;
  }
  async function refresh(id){
    state=await post("status");
    el("root").textContent=(state.active==="original"?"原環境":"已還原環境")+"　"+state.root;
    setOptions(el("target"),state.choices.map(c=>[c.id,c.id==="original"?"原環境":
      (c.used?"已使用":"試還原已驗證")+" · "+new Date(c.created).toLocaleString("zh-TW")+" · "+c.id.slice(0,8)]),id||state.active);
    choice();
  }
  async function trial(){
    if(!preview||preview.file!==el("file").files[0])throw Error("請重新預覽 ZIP。");
    message("正在全新目錄驗證報告、資料庫關聯與研究證據…");
    const r=await (await binary("/trial",preview.file,"application/zip",
      {"X-Backup-Signature":preview.signature,"X-Confirm-Trial":"yes"})).json();
    clearPreview();
    await refresh(r.id);
    message("試還原成功，原環境保持不變。已選取 "+r.root+"，確認後才會切換。");
  }
  async function activate(){
    const id=el("target").value;
    if(!canLeave()||!window.confirm("切換至「"+el("target").selectedOptions[0].textContent+
      "」並重新載入？未儲存的表單會重設。原環境保留，其他分頁須重載。"))return;
    const result=await post("switch",{id,current:state.active,confirm:true,preferences:el("apply").checked});
    try{
      let skipped=0;
      for(const [k,v] of Object.entries(result.preferences||{})){
        const key=storageKey(k,id);
        if(localStorage.getItem(key)==null)localStorage.setItem(key,v);
        else skipped++;
      }
      if(skipped)window.alert("已保留 "+skipped+" 個既有的瀏覽器項目。");
    }catch{window.alert("環境已切換，瀏覽器儲存空間不足或無法存取。請核對範本與草稿。");}
    history.replaceState({showTransfer:true},"","#data");
    location.reload();
  }
  async function exchange(){
    const item=latestItems().find(i=>i.key===$("dh-key").value);
    if(!item||$("dh-scope").value!=="one")throw Error("交換檔請選擇單一標的。");
    const kinds=[...$("dh-types").querySelectorAll("input:checked")].map(i=>i.value);
    const args={key:item.key,stamp:item.stamp,kinds,period:$("dh-period").value,
      start:$("dh-start").value,end:$("dh-end").value};
    const cfg=dataHealth.activeConfig();
    if(cfg&&args.period==="strategy")args.strategy=cfg;
    const {start,end}=await request("/api/data-health",args);
    const payload=await post("exchange",{key:item.key,stamp:item.stamp,kinds,start,end});
    save(new Blob([JSON.stringify(payload,null,2)],{type:"application/json"}),item.key+"-"+start+"-"+end+"-exchange.json");
    message("已匯出 "+start+" 至 "+end+" 的區間交換檔。此檔不可用於完整復原。");
  }
  function load(){
    if(busy)return;
    if(history.state?.showTransfer)el("card").open=true;
    el("export").onclick=()=>action(backup);
    el("file").onchange=()=>action(inspect);
    el("verify").onclick=()=>action(inspect);
    el("trial").onclick=()=>action(trial);
    el("target").onchange=choice;
    el("switch").onclick=()=>action(activate);
    el("exchange").onclick=()=>action(exchange);
    action(()=>refresh(el("target").value));
  }
  return {load,save};
})();
