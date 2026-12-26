"use strict";

const paperPage=(()=>{
  const el=id=>$("pt-"+id);
  const p=(value,cls="muted")=>element("p",value,cls);
  const side=s=>s==="buy"?"買進":"賣出";
  const grid=()=>element("div",undefined,"lab-grid");
  const fmt=x=>x==null?"—":num(Number(x));
  function fold(label,...nodes){
    const d=element("details");d.append(element("summary",label),...nodes);return d;
  }
  function card(title,...nodes){
    const root=element("section",undefined,"card");
    root.append(element("h2",title),...nodes);return root;
  }
  function field(root,key,label,value,options){
    const wrap=element("label",label);
    const input=element(options?"select":"input");
    input.id="pt-"+key;
    if(options)setOptions(input,options,value);
    else{
      input.type="number";input.step="any";input.min="0";input.value=value;
    }
    wrap.append(input);root.append(wrap);
    return input;
  }
  const check=(root,id,label)=>{
    const wrap=element("label",undefined,"check"),input=element("input");
    input.type="checkbox";input.id="pt-"+id;
    wrap.append(input,document.createTextNode(label));root.append(wrap);return input;
  };
  const act=(id,label,click,cls="primary")=>{
    const b=button(label,click,cls);b.id="pt-"+id;return b;
  };
  let doc,working=false,refreshPending=false;
  function start(root,q){
    const inputs=grid();
    const config=[["initial","初始本金（"+q.asset.currency+"）",100000],["lot","交易單位（股）",1],
      ["participation","前期成交量上限 %",1],["lag","交割延遲（交易日）",2],
      ["fee","單邊手續費（基點）",10],["minimum","單筆最低費用",0],
      ["tax","賣出稅（基點）",0],["slip","單邊滑價（基點）",5]];
    for(const row of config)field(inputs,...row);
    root.append(card("開始單一標的模擬",
      p("每個標的使用獨立現金帳戶。以下為可調整的試算假設，請自行核對費率。開始後保留原始設定，無法重設。"),
      inputs,act("start","開始本機模擬",()=>{
        const values=Object.fromEntries(config.map(([k])=>[k,el(k).value===""?null:Number(el(k).value)]));
        submit("start",{config:values},"依畫面設定建立獨立帳戶，本金 "+fmt(values.initial)+" "+q.asset.currency+"？");
      })));
  }

  function summary(root,account){
    const s=account.summary,units=account.asset.currency;
    const row=element("div",undefined,"metrics");
    for(const [name,value,hint] of [
      ["帳戶權益",fmt(s.equity),s.date+" · "+units],
      ["可用現金",fmt(s.available),"應收 "+fmt(s.receivable)+" · 應付 "+fmt(s.payable)],
      ["持有股數",fmt(s.shares),"市值 "+fmt(s.marketValue)],
      ["累積損益",fmt(s.pnl),fmt(s.returnPct)+"% · 成本 "+fmt(s.costs)]]){
      const k=element("div",undefined,"kpi");k.append(element("small",name),element("strong",value),element("small",hint));row.append(k);
    }
    root.append(row);
    const r=account.settings.rules[0];
    root.append(fold("資金、成本與交割設定",
      p("本金 "+fmt(s.principal)+" "+units+" · 每單位 "+r.lot+" 股 · 前期成交量上限 "+r.participation_pct+
        "% · 交割延遲 "+r.settlement+" 日 · 手續費／賣出稅／滑價 "+[r.buy_bps,r.sell_tax_bps,r.slippage_bps].join("／")+
        " 基點 · 最低手續費 "+r.buy_minimum),
      p("已實現 "+fmt(s.realized)+" · 未實現 "+fmt(s.unrealized)+" · 股息權利 "+fmt(s.dividends)+
        " · 手續費 "+fmt(s.fees)+" · 稅 "+fmt(s.tax)+" · 滑價 "+fmt(s.slippage)+"（已含在成交價）")));
  }

  function ticket(root,a,q){
    const pending=a.pending,form=card(pending?"待核對委託":"手動模擬委託");
    const note=element("textarea");note.rows=2;note.maxLength=500;note.id="pt-note";
    note.placeholder="委託理由、觀察內容或撤銷原因（必填）";note.setAttribute("aria-label",note.placeholder);
    const tools=element("div",undefined,"row");
    if(pending){
      const o=pending.order;
      form.append(p(o.signal+" 收盤後 · "+side(o.side)+" "+o.qty+" 股 · 指定 "+pending.target+" 開盤 · "+
        a.orders.at(-1).state+" · "+o.reason,"pt-banner"));
      if(a.cancelable)tools.append(act("cancel","撤銷委託",()=>submit("cancel",{orderId:pending.orderId,note:note.value},
        "撤銷這筆模擬委託並保留紀錄？"),"secondary"));
    }
    if(q&&q.bar.date>a.last.date){
      form.append(p("帳本停在 "+a.last.date+"，最新收盤為 "+q.bar.date+"。僅追加後續交易日，不回填原有成交。"));
      const assume=!q.actionsKnown&&check(form,"assume","已核對，假設清單缺漏期間沒有公司行動");
      const verified=check(form,"verified","若有拆併股，已核對未還原價格與股息單位");
      form.append(act("advance","核對後續行情",()=>submit("advance",{assume:!!assume?.checked,verified:verified.checked},
        "核對至 "+q.bar.date+" 的後續日線及公司行動，依原委託追加模擬結果？")));
    }else if(!pending&&q&&!q.blocked&&a.last.date===q.bar.date){
      const inputs=grid();
      const direction=field(inputs,"side","方向","buy",[["buy","模擬買進"],["sell","模擬賣出"]]);
      const qty=field(inputs,"qty","股數",a.settings.rules[0].lot);
      const forecast=field(inputs,"forecast","關聯同版正式預測","",[["","不關聯預測"],...doc.forecasts.map(f=>
        [f.id,f.method+" · "+f.target+" · "+(f.basis==="adjusted"?"含息":"收盤")+" · "+fmt(f.center)+"%"])]);
      form.append(inputs,p("指定 "+q.target+" 開盤，當日有效。實際模擬數量受可用現金、庫存及前期成交量限制。未成交餘額不遞延。"));
      tools.append(act("order","登記模擬委託",()=>submit("order",{side:direction.value,qty:Number(qty.value),
        forecast:forecast.value,note:note.value},"登記 "+q.target+" 開盤模擬"+side(direction.value)+" "+qty.value+" 股？")));
    }else if(pending){
      form.append(p("請等指定交易日收盤後更新研究，再按「核對後續行情」。缺失的交易日不會換成別日成交。"));
    }
    tools.append(act("observe","追加觀察日誌",()=>submit("note",{note:note.value},"只保存這筆觀察，不建立委託？"),"secondary"));
    form.append(note,tools);root.append(form);
  }

  function ledger(root,a){
    const orders=card("委託與成交 · "+a.orders.length+" 筆");
    if(!a.orders.length)orders.append(p("尚無模擬委託。"));
    for(const item of a.orders.slice().reverse()){
      const o=item.order,f=item.fill,ref=item.forecast;
      const row=fold(o.signal+" → "+item.target+"　"+side(o.side)+" "+o.qty+" 股 · "+item.state+
        (f?" · 成交 "+f.qty+" 股 × "+fmt(f.price):""),
        p("登記 "+item.created+" · "+o.reason),p("委託 ID · "+item.id));
      if(item.reason)row.append(p(item.reason,"quality-warn"));
      if(f)row.append(p(f.time.local+" · 手續費 "+f.fee+" · 稅 "+f.tax+" · 滑價 "+f.slippage+
        " · 交割 "+(f.due||"日曆未涵蓋")+" · 已實現 "+f.realized));
      if(ref)row.append(p([ref.method,ref.version,ref.target+" 預測 "+fmt(ref.center)+"%",
        item.outcome?.state||"缺對應預測",item.outcome?.latest?.actual!=null?
        "實際 "+fmt(item.outcome.latest.actual)+"% · 誤差 "+fmt(item.outcome.latest.error)+" 百分點":"尚無實際值"].join(" · ")));
      orders.append(row);
    }
    const journal=card("觀察與操作日誌");
    const label={calendar:"確認接續日曆",start:"開始模擬",advance:"核對行情",cancel:"撤銷委託",note:"觀察",order:"登記委託"};
    for(const event of doc.events.slice().reverse()){
      const d=fold(new Date(event.created).toLocaleString("zh-TW")+" · "+label[event.op]+" · "+
        (event.note||event.order?.reason||event.bar?.date||""),p("執行 ID · "+event.run+" · 事件版本 "+event.id));
      if(event.review)d.append(p(event.review.before+" → "+event.review.after+" · "+event.review.start+" 至 "+event.review.end));
      if(event.stamp)d.append(p("快照 "+event.stamp+" · "+event.source+" · "+event.version));
      if(event.assumed)d.append(p("本段使用無公司行動假設","quality-warn"));
      if(event.verifiedSplit)d.append(p("本段有拆併股，已確認原始價格口徑。"));
      journal.append(d);
    }
    root.append(orders,fold("逐日權益 · "+a.daily.length+" 日",
      modelTable(["交易日","收盤","股數","可用現金","權益","損益","報酬 %"],a.daily.slice().reverse().map(r=>
        [r.date,fmt(r.mark),r.shares,fmt(r.available),fmt(r.equity),fmt(r.pnl),fmt(r.returnPct)]))),
      fold("現金流與交割",modelTable(["日期","項目","金額","預計入帳","實際入帳"],a.flows.map(r=>
        [r.date,({initial:"入金",buy:"買入",sell:"賣出",dividend:"股息",split:"拆併股"})[r.kind]||r.kind,
          fmt(r.amount),r.due,r.paid]))),journal);
  }

  function draw(){
    const root=el("body"),q=doc.quote,a=doc.account;
    root.replaceChildren();
    if(q){
      root.append(p(doc.key+" · "+q.bar.date+" 收盤 "+fmt(q.bar.close)+" "+q.asset.currency+
        " · "+q.source+" · 快照 "+formatStamp(q.stamp),"pt-banner"));
      if(q.blocked)root.append(p(q.blocked,"quality-warn"));
    }
    if(doc.warning)root.append(p(doc.warning,"quality-warn"));
    const review=doc.calendarReview;
    if(review){
      root.append(calendarReviewPanel(review,act("calendar","確認接續日曆",()=>
        submit("calendar",{signature:review.signature},"確認接續 "+review.after+"？保留原委託與交割日，不會自動成交。"))));
      if(!a){
        root.append(fold("查看原始操作紀錄",element("pre",JSON.stringify(doc.events,null,2))));
        return;
      }
    }
    if(!a){
      if(q&&!q.blocked)start(root,q);
      else root.append(p("請先建立或更新有效股票、ETF 研究。"));
    }else{
      summary(root,a);
      if(!review)ticket(root,a,q);
      ledger(root,a);
    }
  }

  async function submit(op,extra={},message=""){
    if(working||!el("key").value)return;
    const key=el("key").value,stamp=latestItems().find(r=>r.key===key)?.stamp;
    const status=el("status"),write=op!=="view";
    if(write&&(!doc||doc.key!==key||!window.confirm(key+" · "+message)))return;
    working=true;
    el("controls").disabled=true;el("body").disabled=true;
    status.textContent="正在核對本機紀錄…";status.className="muted";
    if(!write){doc=null;el("body").replaceChildren();}
    try{
      doc=await request("/api/paper",{op,key,stamp,head:doc?.head,version:doc?.quote?.version,confirm:write,...extra});
      draw();
      status.textContent=write?"已追加本機紀錄 · "+doc.head.slice(0,12):doc.calendarReview?"日曆待核對，原始紀錄已保留。":doc.account?"已由保存的行情與委託重播，結果核對一致。":"尚未建立模擬帳戶。";
    }catch(e){
      status.textContent=e.message;status.className="quality-warn";
      status.scrollIntoView({block:"nearest"});
    }finally{
      working=false;el("controls").disabled=false;el("body").disabled=false;
      el("export").disabled=!doc?.account;
      if(refreshPending){refreshPending=false;if(pageKey()==="paper")paperPage();}
    }
  }
  return ()=>{
    if(working){refreshPending=true;return;}
    const items=latestItems().filter(r=>["股票","ETF"].includes(r.latest.type)),key=el("key");
    setOptions(key,items.map(r=>[r.key,symbolName(r)]),researchContext.value.key);
    key.onchange=el("refresh").onclick=()=>{
      researchContext.choose(key.value);
      return submit("view");
    };
    el("export").onclick=()=>{
      if(!doc?.account)return;
      const a=element("a");a.download=doc.key+"-paper-"+doc.head.slice(0,10)+".json";
      a.href=URL.createObjectURL(new Blob([JSON.stringify(doc,null,2)],{type:"application/json"}));
      a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000);
    };
    if(!items.length){
      doc=null;el("status").textContent="請先新增股票或 ETF 研究。";el("export").disabled=true;
      el("body").replaceChildren();return;
    }
    return submit("view");
  };
})();
