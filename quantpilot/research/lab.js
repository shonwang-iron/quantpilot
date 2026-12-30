"use strict";
const labEngines = {rules:"研究規則",lexicon:"中英文詞典",nlp:"SnowNLP / VADER",deep:"本機深度模型"};
const labTasks = {sentiment:"情緒分類",ridge:"Ridge 逐期驗證",test:"新聞訊號回測"};
const labLabels = {positive:"正向",neutral:"中性",negative:"負向"};
const labPct = n => Number.isFinite(n) ? num(n*100)+"%" : "—";
const labNote = (s,warning=false)=>element("p",s,warning?"lab-warn":"");
function labReset(){
  const demo=$("lab-source").value==="demo", task=$("lab-task").value;
  $("lab-import").hidden=demo;
  $("lab-fee").hidden=task==="sentiment";
  $("lab-status").textContent="";
  $("lab-results").replaceChildren();
  $("lab-hint").textContent=(demo?"合成示範，僅供操作練習。":$("lab-news").value.trim()?"僅分析自備新聞。":
    task==="sentiment"?"採用所選快照的公開新聞與討論。":"最多合併同標的最近 60 份快照，依首次取得時間去重。")+
    ({sentiment:"無法判讀的樣本不計入平均。",ridge:"用開盤前新聞預測當日開收盤報酬。"+(demo?"":"至少需 31 個含有效新聞的交易日。"),
      test:"開盤前彙整新聞，均分高於 0.2 才在下一交易日開盤模擬買入，持有一個交易日。"}[task]);
}
function labBusy(busy){
  for(const key of ["source","engine","task","news","start","check","cost","boundary","profiles"]) $("lab-"+key).disabled=busy;
}
async function labCheck(){
  const env=$("lab-env");
  labBusy(true);
  env.textContent="正在檢查本機環境…";
  try{
    const info=await request("/api/lab",{task:"environment"});
    const tags=element("div",undefined,"lab-tags");
    for(const [name,version] of Object.entries(info.packages))
      tags.append(element("span",name+" "+(version||"未安裝"),version?"ok":"lab-warn"));
    env.replaceChildren(labNote("Python "+info.python+" · "+(info.project?"專案 .venv":info.venv?"其他虛擬環境":"系統環境")+
      " · 深度模型"+(info.model?"已找到檔案 "+info.model:"未設定或檔案不完整")),tags,
      labNote("此處檢查套件版本與模型檔案。實際載入在執行時進行，缺少套件仍可使用研究規則與詞典。"));
    for(const id of ["lab-engine","lab-task"]){
      const select=$(id);
      for(const opt of select.options){
        opt.disabled=info.available[opt.value]===false || (opt.value==="deep"&&!info.model);
        opt.textContent=(labEngines[opt.value]||labTasks[opt.value])+(opt.disabled?"（未就緒）":"");
      }
      if(select.selectedOptions[0].disabled){select.selectedIndex=0;labReset();}
    }
  }catch(e){env.replaceChildren(labNote(e.message,true));}
  finally{labBusy(false);}
}
function labExperiment(d){
  const x=d.experiment;
  const box=panel(labTasks[d.task]+(d.demo?" · 合成示範":""));
  if(!x){box.append(labNote(d.limitation,true));return box;}
  box.append(labNote(x.executionProfile+" · "+x.start.slice(0,10)+" ～ "+x.end.slice(0,10)+" · 單邊成本 "+num(d.cost)+" 基點 · 僅供歷史比較"));
  if(x.methods){
    const methods={sentiment_only:"情緒",words_only:"文字",combined:"情緒＋文字",historical_mean:"歷史平均",long_every_period:"每期持有",cash:"現金"};
    box.append(labNote("每次至少用 "+x.train+" 期已結束的資料訓練，共驗證 "+x.test+" 個含新聞交易日。預估報酬高於來回成本加 0.1% 才進場。"),
      modelTable(["方法","交易次數","淨報酬","最大回撤","平均絕對誤差","均方根誤差"],
        Object.entries(x.methods).map(([k,m])=>[methods[k],m.net.round_trips,labPct(m.net.total_return),labPct(m.net.max_drawdown),labPct(m.prediction_mae),labPct(m.prediction_rmse)])));
  }else{
    const m=x.metrics;
    box.append(labNote("初始資金 100 萬，配置 90%，不放空。買入持有為全期價格報酬，未扣交易費。"),
      modelTable(["交易次數","策略淨報酬 (%)","買入持有 (%)","最大回撤 (%)","勝率 (%)"],
        [["# Trades","Return [%]","Buy & Hold Return [%]","Max. Drawdown [%]","Win Rate [%]"].map(k=>num(m[k]))]));
    if(!m["# Trades"])box.append(labNote("這段期間沒有完成的交易。",true));
  }
  box.append(labNote("使用日線與假設成交時點，未模擬滑價、流動性或停牌。歷史結果不保證未來表現。"));
  return box;
}
function labDownload(label,data,file){
  return button(label,()=>{
    const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:"application/json"}));
    const a=document.createElement("a");a.href=url;a.download=file+".json";a.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  });
}
function labValidation(d){
  const v=d.validation,b=panel("人工標註 · 時間外測試"+(d.demo?"（獨立合成標註集）":""));
  const split=v.frozen.schemaVersion===2?(v.frozen.boundaryMode==="fixed"?"固定":"自動")+"切分 v2":"舊版切分，請重新驗證";
  b.append(labNote(split+" · 依 UTC 可用日先切分再去重。訓練 "+v.training+" 筆 · 測試 "+v.test+" 筆 · 起日 "+(v.frozen.testFromUTC||"—")),
    labNote("中文優先依漢字辨識。F1 與召回率只計已判讀資料，請同時核對覆蓋率。"));
  if(v.frozen.trainingDigest)b.append(labNote("訓練資料 "+v.frozen.trainingDigest.slice(0,12)+
    " · 擬合參數 "+(v.frozen.fitDigest?.slice(0,12)||"未擬合")+" · 完整雜湊與排除紀錄可下載。"));
  for(const note of v.warnings)b.append(labNote(note,true));
  if(v.metrics.length)b.append(modelTable(["語言","方法","樣本","覆蓋率","Macro F1","召回率（正／中／負）"],
    v.metrics.map(m=>[m.language,labEngines[m.method]||m.method,m.total,labPct(m.coverage),m.scores?num(m.scores.macro_f1):"—",
      Object.keys(labLabels).map(k=>labPct(m.scores?.per_class[k].recall)).join(" / ")])));
  b.append(labDownload("下載標註、切分與驗證結果",v,d.key+"-"+v.digest.slice(0,12)));
  return b;
}
async function labProfiles(){
  const out=$("lab-results");
  labBusy(true);
  try{
    const d=await request("/api/lab",{task:"profiles"});
    const b=panel("舊版 CLI · 固定合成範例");
    b.append(labNote("新聞區間按來回扣費，訊號於收盤截點對齊後次棒開盤成交。完整交割請至策略回測。各模式分開檢視。"));
    for(const p of d.profiles)b.append(element("h4",p.executionProfile),
      labNote(p.checksum?"輸入與結果校驗碼 "+p.checksum:p.warnings.join(" ")),
      labDownload("下載設定與原始結果",p,p.executionProfile));
    out.replaceChildren(b);
  }catch(e){out.replaceChildren(labNote(e.message,true));}
  finally{labBusy(false);}
}
function labResults(d){
  const out=$("lab-results"), box=panel((d.demo?"合成示範":d.key)+" · "+labEngines[d.engine]);
  const counts=element("div",undefined,"lab-tags");
  for(const [key,name] of Object.entries(labLabels))counts.append(element("span",name+" "+(d.distribution[key]||0)+" 筆"));
  counts.append(element("span","平均情緒 "+num(d.average)+"（−1 ～ 1）","ok"));
  box.append(counts,labNote((d.snapshots?d.snapshots+" 份快照 · ":"")+"輸入 "+d.input+" 筆 · 格式或時間無效 "+d.rejected+" · 重複 "+d.duplicates+" · 截止後 "+d.future+" · 無法判讀 "+d.unscored+" · 納入 "+d.scored));
  if(!d.scored) box.append(labNote("目前引擎無法判讀這批文字，請切換引擎或提供其他資料。",true));
  if(d.evaluation) box.append(labNote("全樣本預覽 · 具人工標籤 "+d.evaluation.samples+" 筆 · 準確率 "+labPct(d.evaluation.accuracy)+" · Macro F1 "+num(d.evaluation.macro_f1)));
  box.append(labNote("僅反映樣本文字傾向，無法直接推論股價漲跌。"));
  out.replaceChildren(box,labValidation(d));
  if(d.task!=="sentiment") out.append(labExperiment(d));
  const samples=panel("新聞明細");
  samples.append(button("下載清洗後新聞（JSONL）",()=>{
    const url=URL.createObjectURL(new Blob(d.cleaned.map(r=>JSON.stringify(r)+"\n"),{type:"application/x-ndjson"}));
    const a=document.createElement("a");a.href=url;a.download=d.key+"-news.jsonl";a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }));
  if(d.scored) samples.append(labNote("依取得時間列出最近 "+Math.min(50,d.scored)+" 筆已判讀樣本。"),
    modelTable(["取得時間（本機）","來源","新聞文字","情緒","分數","引擎"],d.rows.slice(-50).reverse().map(r=>
      [new Date(r.available_at).toLocaleString("zh-TW"),r.source,r.text,labLabels[r.prediction.label],num(r.score),labEngines[r.backend]||r.backend])));
  out.append(samples);
}
async function labRun(){
  const task=$("lab-task").value, source=$("lab-source").value, status=$("lab-status");
  if(task!=="sentiment"&&!$("lab-cost").reportValidity())return;
  const data={engine:$("lab-engine").value,task,cost:task==="sentiment"?10:Number($("lab-cost").value)};
  if(!$("lab-boundary").reportValidity())return;
  if($("lab-boundary").value)data.testFromUTC=$("lab-boundary").value;
  if(source==="demo")data.demo=true;
  else{
    [data.key,data.stamp]=source.split("/");
    if($("lab-news").value.trim())data.news=$("lab-news").value;
  }
  labReset();labBusy(true);status.className="";status.textContent="本機分析中，首次載入模型可能需要一些時間…";
  try{
    const response=await request("/api/lab",data);
    if(source!==$("lab-source").value)return;
    labResults(response);status.textContent="分析完成";
  }
  catch(e){status.textContent=e.message;status.className="lab-warn";}
  finally{labBusy(false);}
}
const labDrafts=new Map();
function drawLab(){
  const source=$("lab-source"), previous=source.value;
  const selectedItem=researchContext.current();
  const initial=selectedItem?selectedItem.key+"/"+selectedItem.stamp:"demo";
  setOptions(source,[...reportItems.map(r=>[r.key+"/"+r.stamp,symbolName(r)+" · "+formatStamp(r.stamp)]),["demo","合成示範（無投資意義）"]],initial);
  if(source.dataset.ready){
    if(source.value!==previous){$("lab-news").value=labDrafts.get(source.value)||"";labReset();}
    return;
  }
  source.dataset.ready="true";
  setOptions($("lab-engine"),Object.entries(labEngines),"rules");
  setOptions($("lab-task"),Object.entries(labTasks),"sentiment");
  source.onchange=()=>{
    researchContext.select(reportItems.find(r=>r.key+"/"+r.stamp===source.value));
    $("lab-news").value=labDrafts.get(source.value)||"";labReset();
  };
  $("lab-news").addEventListener("input",()=>labDrafts.set(source.value,$("lab-news").value));
  for(const id of ["engine","task","cost","news","boundary"])$("lab-"+id).oninput=labReset;
  $("lab-cost").required=true;
  const examples=button("核對舊版 CLI 範例",labProfiles);
  examples.id="lab-profiles";$("lab-start").after(examples);
  $("lab-start").onclick=labRun;$("lab-check").onclick=labCheck;
  labReset();labCheck();
}
