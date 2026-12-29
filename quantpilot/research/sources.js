"use strict";

const sourceDesk=(()=>{
  const el=k=>$("src-"+k), value=k=>el(k).value, status=s=>{el("status").textContent=s;};
  const names="name purpose type kind market symbol priority frequency url terms symbolParam startParam endParam pageParam timezone dateFormat interval auth path".split(" ");
  let state,current,sample,dirty=false,busy=false;
  const local=()=>value("type")==="local";
  const mapping=()=>Object.fromEntries([...el("mapping").querySelectorAll("select")].map((s,i)=>[sample.headers[i],s.value]));
  const post=(op,fields={})=>request("/api/sources",{op,id:current?.id,revision:current?.revision,...fields});
  function clearAccess(){
    el("secret").value="";
    el("termsChecked").checked=el("connect").checked=false;
  }
  function clearSample(){
    sample=null;
    el("preview").hidden=true;
    el("raw").replaceChildren();el("mapping").replaceChildren();
    el("normalized").replaceChildren();el("issues").replaceChildren();
  }
  function controls(){
    const page=value("type")==="page";
    el("web").hidden=local();el("online").hidden=local()||page;el("local").hidden=!local();
    el("page-note").hidden=!page;
    el("test").textContent=local()?"測試本機檔案":"手動測試網站";
    el("test").disabled=dirty||!current||page;
    el("disable").disabled=!current?.enabled||dirty;
    el("prefer").disabled=!current?.enabled||current?.primary||dirty;
    el("secret").parentElement.hidden=value("auth")==="none";
    el("path").parentElement.hidden=!["api","json"].includes(value("type"));
    for(const k of ["start","end","page"])el(k).parentElement.hidden=!value(k+"Param");
  }
  function draw(data,id){
    state=data;
    current=data.sources.find(r=>r.id===id);
    const choices=[new Option("新增來源","")],rows=[];
    for(const r of state.sources){
      const c=r.config;
      choices.push(new Option(c.name,r.id));
      rows.push([c.priority,c.name,c.market+" · "+state.kinds[c.kind],r.trust,r.enabled?(r.primary?"首選":"備援"):"未啟用",
        r.status+(r.receipt?" · "+r.receipt.versions.length+" 個內容版本":""),r.successes+" / "+r.attempts,r.lastSuccess?new Date(r.lastSuccess).toLocaleString("zh-TW"):"—",
        r.nextAllowed>Date.now()/1000?new Date(r.nextAllowed*1000).toLocaleString("zh-TW"):"—"]);
    }
    el("choice").replaceChildren(...choices);el("choice").value=id||"";
    el("list").replaceChildren(rows.length?
      modelTable(["順序","來源","範圍","分類","角色","狀態","通過／測試","最近通過","可再連線時間"],rows):
      element("p","尚無自訂來源。請先儲存設定，再測試檔案或網站。","muted"));
    controls();
  }
  function edit(id){
    current=state.sources.find(s=>s.id===id);
    const config=current?.config||{type:"local",kind:"prices",market:"TW",timezone:"Asia/Taipei",priority:10,
      interval:60,auth:"none",frequency:"手動",dateFormat:"iso"};
    for(const k of names)el(k).value=config[k]??"";
    dirty=false;
    el("choice").value=id;el("file").value="";
    el("start").value=el("end").value="";el("page").value="1";
    clearSample();clearAccess();controls();
    el("error").textContent="";status(current?.status||"");
  }
  function preview(s){
    sample=s;
    el("preview").hidden=false;
    const c=s.counts;
    el("counts").textContent="正規化預覽 · "+s.total+" 列　可新增 "+c.add+"　重複 "+c.duplicate+"　衝突 "+c.conflict+"　拒收 "+c.rejected;
    el("warning").textContent=s.drift?"欄位異動，已隔離。新增 "+(s.headers.filter(h=>!s.previous.includes(h)).join("、")||"無")+
      "，移除 "+(s.previous.filter(h=>!s.headers.includes(h)).join("、")||"無")+"。請重新核對對應。":
      s.blocked?"資料含衝突或未通過的欄位，整批暫緩。請調整對應或修正來源後重新測試。":"";
    el("raw").replaceChildren(modelTable(s.headers,s.examples.map(r=>s.headers.map(h=>String(r[h]??"")))));
    el("mapping").replaceChildren();
    for(const h of s.headers){
      const label=element("label",h),select=element("select");
      select.add(new Option("忽略此欄",""));
      for(const f of s.fields)select.add(new Option(f.label+" · "+f.key,f.key));
      select.value=s.mapping[h];
      select.onchange=()=>{
        el("enable").disabled=el("confirm").disabled=true;
        el("warning").textContent="欄位已修改，請按「套用對應並重新試匯」。";
      };
      label.append(select);el("mapping").append(label);
    }
    const used=s.fields.filter(f=>s.preview.some(p=>p.row[f.key]!==undefined));
    el("normalized").replaceChildren(modelTable(["列","狀態",...used.map(f=>f.label)],
      s.preview.map(p=>[p.line,p.state,...used.map(f=>String(p.row[f.key]??""))])));
    const issues=el("issues");issues.replaceChildren();
    if(s.issues.length)issues.append(modelTable(["列","狀態","欄位","原值","原因"],
      s.issues.map(r=>[r.line,r.state,r.field,r.value,r.reason])));
    if(s.changes.length)issues.append(modelTable(["列","既有來源","差異欄位","原值","匯入值"],
      s.changes.flatMap(r=>Object.entries(r.changes).map(([k,[a,b]])=>[r.line,r.version.slice(0,12),k,a??"—",b??"—"]))));
    const active=current.enabled&&s.headers.every(h=>current.mapping[h]===s.mapping[h]);
    el("enable").disabled=s.blocked||active;
    el("confirm").disabled=s.blocked||!active||!c.add;
    status(current.status);
  }
  async function run(fn){
    if(busy)return;
    busy=true;el("controls").disabled=true;el("error").textContent="";
    try{await fn();}
    catch(e){
      el("error").textContent=e.message;status("");
      if(current){
        try{const id=current.id;draw(await post("list"),id);}catch{}
      }
    }finally{el("controls").disabled=false;busy=false;}
  }
  async function refresh(){
    const data=await post("list");
    for(const [id,choices] of [["kind",data.kinds],["type",data.types]])
      el(id).replaceChildren(...Object.entries(choices).map(([key,label])=>new Option(label,key)));
    el("timezone").replaceChildren(...data.zones.map(z=>new Option(z,z)));
    const id=data.sources.find(r=>r.id===current?.id)?.id||data.sources[0]?.id||"";
    draw(data,id);edit(id);
  }
  async function save(){
    const config=Object.fromEntries(names.map(k=>[k,["interval","priority"].includes(k)?Number(value(k)):value(k)]));
    const data=await post("save",{config});
    draw(data,data.id);edit(data.id);status("設定已儲存，未發出網路請求。");
  }
  async function test(){
    clearSample();
    const args={};
    if(local()){
      const file=el("file").files[0];
      if(!file||file.size>8*1024**2)throw Error("請選取 8 MiB 以內的本機檔案。");
      args.name=file.name;args.content=new TextDecoder("utf-8",{fatal:true}).decode(await file.arrayBuffer());
    }else{
      if(!el("connect").checked||!el("termsChecked").checked||!value("terms"))throw Error("請填條款網址並確認使用權限與本次連線。");
      Object.assign(args,{online:true,termsChecked:true,apiKey:value("secret"),start:value("start"),end:value("end"),page:Number(value("page"))});
      clearAccess();
    }
    status(local()?"正在核對檔案…":"正在測試公開來源…");
    const data=await post("test",args);
    draw(data,data.id);preview(data.sample);
  }
  async function apply(op){
    if(op==="map"&&sample.drift&&!confirm("已核對欄位變更，使用新對應重新試匯？通過後仍須另行啟用。"))return;
    if(op==="confirm"&&!confirm("另存 "+sample.counts.add+" 列至本機標準匯入庫，並保留這批原始輸入？"))return;
    const data=await post(op,{token:sample?.token,confirm:true,...(op==="map"?{mapping:mapping(),acceptChange:true}:{})});
    draw(data,data.id);
    if(op==="map")preview(data.sample);
    else if(op==="enable"){sample.token=data.token;preview(sample);}
    else{
      edit(data.id);
      if(data.saved){
        status("已另存 "+data.saved.total+" 列 · "+data.saved.version.slice(0,12));
        await importDesk.history();
      }
    }
  }
  function load(){
    clearAccess();
    if(state)return;
    el("choice").onchange=()=>edit(value("choice"));
    el("new").onclick=()=>edit("");
    el("edit").oninput=e=>{
      dirty=true;clearSample();clearAccess();
      if(e.target===el("type")){
        if(value("type")==="feed")el("kind").value="news";
        if(!["api","json"].includes(value("type")))el("path").value="";
      }
      if(e.target===el("market"))el("timezone").value=value("market")==="TW"?"Asia/Taipei":"America/New_York";
      controls();status("設定有變動，請先儲存。");
    };
    for(const k of ["file","page","start","end"])el(k).onchange=clearSample;
    for(const [k,fn] of Object.entries({save,test,refresh}))el(k).onclick=()=>run(fn);
    for(const op of ["disable","prefer","enable","map","confirm"])el(op).onclick=()=>run(()=>apply(op));
    run(refresh);
  }
  return {load};
})();
