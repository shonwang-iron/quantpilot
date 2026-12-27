"use strict";

// Browser-only notebook, separate from research records and trading accounts.
const learning=(()=>{
  const key=()=>storageKey("qp:academy:progress");
  const ids=Object.values(syllabus.paths).flat(),completed=new Set(),saved=new Set(),wrong=new Set();
  const sets={completed,saved,wrong},names={completed:"已完成",saved:"收藏",wrong:"待重練",journal:"練習日誌"};
  const format="quantpilot.academy.v1";
  const el=k=>$("ac-"+k),p=t=>element("p",t);
  let journal=[],lastNote="";
  function read(doc){
    if(doc?.format!==format||!doc.parts||Array.isArray(doc.parts)||typeof doc.parts!=="object"||
       !Object.keys(doc.parts).length)throw Error("請選擇投資學堂 JSON 備份");
    for(const [k,rows] of Object.entries(doc.parts)){
      if(!Object.hasOwn(names,k)||!Array.isArray(rows))throw Error("未知的學習項目");
      if(k==="journal"){
        const fields=["at","source","date","choice","reason","risk","invalid","result"];
        if(rows.length>500||!rows.every(r=>r&&Object.keys(r).length===fields.length&&
          fields.every(f=>typeof r[f]==="string"&&r[f].length<=240)))throw Error("練習日誌格式不符");
      }else if(rows.length>ids.length||!rows.every(x=>ids.includes(x)))throw Error("備份含未知課程");
    }
    return doc.parts;
  }
  function apply(parts){
    for(const [k,rows] of Object.entries(parts)){
      if(k==="journal"){journal=rows;continue;}
      sets[k].clear();for(const id of rows)sets[k].add(id);
    }
  }
  function pack(keys){
    const parts={};
    for(const k of keys)parts[k]=k==="journal"?journal:[...sets[k]];
    return {format,version:syllabus.version,parts};
  }
  function persist(){
    try{localStorage.setItem(key(),JSON.stringify(pack(Object.keys(names))));lastNote="";}
    catch{lastNote="本機儲存不可用，變更僅保留在目前頁面。";}
    el("note").textContent=lastNote;
  }
  function init(){
    try{
      const doc=JSON.parse(localStorage.getItem(key())||"[]");
      if(Array.isArray(doc))apply({completed:doc.filter(k=>ids.includes(k))});
      else apply(read(doc));
    }catch{el("note").textContent="讀取學習紀錄失敗，請檢查本機儲存。";}
  }
  function reset(){
    try{localStorage.removeItem(key());}catch{el("note").textContent="清除失敗，請檢查本機儲存。";return false;}
    completed.clear();saved.clear();wrong.clear();journal=[];el("note").textContent="";return true;
  }
  function record(entry){
    journal=[entry,...journal].slice(0,500);persist();
  }
  function panel(root,title,open,back){
    const view=element("section",undefined,"ac-lab"),controls=element("div",undefined,"row");
    const status=p("");status.setAttribute("role","status");
    root.replaceChildren(element("h2","學習紀錄與備份"),p("僅保存在此瀏覽器及目前環境。備份檔是明文，預設不含可能有個人筆記的日誌。"));
    root.firstChild.id="ac-name";
    const flags={};
    for(const [k,name] of Object.entries(names)){
      const label=element("label",name+" "+(k==="journal"?journal.length:sets[k].size));
      const input=element("input");input.type="checkbox";input.checked=k!=="journal";flags[k]=input;
      label.prepend(input);controls.append(label);
    }
    const file=element("input");file.type="file";file.accept=".json";file.hidden=true;
    file.onchange=async()=>{
      try{
        const src=file.files[0];if(!src)return;
        if(src.size>4000000)throw Error("備份檔過大");
        const parts=read(JSON.parse(await src.text()));
        if(!root.contains(file))return;
        const summary=Object.entries(parts).map(([k,v])=>names[k]+" "+v.length+" 筆").join("、");
        if(!confirm("僅覆寫檔案中包含的項目。確定還原 "+summary+"？"))return;
        apply(parts);persist();back();
      }catch{status.textContent="備份無法讀取。請確認格式、課程代號及檔案大小（最多 4 MB）。";}
      finally{file.value="";}
    };
    view.append(element("h3","勾選要匯出的項目"),controls,button("匯出 JSON",()=>{
      const keys=Object.keys(flags).filter(k=>flags[k].checked);
      if(!keys.length){status.textContent="請至少選一項。";return;}
      transferDesk.save(new Blob([JSON.stringify(pack(keys))],{type:"application/json"}),"academy.json");
      status.textContent="已送出備份下載。";
    }),button("從 JSON 還原",()=>file.click(),"secondary"),file,status);
    root.append(view,button("返回課程",back,"secondary"));
    for(const k of ["wrong","saved"]){
      const section=element("section",undefined,"ac-lab");
      section.append(element("h3",names[k]+" · "+sets[k].size));
      for(const id of sets[k])section.append(button(title(id),()=>open(id),"secondary"));
      root.append(section);
    }
    root.append(element("h3","逐根判斷日誌 · 最近 500 筆"));
    if(!journal.length)root.append(p("完成一次逐根判斷後，這裡就會顯示作答與結果。"));
    for(const r of journal){
      const d=element("details");
      d.append(element("summary",r.source+" · "+r.date+" · "+r.choice+" · "+r.result),
        p("理由　"+(r.reason||"未填")),p("風險　"+(r.risk||"未填")),p("失效條件　"+(r.invalid||"未填")),p("練習時間 "+r.at));
      root.append(d);
    }
    root.scrollTop=0;
  }
  return {init,completed,saved,wrong,persist,record,reset,panel};
})();
