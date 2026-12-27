"use strict";

const taskCenter=(()=>{
  const el=id=>$("task-"+id);
  const post=(op,data={})=>request("/api/data-tasks",{op,...data});
  const key=storageKey("qp:data-task:v1");
  const labels={running:"執行中",paused:"已暫停",pausing:"暫停中",interrupted:"已中斷",cancelling:"取消中",
    cancelled:"已取消",completed:"已結束",success:"成功",conflict:"衝突",skipped:"略過",failed:"失敗"};
  const active=state=>["running","pausing","cancelling"].includes(state);
  const title=job=>job.kind==="repair"?"日線補足":job.kind==="health"?"區間健檢":"交換檔比對";
  let version=0, timer, current=null, showing=true;
  function remember(id){
    try{if(id)sessionStorage.setItem(key,id);return sessionStorage.getItem(key);}catch{return null;}
  }
  function clearResults(){
    showing=false;
    $("dh-results").replaceChildren();
    $("dh-status").textContent="";
  }
  function table(job){
    const rows=job.items.map(r=>[
      r.key||"—",r.source,r.start?r.start+" ～ "+r.end:"—",
      r.stage+(r.outcome?" · "+labels[r.outcome]:""),r.records,
      r.gaps??"—",r.elapsed.toFixed(2)+" 秒",r.retries+" / "+job.retryLimit,
      r.error||(job.kind==="import"&&r.outcome?
        "候選 "+r.candidates+" · 相同 "+r.skipped+" · 衝突 "+r.conflicts:r.conflicts?"衝突 "+r.conflicts:"—")
    ]);
    const box=el("rows"), scroll=box.querySelector(".scroll");
    const node=modelTable(["標的","來源","處理區間","階段與結果","筆數","缺口","耗時","重試","核對明細"],rows);
    box.replaceChildren(node);
    if(scroll){node.scrollLeft=scroll.scrollLeft;node.scrollTop=scroll.scrollTop;}
  }
  function draw(job){
    current=job;
    const {state,counts:c,total,done}=job, busy=active(state);
    el("body").hidden=false;
    el("id").textContent=job.id;
    el("status").textContent=title(job)+" · "+labels[state]+"　"+(total===null?"掃描中 · "+job.items.length+" 筆":done+" / "+total+" 項已結束");
    el("status").textContent+="　耗時 "+job.elapsed.toFixed(1)+" 秒";
    el("progress").hidden=total===null;
    if(total!==null){el("progress").max=total;el("progress").value=done;}
    el("summary").textContent="成功 "+c.success+"　略過 "+c.skipped+"　衝突 "+c.conflict+"　失敗 "+c.failed+
      "　剩餘缺口 "+(job.gaps??"未知")+(job.unknown?"（另有 "+job.unknown+" 項未核對）":"");
    el("pause").disabled=state!=="running";
    el("resume").disabled=!["paused","cancelled","interrupted"].includes(state);
    el("cancel").disabled=!["paused","interrupted","running"].includes(state);
    el("retry").disabled=state!=="completed"||!job.items.some(r=>r.outcome==="failed"&&r.retries<job.retryLimit);
    el("import").disabled=$("dh-run").disabled=busy;
    el("error").textContent=job.error;
    table(job);
  }
  async function results(job,v){
    if(job.kind==="import"||!showing)return;
    const repair=job.kind==="repair";
    const fragment=document.createDocumentFragment();
    let count=0, errors=0;
    for(const [index,r] of job.items.entries()){
      if(!r.outcome)continue;
      try{
        if(r.error)throw Error(r.error);
        const result=await post("result",{id:job.id,index});
        if(v!==version||!showing)return;
        fragment.append(repair?gapRepair.result(result):dataHealth.render(result,job.id,index));count++;
      }catch(e){
        fragment.append(element("p",r.key+" · "+e.message,"card quality-warn"));errors++;
      }
    }
    if(v!==version||!showing)return;
    $("dh-results").replaceChildren(fragment);
    if(repair){
      $("dh-status").textContent=errors?"補足失敗，請核對任務明細":count?"補足重驗完成":"補足尚未完成";
      return;
    }
    $("dh-status").textContent=(job.state==="completed"?"健檢完成 ":"已核對 ")+count+" 檔"+(errors?" · 無法核對 "+errors+" 檔":"");
  }
  function describe(job){
    return new Date(job.created).toLocaleString("zh-TW")+" · "+title(job)+" · "+labels[job.state]+" · "+job.id.slice(0,8);
  }
  async function update(op,data={}){
    const v=++version;
    clearTimeout(timer);
    el("error").textContent="";
    try{
      if(op==="list"){
        const {jobs}=await post("list");
        if(v!==version)return;
        el("recent").replaceChildren(new Option("最近 50 筆任務",""),...jobs.map(j=>new Option(describe(j),j.id)));
        const id=remember();
        data={id:jobs.find(j=>active(j.state))?.id||id||jobs[0]?.id};
        if(!data.id)return;
        op="status";
      }
      const job=await post(op,data);
      if(v!==version)return;
      const select=el("recent");
      if(!current||current.id!==job.id||op!=="status"){
        clearResults();
        showing=true;
        remember(job.id);
      }
      const option=[...select.options].find(o=>o.value===job.id);
      if(option)option.textContent=describe(job);
      else select.add(new Option(describe(job),job.id),1);
      select.value=job.id;
      draw(job);
      if(active(job.state)){
        timer=setTimeout(()=>{if(pageKey()==="data"&&v===version)update("status",{id:job.id});},400);
      }else await results(job,v);
    }catch(e){
      if(v!==version)return;
      el("error").textContent=e.message+" 可按「重新整理任務」找回進度。";
      el("import").disabled=$("dh-run").disabled=false;
    }
  }
  async function importFiles(){
    const files=[...el("files").files];
    if(!files.length||files.length>200||files.reduce((n,f)=>n+f.size,0)>16*1024**2){
      el("error").textContent="請選擇 1 至 200 檔，每批上限 16 MiB。";return;
    }
    el("import").disabled=true;
    const items=[];
    try{
      for(const f of files){
        el("reading").textContent="讀取本機檔案 "+(items.length+1)+" / "+files.length;
        items.push({name:f.name,content:await f.text()});
      }
      await update("import",{items});
    }catch{el("error").textContent="無法讀取所選檔案，請重新選取。";el("import").disabled=false;}
    finally{el("reading").textContent="";}
  }
  function load(){
    showing=true;
    el("refresh").onclick=()=>{showing=true;update("list");};
    el("recent").onchange=()=>{if(el("recent").value){showing=true;update("status",{id:el("recent").value});}};
    el("lookup").onsubmit=e=>{
      e.preventDefault();showing=true;
      update("status",{id:el("find").value.trim()});
    };
    for(const op of ["pause","resume","cancel","retry"])el(op).onclick=()=>{
      const online=current.public&&["resume","retry"].includes(op);
      if(online&&!confirm("此任務包含 Yahoo Finance 公開區間補取，確認再次連網？"))return;
      update(op,{id:current.id,confirmPublic:online});
    };
    el("log").onclick=async()=>{
      try{
        const log=await post("log",{id:current.id});
        transferDesk.save(new Blob([JSON.stringify(log,null,2)],{type:"application/json"}),"task-"+log.id+".json");
      }catch(e){el("error").textContent=e.message;}
    };
    el("import").onclick=importFiles;
    update("list");
  }
  return {load,clearResults,repair:data=>update("repair",data),open:id=>update("status",{id}),running:()=>active(current?.state),start:(options,items)=>update("start",{options,items})};
})();
