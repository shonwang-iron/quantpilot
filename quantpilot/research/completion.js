"use strict";

const completionDrafts=new Map();
function completionPanel(item, quality) {
  const panel = element("details",undefined,"completion");
  const head = element("summary","資料補齊工作區 · 檢查缺口、匯入與凍結版本");
  const body = element("div"), status = element("p",undefined,"muted");
  status.setAttribute("role","status");
  panel.append(head,body,status);
  const call = (op,extra={}) => request("/api/completion",{key:item.key,stamp:item.stamp,op,...extra});
  let loaded=false, working=false;
  async function run(fn){
    if(working)return;
    working=true; status.className="muted"; status.textContent="正在核對資料…";
    body.inert=true;
    try{await fn();}
    catch(e){status.className="quality-block";status.textContent=e.message;}
    finally{working=false;body.inert=false;}
  }
  function download(doc,name){
    const a=element("a");
    a.href=URL.createObjectURL(new Blob([JSON.stringify(doc,null,2)],{type:"application/json"}));
    a.download=item.key+"-"+name+".json"; a.click();
    setTimeout(()=>URL.revokeObjectURL(a.href),1000);
  }
  async function inspect(){
    const v=await call("inspect"), fund=v.kind==="inputs";
    loaded=true;
    body.replaceChildren(element("h3",item.key+" · 行情基準日 "+v.cutoff),
      element("p","以下只檢查各項資料需求。缺少產業資料仍可使用價格策略，執行前須另核對成本、交易日與公司行動。","muted"),
      modelTable(["資料","狀態","檢查結果","影響範圍"],v.rows.map(r=>[r.name,r.ready?"有資料":"需核對",r.detail,r.affected])));
    if(v.warning)body.append(element("p",v.warning,"quality-warn"));
    const retry=element("div",undefined,"row"), select=element("select");
    select.setAttribute("aria-label","重試資料來源");
    const sources=quality.sources.filter(s=>s.retry);
    if(sources.length){
      setOptions(select,sources.map(s=>[s.id,s.name+" · "+s.status]),sources.find(s=>s.status!=="已取得")?.id||sources[0].id);
      retry.append(select,button("重試來源",()=>action("/api/retry-source",{key:item.key,stamp:item.stamp,source:select.value}),"secondary run"));
      body.append(retry,element("small","重試會沿用其他公開資料並另存快照。請先保存草稿，取得失敗會保留原快照。","muted"));
    }
    const editor=element("textarea"), file=element("input"), preview=element("div");
    const original=v.content || JSON.stringify(v.template,null,2);
    body.append(element("h3",fund?"補充基金費用與含息基準":"補充產業歷史資料"),
      element("p",fund?"填入年度總費用率（%）、生效日與基金來源。含息比較需兩個 HTTPS 來源與至少 61 個連續交易日。只補費用時可刪除 tracking，只補基準時刪除兩個 expense 欄位。手動費率僅供描述。":
        "三季年增率填百分數，period 為季末，date 為發布日，另附來源及 HTTPS 網址。可加上供需、庫存、產能利用率、競爭同業、供應鏈、技術及政策事件。","muted"));
    editor.rows=9;editor.value=original;editor.spellcheck=false;editor.setAttribute("aria-label","補充資料 JSON");
    file.type="file";file.accept=".json,application/json";file.setAttribute("aria-label","載入本機 JSON");
    const files=element("div",undefined,"row");
    files.append(button("下載空白範本",()=>download(v.template,v.kind)),file);
    body.append(files,editor);
    const controls=element("div",undefined,"row"), versions=element("div");
    const save=button("確認取代本機補充檔",()=>run(async()=>{
      await call("save",{version:v.version,content:editor.value,approval});
      completionDrafts.delete(item.url);
      await inspect();status.textContent="已儲存補充檔。可立即凍結資料，或重新研究以更新評分及報告。";
    }));
    let approval=null;
    save.hidden=true;
    const freeze=button("凍結目前資料",()=>run(async()=>{
      const result=await call("freeze",{version:v.version});
      await inspect();
      const list=body.querySelector("details");
      if(list)list.open=true;
      status.textContent="已凍結版本 "+result.frozen;
    }));
    function change(){
      approval=null;save.hidden=true;preview.replaceChildren();freeze.disabled=editor.value!==original;
      status.textContent=freeze.disabled?"尚未儲存，請先預覽並核對差異。":"";
    }
    editor.oninput=()=>{
      if(editor.value===original)completionDrafts.delete(item.url);
      else completionDrafts.set(item.url,editor.value);
      change();
    };
    if(completionDrafts.has(item.url)){editor.value=completionDrafts.get(item.url);change();}
    file.onchange=()=>run(async()=>{
      const f=file.files[0];if(!f)return;
      if(f.size>2000000)throw Error("檔案超過 2 MB");
      editor.value=await f.text();editor.oninput();
    });
    controls.append(button("預覽匯入",()=>run(async()=>{
      const content=editor.value;
      const p=await call("preview",{version:v.version,content});
      if(editor.value!==content)throw Error("草稿已更新，請重新預覽");
      approval=p.approval;
      preview.replaceChildren(element("p","變更欄位 · "+(p.changes.join("、")||"無變動")),
        modelTable(["資料","目前","匯入後"],p.after.map((r,i)=>[r.name,v.rows[i].detail,r.detail])));
      if(p.removed.length)preview.append(element("p","確認後將移除 "+p.removed.join("、"),"quality-warn"));
      save.hidden=false;status.textContent="預覽完成。儲存會取代整份 "+v.kind+".json，既有報告維持原樣。";
    })),button("還原草稿",()=>{editor.value=original;file.value="";editor.oninput();},"secondary"));
    body.append(controls,preview,save,element("h3","離線重播版本"),
      element("p","凍結選定快照與已儲存的補充檔。版本可供命令列帳本重播，未儲存的草稿不會納入。","muted"),freeze,versions);
    if(v.example){
      body.append(button("下載帳本測試設定",()=>download(v.example,"ledger")),
        element("p","範例以最近最多 5 個交易日、1 股、零成本和當日交割測試，實際費率與成交規則請自行核對。","muted"));
    }
    if(v.versions.length){
      const list=element("details");
      list.append(element("summary","近期凍結版本 · "+v.versions.length));
      for(const r of v.versions){
        const id=element("code",r.version);
        list.append(element("p",new Date(r.created).toLocaleString("zh-TW")+" · "+r.stamp),id);
        if(v.example && r.stamp===item.stamp)
          list.append(element("p","將設定檔放在專案根目錄後，於 PowerShell 執行"),element("code",
            "python -m quantpilot.quant.execution "+r.version+" "+item.key+"-ledger.json"));
      }
      versions.append(list);
    }
    status.textContent="";
  }
  panel.ontoggle=()=>{if(panel.open&&!loaded)run(inspect);};
  return panel;
}
