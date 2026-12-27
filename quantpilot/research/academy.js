"use strict";

// Native modal keeps the underlying research view, selected period and drafts intact.
const academy=(()=>{
  const el=id=>document.getElementById("ac-"+id);
  const node=(...args)=>element(...args), p=(text,cls)=>node("p",text,cls);
  const lines=(headers,rows)=>modelTable(headers,rows);
  const lessonIds=Object.values(syllabus.paths).flat();
  const dialog=document.getElementById("academy");
  const {completed,saved,wrong}=learning;
  let current,context,read;
  function control(row,title,options,id){
    const label=node("label",title),input=node("select");
    input.id="ac-"+id;
    for(const [key,text] of options)input.append(new Option(text,key));
    label.append(input);row.append(label);return input;
  }
  function field(row,title,value,min,max,id){
    const label=node("label",title),input=node("input");
    Object.assign(input,{type:"number",value,min,max,step:1,id:"ac-"+id});
    label.append(input);row.append(label);return input;
  }
  function lab(root,title){
    const box=node("section",undefined,"ac-lab"),row=node("div",undefined,"row"),out=node("div");
    out.setAttribute("aria-live","polite");
    box.append(node("h3",title),row,out);root.append(box);
    return [row,out];
  }
  function candle(root){
    const [row,out]=lab(root,"合成案例 · 新台幣與股數");
    const frame=control(row,"週期",[[0,"日 K"],[1,"週 K"],[2,"月 K"]],"frame");
    const base=control(row,"價格口徑",[[1,"原始價"],[0.9,"還原價 × 0.9"]],"basis");
    const prev=control(row,"前期收盤",[[105,"105 元"],[99,"99 元"]],"previous");
    const color=control(row,"上漲配色",[["red","紅漲綠跌"],["green","綠漲紅跌"]],"color");
    const focus=control(row,"標記",[["body","實體"],["upper","上影"],["lower","下影"],["open","開盤"],["close","收盤"],["high","最高"],["low","最低"]],"focus");
    const sample=control(row,"情境",[["normal","突破回落"],["doji","十字線"],["jump","向上跳空"],["gap","缺日與除息"],["live","尚未收盤"]],"sample");
    function draw(){
      const ratio=+base.value,mode=sample.value;
      prev.disabled=mode==="jump";
      const prior=(prev.disabled?90:+prev.value)*ratio;
      const period=+frame.value, count=[1,5,20][period];
      const o=[100,101,96][period]*ratio,h=[106,108,112][period]*ratio,l=[98,95,93][period]*ratio;
      const c=mode==="doji"?o:103*ratio;
      const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
      svg.setAttribute("viewBox","0 0 360 205");svg.setAttribute("aria-hidden","true");
      function mark(tag,attrs,label){
        const part=document.createElementNS(svg.namespaceURI,tag);
        for(const [k,v] of Object.entries(attrs))part.setAttribute(k,v);
        if(label)part.textContent=label;
        svg.append(part);
      }
      const high=Math.max(h,prior),low=Math.min(l,prior),y=x=>22+158*(high-x)/(high-low);
      const shade=c===o?"var(--muted)":(c>o)===(color.value==="red")?"var(--negative)":"var(--positive)";
      const stem=(a,b,key)=>mark("line",{x1:160,x2:160,y1:y(a),y2:y(b),stroke:shade,"stroke-width":focus.value===key?8:3});
      stem(h,Math.max(o,c),"upper");stem(Math.min(o,c),l,"lower");
      mark("rect",{x:133,y:y(Math.max(o,c)),width:54,height:Math.max(2,Math.abs(y(c)-y(o))),fill:shade,
        stroke:focus.value==="body"?"var(--ink)":shade,"stroke-width":2});
      mark("line",{x1:8,x2:352,y1:y(prior),y2:y(prior),stroke:"var(--base)","stroke-dasharray":"5 4"});
      mark("text",{x:8,y:y(prior)-5,fill:"var(--base)"},"前收 "+num(prior));
      for(const [key,label,v,dy] of [["high","高",h,0],["low","低",l,8],["open","開",o,10],["close","收",c,-5]]){
        mark("text",{x:key==="open"?70:218,y:y(v)+dy,fill:focus.value===key?"var(--base)":"currentColor",
          "font-weight":focus.value===key?800:500},label+" "+num(v));
      }
      const group=node("div",undefined,"ac-candle"),info=node("div");
      const parts={body:Math.abs(c-o),upper:h-Math.max(o,c),lower:Math.min(o,c)-l,high:h,low:l,open:o,close:c};
      info.append(node("strong",focus.selectedOptions[0].text+" "+num(parts[focus.value])+" 元"),
        p("開 "+num(o)+"　高 "+num(h)+"　低 "+num(l)+"　收 "+num(c)),
        p("實體 "+num(parts.body)+"　上影 "+num(parts.upper)+"　下影 "+num(parts.lower)),
        p("開至收 "+num(100*(c/o-1))+"%　相較前收 "+num(100*(c/prior-1))+"%","ac-result"),
        p("本期 "+num(count*1500)+" 股，前期 "+num(count*1000)+" 股，量增 50%。"));
      group.append(svg,info);
      out.replaceChildren(group,p("週、月案例採期初開、期末收、期間最高與最低及成交量加總。還原因子為教學假設，量不調整。","muted"));
      if(mode==="jump")out.append(p("前期收 "+num(prior)+" 元，前期高 "+num(92*ratio)+" 元。本期最低仍高於前高，缺口 "+num(l-92*ratio)+" 元。"));
      if(mode==="normal")out.append(p("假設前期高 "+num(105*ratio)+" 元、低 "+num(95*ratio)+" 元，分別作為壓力與支撐參考。本期穿過前高後收回。"));
      if(mode==="gap")out.append(p("缺交易日且遇除息，前收未作事件校正。圖示僅為假設，停止跨缺口比較。","quality-warn"));
      if(mode==="live")out.append(p("尚未收盤，收盤欄為暫時成交，量價仍會變化。","quality-warn"));
      if(["gap","live"].includes(mode))info.querySelector(".ac-result").textContent="未完成可比期間，不判斷突破";
    }
    row.onchange=draw;draw();
  }
  function indicator(root){
    const [row,out]=lab(root,"回測引擎 · 合成價格（新台幣）與成交量（股）");
    const period=control(row,"參數 N",[14,6,20,30].map(n=>[n,n+" 日"]),"period");
    const count=control(row,"輸入長度",[[60,"60 日"],[14,"14 日"],[3,"3 日"]],"count");
    const trend=control(row,"價格型態",[[1,"上行趨勢"],[0,"區間盤整"]],"trend");
    let seq=0,previous;
    async function draw(){
      const id=++seq,n=+period.value;
      out.replaceChildren(p("計算中…"));
      try{
        const result=await request("/api/academy",{op:"indicators",period:n,count:+count.value,trend:!!+trend.value});
        if(seq!==id)return;
        const rows=[
          ["ma","均線","近 "+Math.floor(n/2)+" 與 "+n+" 日收盤平均","辨認方向，盤整時容易反覆交叉"],
          ["rsi","RSI","100 × 平滑平均漲幅 ÷ 漲跌絕對幅度的平滑平均，無波動取 50","看相對強弱，強勢可持續超過 70"],
          ["macd","MACD","短 EMA − 長 EMA，訊號線取差值的 EMA3","看動能變化，轉折可能落後"],
          ["bands","布林通道","N 日均值 ± 2 倍母體標準差","看波動範圍，觸軌可能續行"],
          ["momentum","動能","（收盤 ÷ N 日前收盤 − 1）× 100%","看漲跌延續，急轉時失效"],
          ["volume","成交量","本日股數與 N 日均量","確認參與度，換股放量未必反映趨勢"]
        ];
        out.replaceChildren(p("最後收盤 "+num(result.prices.at(-1))+" 元。短／長或當值／基準並列。EMA 是近期權重較高的指數移動平均。"),
          lines(["指標","計算口徑","引擎讀值","前次設定主值","用途與反例"],rows.map(([key,name,formula,limit])=>{
            const v=result.values[key];
            const value=v.value==null?"暖機不足":key==="bands"?num(v.lower)+" ～ "+num(v.upper):
              num(v.value)+(key==="momentum"?"%":"")+(v.threshold!=null?" ／ "+num(v.threshold):"");
            return [name,formula,value,num(previous?.[key].value),limit];
          })));
        previous=result.values;
      }catch(e){if(seq===id)out.replaceChildren(p(e.message,"quality-warn"));}
    }
    row.onchange=draw;draw();
  }
  function index(root){
    const [row,out]=lab(root,"合成指數 · 甲漲 5%，乙、丙各跌 2%");
    const w=control(row,"甲的權重",[[70,"70%"],[20,"20%"]],"weight");
    const compare=control(row,"對照序列",[[0,"同交易日、TWD、價格"],[1,"少一日、USD、含息"]],"alignment");
    function draw(){
      const r=.05*w.value-.02*(100-w.value);
      out.replaceChildren(p("指數 "+num(r)+"%　上漲 1 家／下跌 2 家　其餘兩檔各占 "+(100-w.value)/2+"%","ac-result"),
        p(+compare.value?"暫停比較。缺共同交易日、TWD 與 USD 幣別不同、價格與含息口徑不一致。":"對照序列同日、同幣別、同口徑，若基準上漲 1%，差距為 "+num(r-1)+" 個百分點。"));
    }
    row.onchange=draw;draw();
    root.append(lines(["指數","代表範圍","主要加權方式"],[
      ["台股加權","上市普通股，依規則排除特定股票","發行市值"],["櫃買","上櫃市場，依編製規則篩選","發行市值"],
      ["臺灣 50","台灣大型上市股 50 檔","自由流通市值"],["S&P 500","美國大型企業","自由流通市值"],
      ["道瓊工業平均","美國 30 家藍籌企業","股價"],["Nasdaq 綜合","Nasdaq 掛牌的合格普通股等","市值"],
      ["Nasdaq-100","Nasdaq 大型非金融企業","修正市值"]]));
  }
  function finances(root,fund){
    const [row,out]=lab(root,"合成例 · 新台幣");
    const choice=control(row,fund?"每單位配息":"普通股可分配淨利",fund?[[3,"3 元"],[0,"不配息"]]:[[120,"120 元"],[-40,"虧損 40 元"]],"earnings");
    function draw(){
      const n=+choice.value;
      out.replaceChildren(...(fund?[p("期初 100，期末 97，含配息報酬 "+num(n-3)+"%。若同期指數含息報酬 1%，追蹤差異 "+num(n-4)+" 個百分點。"),
        p("兩基金各只持有甲與乙，比重分別為 60／40 與 30／70。已知重疊 30% ＋ 40% ＝ 70%。")]:
        [p("加權平均 20 股，EPS ＝ 淨利 ÷ 股數 ＝ "+num(n/20)+" 元。市價 60 元，PE ＝ 市價 ÷ EPS，"+(n>0?"為 "+num(1200/n)+" 倍。":"虧損時不作倍數比較。")),
        p("期末每股淨值 30 元，PB ＝ 60 ÷ 30 ＝ 2 倍。平均權益 600 元，ROE ＝ "+num(n/6)+"%。")]));
    }
    row.onchange=draw;draw();
  }
  function stress(root,performance){
    const [row,out]=lab(root,performance?"合成交易 · 10 筆，單位為元":"壓力假設 · 新台幣，未投入部分為現金");
    const inputs=(performance?[["獲利筆數",8,0,10],["平均獲利",10,0,10000],["平均損失",50,0,10000],["每筆成本",1,0,10000]]:
      [["本金",100,1,1e9],["持倉 %",100,0,100],["部位跌幅 %",20,0,100],["外幣貶值 %",0,0,100]])
      .map((args,i)=>field(row,...args,"stress-"+i));
    function draw(){
      if(inputs.some(x=>x.value===""||!x.validity.valid)){out.replaceChildren(p("請檢查每欄的整數與範圍。"));return;}
      const [a,b,c,d]=inputs.map(x=>x.valueAsNumber);
      if(performance){
        out.replaceChildren(p("勝率 "+a*10+"%　淨損益 "+num(a*b-(10-a)*c-10*d)+" 元","ac-result"),
          p(a+" × "+b+" − "+(10-a)+" × "+c+" − 10 × "+d+"。滑價是預期價與實際成交價的差距，本例合併費稅計入成本。"),
          p("回測在歷史資料試算。保留集須未用於探索或調參。正式預測先登記再結算，本版同組至少 40 筆不重疊共同樣本才排名。情境區間及權重都不等於發生機率。"));
      }else{
        const lost=b/100*(1-(1-c/100)*(1-d/100));
        out.replaceChildren(p("損失 "+num(a*lost)+" 元　剩餘 "+num(a*(1-lost))+" 元　回撤 "+num(100*lost)+"%","ac-result"),
          p("回到原本金需 "+(lost===1?"重新投入，原部位已歸零。":"上漲 "+num(100*lost/(1-lost))+"%。")),
          p("組合損失率 ＝ 持倉比重 × [1 −（1 − 跌幅）×（1 − 外幣貶幅）]。假設起點為高點，未計費稅。"));
      }
    }
    row.oninput=draw;draw();
  }
  function strategy(root,key){
    const [,premise,need,rule,failure]=syllabus.strategies[key];
    root.append(p("假設 · "+premise),lines(["適用標的與資料門檻","進場與退出"],[[need,rule]]),p("失效案例 · "+failure,"quality-warn"));
    const [row,out]=lab(root,"練習設定 · 僅在記憶體試算");
    const allocation=field(row,"目標配置 %",60,1,100,"allocation");
    const slip=field(row,"滑價 bps",5,0,100,"slip");
    const volume=control(row,"每日股數",[[100000,"正常量 10 萬"],[100,"低量 100"],[0,"零成交量"]],"volume");
    const submit=button("帶入設定並試算",async()=>{
      for(const f of [allocation,slip]){
        f.required=true;if(!f.reportValidity())return;
      }
      submit.disabled=true;
      const params={op:"practice",strategy:key,allocation:allocation.valueAsNumber,slip:slip.valueAsNumber,volume:+volume.value};
      try{
        const doc=await request("/api/academy",params);
        const records=doc.orders.map(r=>{
          const f=doc.fills.find(v=>v.order===r.id);
          return [r.signal,r.reason,r.date,r.side==="buy"?"買":"賣",r.qty+"／"+r.filled,
            f?.price||"—",f?[f.fee,f.tax,f.slippage].join("／"):"—",r.status+" "+(r.constraint||"")];
        });
        out.replaceChildren(p("配置 "+params.allocation+"% · 滑價 "+params.slip+" bps · 日量 "+num(params.volume)+" 股 · "+records.length+" 筆委託"),
          lines(["收盤訊號日","理由","執行日","方向","委託／成交股數","成交價","費／稅／滑價","狀態與原因"],records));
        for(const r of doc.skipped)out.append(p(r.date+" · 略過 · "+r.reason));
        if(!records.length)out.append(p("無符合條件的委託。"));
      }catch(e){out.replaceChildren(p(e.message,"quality-warn"));}
      finally{submit.disabled=false;}
    });
    submit.id="ac-run";row.append(submit);
    const desc=p("合成台股 60 個交易日。初始 10 萬元，每月 10 日排定入金 1 萬元。收盤判斷，次一交易日開盤撮合，最多用前日量 10%。假設雙邊各 10 bps、最低 1 元，賣出稅 30 bps，1 bps 為 0.01%。這些費率只供練習。");
    row.before(desc);
    if(!["hold","dca","drip","ma","rsi","macd","bands","momentum"].includes(key))
      row.before(p("本例直接輸入每 8 日切換的合成條件，示範部位和成交規則。未抓取財報、新聞或訓練模型。","quality-warn"));
  }
  function lesson(key){
    const s=syllabus.strategies[key];
    if(!s)return syllabus.lessons[key];
    return ["38.6",s[0],"backtest",["bt","ed"],s[1],s[4],
      ...syllabus.checks[key]];
  }
  function quiz(root,key,data){
    const box=node("section",undefined,"ac-quiz"),feedback=p("");
    feedback.setAttribute("role","status");
    box.append(node("h3","驗證你的判斷"),p(data[6]));
    const example=syllabus.examples[key]||syllabus.strategies[key]?.[4];
    let missed=false;
    const choices=[7,8];
    if(Math.random()<.5)choices.reverse();
    for(const i of choices){
      const b=button(data[i],()=>{
        const correct=i===7;
        feedback.textContent=(correct?"判斷正確。":"錯因　")+data[9]+"　反例　"+example;
        feedback.className=correct?"ac-result":"quality-warn";
        if(correct){
          completed.add(key);
          if(!missed)wrong.delete(key);
        }else{wrong.add(key);missed=true;}
        if(missed)feedback.textContent+=" 已加入待重練，重新開課並首次答對即可移除。";
        learning.persist();list();
      },"secondary");
      b.dataset.answer=String(i);box.append(b);
    }
    box.append(feedback);root.append(box);
    root.append(button("重練本課",()=>{show(key);el("lesson").querySelector(".ac-quiz").scrollIntoView({block:"center"});},"quiet"));
  }
  async function proof(root,key,item){
    if(!item)return;
    const detail=node("details"),body=node("div");
    detail.append(node("summary","對照同版研究 · "+item.key+" · "+item.stamp),body);root.append(detail);
    if(!read)read=request("/api/academy",{op:"evidence",key:item.key,stamp:item.stamp});
    try{
      const data=await read;
      if(data.key!==item.key||data.stamp!==item.stamp)throw Error("快照不相符");
      body.append(p(data.type+" · 研究日 "+data.date+" · 報告雜湊 "+data.fingerprint.slice(0,12)),link(item,"開啟同版報告 ↗"));
      if(key==="candle"){
        const b=data.bar;
        body.append(p(b?b.date+" · "+(data.type==="指數"?"點":data.currency)+"　開 "+b.open+"　高 "+b.high+"　低 "+b.low+"　收 "+b.close+"　量 "+num(b.volume):
          "該版缺少可核對的完整報價日與開高低收，略過實例。"));
      }
      const titles=key==="fund"?["追蹤指數","追蹤品質","可識別持股權重","年度總費用率"]:
        key==="stock"?["基本面成長","估值位置"]:key==="risk"?["最大回撤","年化下行波動"]:["最近收盤","目前趨勢"];
      const cards=data.cards.filter(c=>titles.includes(c.title));
      if(cards.length)body.append(lines(["研究項目","同版數值","依據"],cards.map(c=>[c.title,c.value,c.note])));
      else body.append(p("此快照沒有本課適用的資料。"));
      if(!data.sources.length)body.append(p("缺少可核對發布日期的原始連結。"));
      for(const r of data.sources){
        const name=({revenue:"營收",eps:"每股盈餘",cashflow:"現金流",equity:"權益"})[r.name]||r.name;
        body.append(link(r,name+" · "+(r.period||"期間未載")+" · 發布 "+r.date+" ↗"));
      }
    }catch(e){body.append(p("無法核對同版來源。"+e.message,"quality-warn"));}
  }
  function show(key){
    current=key;
    const data=lesson(key),root=el("lesson"),name=node("h2",data[1]);
    name.id="ac-name";name.tabIndex=-1;
    const number=syllabus.strategies[key]?Object.keys(syllabus.strategies).indexOf(key)+1:null;
    const version="適用 v"+syllabus.version+"　複核 "+syllabus.review;
    root.replaceChildren(node("small","PHASE "+data[0]+(number?"　策略 "+number+" / 15":"")+"　·　"+version),name);
    if(dialog.dataset.version!==syllabus.version)root.append(p("教材與目前服務版本不同，請先複核公式及規則。","quality-warn"));
    const star=button("",()=>{
      if(saved.has(key))saved.delete(key);else saved.add(key);
      updateStar();learning.persist();list();
    },"secondary ac-star");
    function updateStar(){star.textContent=saved.has(key)?"★ 已收藏":"☆ 收藏";star.setAttribute("aria-pressed",String(saved.has(key)));}
    updateStar();name.before(star);
    if(number)strategy(root,key);
    else{
      root.append(p(data[4]),p(data[5]));
      const draw={candle,indicator,index,stock:r=>finances(r,false),fund:r=>finances(r,true),risk:r=>stress(r,false),performance:r=>stress(r,true)};
      if(draw[key])draw[key](root);else classroom.show(key,root,lab,control);
    }
    quiz(root,key,data);
    if(!data[0].startsWith("39."))proof(root,key,context);
    const refs=node("footer");
    refs.append(node("small","教材來源 · 開啟外部原文需要網路"));
    for(const id of data[3]){
      const [label,url]=syllabus.sources[id];
      const a=node("a",label+" ↗");a.href=url;a.target="_blank";a.rel="noopener noreferrer";refs.append(a);
    }
    if(number||key==="indicator")refs.append(node("small","規則依據 · quantpilot/quant/strategies 與 execution，"+version));
    root.append(refs);
    const next=lessonIds[(lessonIds.indexOf(key)+1)%lessonIds.length];
    root.append(button("下一課 · "+lesson(next)[1]+" →",()=>{el("search").value="";show(next);}));
    list();root.scrollTop=0;name.focus({preventScroll:true});
    el("list").querySelector('[aria-current="true"]')?.scrollIntoView({block:"nearest"});
  }
  function list(){
    const input=el("search"),target=el("list");
    const norm=s=>s.normalize("NFKC").toLowerCase().replace(/\s/g,"");
    const word=norm(input.value);
    const aliases={indicator:"MA 均線 RSI MACD 布林通道 動能 成交量 暖機 EMA",index:"加權 櫃買 台灣50 臺灣50 S&P500 道瓊 Nasdaq 綜合 Nasdaq-100 含息",
      stock:"EPS 每股盈餘 PE PB ROE 自由現金流 FCF 本益比 股價淨值比",fund:"ETF 費用 淨值 折溢價 配息 重疊 追蹤誤差",performance:"夏普 勝率 樣本外 滑價 存活者偏差 保留集 情境 正式結算"};
    const filter=el("filter"),selected=filter.value;
    for(const [i,count] of [lessonIds.length,saved.size,wrong.size,lessonIds.length-completed.size].entries())
      filter.options[i].textContent=["全部課程","我的收藏","錯題重練","尚未完成"][i]+" · "+count;
    const accept=k=>selected==="saved"?saved.has(k):selected==="wrong"?wrong.has(k):selected==="new"?!completed.has(k):true;
    target.replaceChildren();
    for(const [route,keys] of Object.entries(syllabus.paths)){
      const matches=keys.filter(k=>accept(k)&&norm([k,route,...lesson(k),...(syllabus.strategies[k]||[]),aliases[k]||""].join(" ")).includes(word));
      if(!matches.length)continue;
      target.append(node("h3",route+"　"+keys.filter(k=>completed.has(k)).length+" / "+keys.length));
      for(const k of matches){
        const b=button((completed.has(k)?"✓　":"")+lesson(k)[1],()=>show(k),"quiet");
        b.dataset.course=k;b.setAttribute("aria-current",String(k===current));target.append(b);
      }
    }
    if(!target.children.length)target.append(p("找不到課程，試試「回撤」或「RSI」。"));
    el("progress").textContent="已完成 "+completed.size+" / "+lessonIds.length;
  }
  async function open(key,item=researchContext.current()){
    context=item;read=null;
    el("search").value="";el("filter").value="all";
    if(!dialog.open)dialog.showModal();
    if(key==="asset"){
      const kind=item?.latest?.type;
      if(!kind&&item){
        const pending=request("/api/academy",{op:"evidence",key:item.key,stamp:item.stamp});
        read=pending;
        el("list").replaceChildren();
        el("lesson").replaceChildren(p("正在核對快照…"));
        const data=await pending.catch(()=>null);
        if(read!==pending||!dialog.open)return;
        key=data?.type==="ETF"?"fund":data?.type==="指數"?"index":"stock";
      }else key=kind==="ETF"?"fund":kind==="指數"?"index":"stock";
    }
    show(lessonIds.includes(key)?key:"candle");
  }
  function init(){
    learning.init();
    const filter=el("filter");
    for(const k of ["all","saved","wrong","new"])filter.append(new Option(k,k));
    filter.onchange=list;
    el("notebook").onclick=()=>learning.panel(el("lesson"),id=>lesson(id)[1],id=>open(id,context),()=>open(current,context));
    let returnTo;
    dialog.onclose=()=>{if(!dialog.open)read=null;};
    $("guide").addEventListener("close",()=>{returnTo=null;});
    $("academy-open").disabled=false;
    $("academy-open").onclick=()=>open(current||lessonIds.find(k=>!completed.has(k))||"candle");
    el("close").onclick=()=>dialog.close();
    el("guide").onclick=()=>{
      const topic=lesson(current||"candle")[2];
      returnTo={topic,current,context};
      dialog.close();openGuide(topic);
    };
    $("guide-academy").onclick=()=>{
      const key=guideTopics.find(t=>t.title===$("guide-topic").textContent)?.key;
      const prior=returnTo;
      $("guide").close();
      if(prior?.topic===key){open(prior.current,prior.context);return;}
      open(({tracking:"performance",backtest:"hold",dashboard:"index",events:"verify",decision:"asset","ETF 結構":"fund"})[key]||"candle");
    };
    el("search").oninput=list;
    el("search").onkeydown=e=>{
      if(e.isComposing)return;
      const b=el("list").querySelector("button");
      if(b&&e.key==="Enter"){e.preventDefault();b.click();}
      if(b&&e.key==="ArrowDown"){e.preventDefault();b.focus();}
    };
    el("reset").onclick=()=>{
      if(confirm("清除此環境的學習進度、收藏、錯題及判斷日誌？")&&learning.reset())open(current,context);
    };
    for(const b of document.querySelectorAll("[data-lesson]")){
      b.onclick=()=>{
        let key=b.dataset.lesson;
        if(key==="strategy")key=document.querySelector('#bt-fields [name="strategy"]:checked')?.value||"hold";
        if(key==="chart"){
          const id=Number($("db-chart").value);
          key=({1:"candle",2:$("db-strategy")?.value||"hold",4:"index",5:"risk",8:"verify",9:"supply",10:"verify",17:"risk"})[id]||"performance";
        }
        open(key);
      };
    }
    for(const input of document.querySelectorAll('.bt-strategies input[name="strategy"]')){
      const b=button("怎麼看？",e=>{e.preventDefault();open(input.value);},"quiet ac-help");
      b.setAttribute("aria-label",lesson(input.value)[1]+"怎麼看");
      const label=input.parentElement,wrap=node("div",undefined,"ac-strategy");
      label.replaceWith(wrap);wrap.append(label,b);
    }
  }
  return {init,open};
})();
