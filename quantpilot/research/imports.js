"use strict";

const importDesk=(()=>{
  const el=id=>$("imp-"+id);
  const post=(op,data={})=>request("/api/imports",{op,...data});
  const kind=()=>el("kind").value;
  const eventType=()=>["news","industry"].includes(kind());
  const fundType=()=>["etf","fees","nav","index"].includes(kind());
  const feed=()=>kind()==="facts"?el("feed").value:"";
  const fields=()=>feed()?schema.facts.disclosures[feed()].fields:schema[kind()].fields;
  const status=text=>{el("status").textContent=text;};
  const names=["market","symbol","source","file_id","url","version_id","obtained","currency","volume_unit","product"];
  let ready,schema,input,columns,trial,scope,seq=0;

  function csv(name,rows){
    const quote=value=>{
      let text=String(value??"");
      if(/^\s*[=+@-]/.test(text)&&!/^-\d+(\.\d+)?$/.test(text))text="'"+text;
      return '"'+text.replaceAll('"','""')+'"';
    };
    const text=rows.map(r=>r.map(quote).join(",")).join("\r\n")+"\r\n";
    transferDesk.save(new Blob(["\ufeff",text],{type:"text/csv;charset=utf-8"}),name+".csv");
  }
  function defaults(){
    return Object.fromEntries(names.filter(k=>!el(k).parentElement.hidden&&el(k).value.trim())
      .map(k=>[k,el(k).value.trim()]));
  }
  function template(gaps){
    const keys=fields().map(f=>f.key), rows=[keys];
    if(gaps){
      const dateKey=keys.includes("date")?"date":keys.includes("period")?"period":"published";
      for(const [i,day] of scope.days.entries()){
        const values={...defaults(),market:scope.key.slice(0,2),symbol:scope.key.slice(3),[dateKey]:day,...scope.prefill?.[i]};
        rows.push(keys.map(k=>values[k]??""));
      }
    }
    csv((gaps?scope.key+"-gaps-":"template-")+(feed()||kind()),rows);
  }
  function invalidate(){
    ++seq;trial=null;
    el("result").hidden=true;el("error").textContent="";
    el("confirm").disabled=true;el("preview").disabled=!columns;
    status(columns?"欄位或資料已變更，請重新試匯。":"");
  }
  let querySeq=0;
  function clearCoverage(){
    ++querySeq;
    el("summary").textContent="";
    el("timeline").replaceChildren();
    el("missing").disabled=true;
  }
  function guideDisclosures(){
    clearCoverage();
    el("feed-label").hidden=kind()!=="facts";
    el("disclosures").hidden=el("consent").hidden=!feed();
    el("rights").checked=false;
    if(!feed())return;
    const tw=feed()==="tw_monthly";
    el("instructions").textContent=tw?
      "台股月營收（新台幣千元）｜使用 TWSE t187ap05_L 的公司代號、資料年月、營業收入-當月營收，另補來源與時間。區間填 YYYY-MM。":
      "美股年營收（美元）｜每列一筆 SEC 10-K 或 10-K/A 全年營收，填寫申報編號、us-gaap 標籤及完整會計年度。查詢填期末所在年份 YYYY。";
    const year=new Date().getFullYear()-1;
    el("ticker").value="";
    el("ticker").placeholder=tw?"2330":"DEMO";
    el("from").value=tw?year+"-01":String(year-4);
    el("to").value=tw?year+"-12":String(year);
  }
  async function coverage(){
    clearCoverage();
    const current=querySeq, disclosure=feed(), tw=disclosure==="tw_monthly";
    const summary=el("summary");
    summary.textContent="正在核對本機版本…";
    try{
      const data=await post("coverage",{disclosure,symbol:el("ticker").value,start:el("from").value,end:el("to").value});
      if(current!==querySeq)return;
      const gaps=data.periods.filter(p=>!p.versions.length);
      summary.textContent=data.symbol+" · 共 "+data.periods.length+" 期，缺 "+gaps.length+" 期。歷史版本依匯入順序由新到舊。";
      const rows=data.periods.flatMap(p=>p.versions.length?p.versions.map((r,i)=>[
        p.period,i?"歷史":r.revised_at?"修訂":"已匯入",r.value+" "+r.unit,r.start?r.start+" 至 "+r.period:r.period,
        r.version_id,r.file_id,r.form||r.source,r.tag||"—",r.published_at,r.revised_at||"—",r.available_at,
        r.obtained,r.batch.slice(0,12),r.url]):[[p.period,"缺口",p.reason,p.nextStep,...Array(10).fill("—")]]);
      el("timeline").replaceChildren(modelTable(["查詢期","狀態","金額或原因","觀測期間或下一步","版本","文件","來源","標籤",
        "發布","修訂","歷史可用","取得","匯入批次","原件網址"],rows));
      el("missing").disabled=!gaps.length;
      el("missing").onclick=()=>{
        const keys=fields().map(f=>f.key);
        csv(data.symbol+"-"+disclosure,[keys,...gaps.map(p=>{
          const values={symbol:data.symbol,unit:tw?"千元":"USD",...(tw?{period:p.period,
            url:fields().find(f=>f.key==="url").example}:{form:"10-K",end_year:p.period})};
          return keys.map(k=>values[k]??"");
        })]);
      };
    }catch(e){if(current===querySeq)summary.textContent=e.message;}
  }
  function guide(){
    guideDisclosures();
    const rows=fields().map(f=>[f.key,f.label,f.rule,f.unit,f.example]);
    const headers=["欄位","中文名稱","需求","單位與填寫說明","範例"];
    el("event-proof").hidden=!eventType();
    el("etf-proof").hidden=!fundType();
    el("proof").hidden=!!feed()||!["prices","actions","facts"].includes(kind());
    el("fields").replaceChildren(modelTable(headers,rows));
    el("guide").onclick=()=>csv("fields-"+(feed()||kind()),[headers,...rows]);
    for(const k of names)el(k).parentElement.hidden=(!!feed()&&k==="market")||!fields().some(f=>f.key===k);
    el("gaps").hidden=!!feed();
    el("range").hidden=!!feed();
    el("gaps").disabled=!scope||scope.kind!==kind();
    el("range").textContent=el("gaps").disabled?"在健檢結果的資料類別中可下載缺漏日期待填表。":
      scope.key+" · "+scope.days.length+" 個缺漏日或期別，請核對後填入來源和實際資料。";
  }
  function mapKey(){
    return storageKey("qp:imports:v1:"+(feed()||kind())+":"+JSON.stringify(columns.headers));
  }
  function mapping(){
    return Object.fromEntries([...el("mapping").querySelectorAll("select")].map((s,i)=>[columns.headers[i],s.value]));
  }
  function mapFields(useSaved){
    let saved=null;
    if(useSaved)try{saved=JSON.parse(localStorage.getItem(mapKey()));}catch{}
    const wrapper=el("mapping");wrapper.replaceChildren();
    for(const h of columns.headers){
      const label=element("label",h),select=element("select");
      select.add(new Option("忽略此欄",""));
      for(const f of fields())select.add(new Option(f.label+" · "+f.key,f.key));
      select.value=saved?.[h]??columns.mapping[h];
      select.onchange=invalidate;
      label.append(select);wrapper.append(label);
    }
    el("raw").replaceChildren(modelTable(columns.headers,columns.examples.map(r=>columns.headers.map(h=>String(r[h]??"")))));
    el("map").hidden=false;
    status("讀取 "+columns.total+" 列 · "+(saved?"已套用儲存的對應":"已自動對應中英欄名")+"，請核對後試匯。");
    el("preview").disabled=false;
  }
  async function read(){
    const file=el("file").files[0];
    el("rights").checked=false;
    columns=input=null;invalidate();
    el("map").hidden=true;
    if(!file)return;
    const v=seq;
    try{
      if(file.size>8*1024**2)throw Error("檔案超過 8 MiB，請拆檔。");
      status("讀取本機檔案…");
      const content=new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(await file.arrayBuffer());
      const data={kind:kind(),name:file.name,content};
      if(feed())data.disclosure=feed();
      const result=await post("columns",data);
      if(v!==seq)return;
      input=data;columns=result;mapFields(true);
    }catch(e){if(v===seq){status("");el("error").textContent=e instanceof TypeError?"請選擇有效 UTF-8 檔案並確認本機服務已啟動。":e.message;}}
  }
  function show(data){
    const c=data.counts;
    el("stats").textContent="共 "+data.total+" 列　可新增 "+c.add+"　重複 "+c.duplicate+"　衝突 "+c.conflict+"　拒收 "+c.rejected;
    el("note").textContent="預覽前 8 列。只會另存可新增列，原始檔另行保留。"+
      (fundType()||["facts","industry","news"].includes(kind())?"其中 "+data.reference+" 列缺歷史證據，僅供參考。":"")+
      (data.reviewed?"已標記原件核對 "+data.reviewed+" 列"+(eventType()?"，另存後請在事件研究按「分析事件」。":fundType()?"，另存後重新整理研究總覽查看 ETF 試算。":"，另存後請在健檢結果按「一鍵補足資料」重驗。"):"")+
      (kind()==="prices"?"新日線另須核對還原價、量單位、取得時間及公司行動。":"");
    const used=fields().filter(f=>data.preview.some(p=>p.row[f.key]!==undefined));
    el("preview-table").replaceChildren(modelTable(["列","狀態",...used.map(f=>f.label)],
      data.preview.map(r=>[r.line,r.state,...used.map(f=>String(r.row[f.key]??""))])));
    const issues=el("issues");issues.replaceChildren();
    if(data.issues.length){
      issues.append(element("h3","需處理的欄位 · "+data.issues.length+" 項（最多顯示 100 項）"),
        modelTable(["列","狀態","欄位","原欄名","原值","原因"],data.issues.slice(0,100).map(r=>[r.line,r.state,r.field,r.column,r.value,r.reason])));
    }
    if(data.changes.length){
      issues.append(element("h3","既有資料差異 · 前 30 列"),
        modelTable(["列","既有來源","欄位","原值","匯入值"],data.changes.flatMap(r=>
          Object.entries(r.changes).map(([k,[a,b]])=>[r.line,r.version.slice(0,12),k,a??"—",b??"—"]))));
    }
    el("errors").disabled=!data.issues.length;
    el("confirm").disabled=!c.add;
    el("result").hidden=false;
  }
  function errors(){
    const {headers,issues,problemRows}=trial.result;
    const reasons=new Map();
    for(const r of issues){
      if(!reasons.has(r.line))reasons.set(r.line,[]);
      reasons.get(r.line).push(r.state+"｜"+r.field+"｜"+r.reason);
    }
    csv("errors-"+kind(),[["原始列號","檢查結果",...headers],
      ...problemRows.map(({line,raw})=>[line,reasons.get(line).join("。"),...headers.map(h=>raw[h])])]);
  }
  async function preview(){
    invalidate();
    const v=seq, args={...input,defaults:defaults(),mapping:mapping()};
    if(feed())args.rightsConfirmed=el("rights").checked;
    status("逐列核對中…");el("preview").disabled=true;
    try{
      const result=await post("preview",args);
      if(v!==seq)return;
      trial={result,args};show(result);status("試匯完成，尚未寫入。");
    }catch(e){if(v===seq){status("");el("error").textContent=e.message;}}
    finally{if(v===seq)el("preview").disabled=false;}
  }
  async function history(){
    const jobs=await post("history");
    el("history").replaceChildren(...jobs.map(j=>new Option(new Date(j.created).toLocaleString("zh-TW")+
      " · "+schema[j.kind].title+" · "+j.name+" · "+j.total+" 列 · "+j.version.slice(0,10),j.version)));
    el("original").disabled=el("export").disabled=!jobs.length;
  }
  async function commit(){
    if(!trial)return;
    const {args,result}=trial;
    el("inputs").disabled=el("kind").disabled=el("feed").disabled=el("confirm").disabled=true;
    try{
      const data=await post("confirm",{...args,approval:result.approval,confirm:true});
      invalidate();status("已另存 "+data.total+" 列 · 版本 "+data.version.slice(0,12)+(eventType()?" · 請在事件研究按「分析事件」。":fundType()?" · 請重新整理研究總覽查看 ETF 試算。":feed()?" · 在資料健檢勾選財報，執行一鍵補足資料後可使用新版本。":""));
      await history();
      if(feed()&&el("ticker").value.trim())await coverage();
    }catch(e){invalidate();el("error").textContent=e.message;}
    finally{el("inputs").disabled=el("kind").disabled=el("feed").disabled=false;}
  }
  async function download(original){
    try{
      const data=await post("read",{version:el("history").value});
      const source=data.original;delete data.original;
      if(original)transferDesk.save(new Blob([source.content],{type:"text/plain"}),source.name);
      else transferDesk.save(new Blob([JSON.stringify(data,null,2)],{type:"application/json"}),"import-"+data.version.slice(0,12)+".json");
    }catch(e){el("error").textContent=e.message;}
  }
  async function initialize(){
    schema=await post("schema");
    el("kind").replaceChildren(...Object.entries(schema).map(([key,d])=>new Option(d.title,key)));
    for(const [id,item] of Object.entries(schema.facts.disclosures))el("feed").add(new Option(item.title,id));
    el("kind").onchange=()=>{el("feed").value="";guide();read();};
    el("feed").onchange=()=>{
      for(const k of names)el(k).value="";
      guide();read();
    };
    el("rights").onchange=invalidate;
    el("query").oninput=clearCoverage;
    el("check").onclick=coverage;
    el("blank").onclick=()=>template(false);
    el("gaps").onclick=()=>template(true);
    el("file").onchange=read;
    el("defaults").oninput=invalidate;
    el("reset").onclick=()=>{invalidate();mapFields(false);};
    el("save").onclick=()=>{
      try{localStorage.setItem(mapKey(),JSON.stringify(mapping()));status("對應已儲存在本機瀏覽器。");}
      catch{el("error").textContent="瀏覽器無法儲存對應。";}
    };
    el("preview").onclick=preview;
    el("confirm").onclick=commit;
    el("errors").onclick=errors;
    el("original").onclick=()=>download(true);
    el("export").onclick=()=>download(false);
    guide();await history();
  }
  async function load(){
    try{await (ready??=initialize());}
    catch(e){el("error").textContent=e.message;ready=null;}
  }
  function gapButton(result,group,prefill){
    const days=prefill?prefill.map(r=>r.date||r.period):
      group.kind==="prices"&&result.repair?result.repair.days:group.calendar.filter(r=>r[1]==="缺漏").map(r=>r[0]);
    const title=prefill?{prices:"成交量",actions:"入帳日",facts:"財報發布"}[group.kind]:"下載缺口";
    const button=element("button",title+" CSV · "+days.length+" 列",prefill?"secondary input-"+group.kind:"secondary imp-gap");
    button.type="button";button.disabled=!days.length;
    button.onclick=async()=>{
      await load();
      if(!ready||el("kind").disabled)return;
      el("feed").value="";
      scope={days,key:result.key,kind:group.kind,prefill};
      el("card").open=true;el("kind").value=group.kind;
      el("file").value="";
      for(const k of names)el(k).value="";
      el("market").value=result.key.slice(0,2);
      el("symbol").value=result.key.slice(3);
      if(result.repair)el("currency").value=result.repair.currency;
      const item=latestItems().find(i=>i.key===result.key);
      if(item)el("product").value=item.latest.type;
      guide();read();template(true);
      el("card").scrollIntoView({block:"start"});
    };
    return button;
  }
  return {load,gapButton,history};
})();
