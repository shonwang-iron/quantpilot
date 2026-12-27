"use strict";

// The four steps edit one form. Disabled strategy parameters retain drafts but never enter a run.
const btWorkflow=(()=>{
  const el=k=>$("bt-"+k);
  const boxes=()=>[...el("fields").querySelectorAll('[name="strategy"]')];
  const steps=()=>[...el("steps").querySelectorAll("[data-step]")];
  const presets={
    basic:[["hold","dca","ma"],{fast:5,slow:20}],
    income:[["dca","drip"],{}],
    trend:[["ma","macd","momentum"],{fast:12,slow:26,signalDays:9,lookback:60,skip:5,threshold:0}],
    oscillator:[["rsi","bands"],{rsiDays:14,rsiLow:30,rsiHigh:70,bandDays:20,bandWidth:2}]
  };
  let step=1, available=false, blocked=false, hasResult=false, canRepeat=false;
  function params(){
    const chosen=new Set(boxes().filter(b=>b.checked&&!b.disabled).map(b=>b.value));
    for(const tree of Object.values(hybridUI.read()))
      for(const group of tree.groups)for(const key of group.signals)chosen.add(key);
    const uses=(...names)=>names.some(n=>chosen.has(n));
    const show=(names,on)=>{
      for(const name of names.split(" ")){
        const input=el(name);
        input.disabled=!on;
        input.closest("label").hidden=!on;
      }
    };
    show("fast slow",uses("ma","macd"));
    el("averages").hidden=el("fast").disabled;
    show("rsiDays rsiLow rsiHigh",uses("rsi"));
    show("signalDays",uses("macd"));
    show("bandDays bandWidth",uses("bands"));
    show("lookback skip threshold",uses("momentum"));
    const stock=!boxes().find(b=>b.value==="growth").disabled;
    show("growthFloor",stock&&uses("growth","factorAI"));
    show("cheap",stock&&uses("value","factorAI"));
    show("duration",uses("cycle","mood","qualityTrend","sectorMood","factorAI"));
    show("moodFloor heatFloor",uses("mood","factorAI"));
    el("signals").hidden=!uses("growth","value","cycle","mood","factorAI","qualityTrend","sectorMood");
    el("folds").closest("label").hidden=el("folds").disabled;
    show("objective",el("mode").value!=="explore");
    review();
  }
  function describe(c){
    const label=(key,v)=>[...el(key).options].find(o=>o.value===v)?.text||v;
    const names=c.strategies.map(k=>boxes().find(b=>b.value===k)?.parentElement.textContent.trim()||k);
    const holdout=c.mode==="explore"?"歷史探索使用完整期間，無最終保留集":
      "訓練 "+c.train+" 日，驗證 "+c.window+" 日 × "+(c.mode==="split"?1:c.folds)+" 折，間隔 "+c.gap+
      " 日，標籤期限 "+Math.max(c.horizon,c.strategies.includes("factorAI")?5:1)+" 日，最終保留 "+c.reserve+" 日，主指標 "+label("objective",c.objective);
    return [
      c.key+" · "+label("mode",c.mode)+" · "+c.start+" 至 "+c.end+" · "+(c.version?"凍結 "+c.version.slice(0,10):"最新快照"),
      "策略　"+(names.join("、")||"尚未選擇")+"　基準　"+label("benchmark",c.benchmark),
      "資金　"+(c.key.startsWith("TW-")?"TWD":"USD")+" "+num(c.initial)+"，每月 "+num(c.monthly)+"，配置 "+c.allocation+"%",
      "成本　單邊手續費 "+c.fee+" 基點，最低 "+c.minimum+"，賣出稅 "+c.tax+" 基點，滑價 "+c.slip+" 基點，T+"+c.settlement+" 交割",
      "驗證　"+holdout,
      ...(c.assume_no_actions?["注意　缺少公司行動清單時假設沒有事件。"]:[]),
      ...(c.verified_raw_splits?["已確認拆股前後單位。"]:[])
    ];
  }
  function review(){
    if(step!==3)return;
    const c={key:el("asset").value,version:el("version").value,start:el("start").value,end:el("end").value,
      benchmark:el("benchmark").value,strategies:boxes().filter(b=>b.checked&&!b.disabled).map(b=>b.value),
      verified_raw_splits:el("split").checked,assume_no_actions:el("missing").checked};
    for(const k of ["initial","monthly","allocation","fee","tax","slip","minimum","settlement"])c[k]=Number(el(k).value);
    validationUI.read(c);
    el("review").replaceChildren(element("h3","執行前核對"),...describe(c).map(t=>element("p",t)));
  }
  function lock(busy,ready){
    blocked=busy;available=ready;
    for(const b of steps())b.disabled=busy||(+b.dataset.step===4?!hasResult:+b.dataset.step>1&&!ready);
    el("next").disabled=busy||!ready;
    el("prev").disabled=busy;
  }
  function show(n,scroll=true){
    step=n;
    for(const b of steps()){
      if(+b.dataset.step===n)b.setAttribute("aria-current","step");
      else b.removeAttribute("aria-current");
    }
    for(const group of el("fields").querySelectorAll("[data-stage]"))group.hidden=+group.dataset.stage!==step;
    el("fields").hidden=n===4;
    el("result").hidden=n!==4;
    el("prev").hidden=n===1;
    el("next").hidden=n>=3;
    el("next").textContent=n===1?"下一步 · 策略":"下一步 · 驗證";
    el("run").hidden=el("review").hidden=n!==3;
    el("repeat").hidden=n!==4||!canRepeat;
    for(const k of ["check","health","repair","preflight"])el(k).hidden=n===4;
    review();lock(blocked,available);
    if(scroll)el("steps").scrollIntoView({block:"start"});
  }
  function locate(node){
    const panel=node.closest("[data-stage]");
    if(panel)show(+panel.dataset.stage,false);
    for(let parent=node.parentElement;parent;parent=parent.parentElement)
      if(parent.matches("details"))parent.open=true;
    node.focus({preventScroll:true});
    node.scrollIntoView({block:"center"});
  }
  function validate(through){
    const invalid=[...el("fields").querySelectorAll("input,select")].find(node=>
      +node.closest("[data-stage]")?.dataset.stage<=through&&node.willValidate&&!node.validity.valid);
    const fail=(field,message)=>{
      locate(field);
      el("status").textContent=message;
      el("status").className="quality-block";
      field.setCustomValidity(message);field.reportValidity();field.setCustomValidity("");
      return false;
    };
    if(invalid){locate(invalid);invalid.reportValidity();return false;}
    if(el("start").value>=el("end").value)return fail(el("start"),"起日必須早於迄日");
    if(!+el("initial").value&&!+el("monthly").value)return fail(el("initial"),"請設定初始資金或每月入金");
    if(through<2)return true;
    if(!boxes().some(b=>b.checked&&!b.disabled))return fail(boxes()[0],"請至少勾選一種策略");
    if(!el("fast").disabled&&+el("fast").value>=+el("slow").value)return fail(el("fast"),"短均線天數須小於長均線天數");
    if(!el("rsiLow").disabled&&+el("rsiLow").value>=+el("rsiHigh").value)return fail(el("rsiLow"),"RSI 買進門檻須低於賣出門檻");
    return true;
  }
  function go(n){
    if(blocked||n===step)return;
    if(n===4?hasResult:n===1||validate(n-1))show(n);
  }
  function result(loaded,repeat=false){
    hasResult=loaded;canRepeat=repeat;show(loaded?4:1,false);
  }
  function init(){
    for(const b of steps())b.onclick=()=>go(+b.dataset.step);
    el("next").onclick=()=>go(step+1);
    el("prev").onclick=()=>go(step-1);
    el("apply").onclick=()=>{
      const [names,values]=presets[el("preset").value];
      for(const b of boxes())b.checked=!b.disabled&&names.includes(b.value);
      for(const [key,v] of Object.entries(values))el(key).value=v;
      el("form").dispatchEvent(new Event("input"));
      el("status").textContent="已套用「"+el("preset").selectedOptions[0].text+"」，期間、資金及成本保持不變。";
    };
    result(false);
  }
  function fix(reason){
    const fields=[[/每月入金/,"monthly"],[/初始|本金/,"initial"],[/入金日/,"day"],[/公司行動清單/,"missing"],
      [/拆股/,"split"],[/基準|0050/,"benchmark"],[/保留|訓練|驗證|切分|分折/,"mode"]];
    locate(el(fields.find(([pattern])=>pattern.test(reason))?.[1]||"start"));
  }
  return {init,params,lock,result,validate,fix,go,get step(){return step;},
    confirm:c=>confirm("確認執行以下回測？\n\n"+describe(c).join("\n"))};
})();
