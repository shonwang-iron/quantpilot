"use strict";

const classroom=(()=>{
  const post=(op,args={})=>request("/api/academy",{op,...args});
  const p=(s,cls="")=>element("p",s,cls);
  function supply(root,lab,control){
    const [row,out]=lab(root,"拆解需求與資金 · 合成季度案例");
    const scene=control(row,"下游情境",[["slow","庫存堆積"],["restock","需求回升"],["short","供料吃緊"]],"supply");
    function draw(){
      const [shipment,inv,cost,sales,foreign,fund,dealer,why]={
        slow:[12,90,135,-6,120,-40,30,"進貨增加、銷售下滑，可能被動積庫。查退貨和跌價損失。"],
        restock:[8,75,150,12,-180,90,10,"銷售回升且庫存天數穩定，可能主動補庫。查後續訂單和售價。"],
        short:[-12,42,126,3,30,50,-90,"庫存天數縮短也可能來自缺料。核對交期和缺貨率。"]
      }[scene.value];
      const flow=element("div",undefined,"ac-chain");
      for(const [name,value] of [["上游 · 出貨季增",shipment+"%"],["中游 · 庫存天數",num(inv/cost*90)+" 天"],["下游 · 銷量季增",sales+"%"]]){
        const card=element("div");card.append(element("small",name),element("strong",value));flow.append(card);
      }
      out.replaceChildren(flow,p("上季 45 天。本季平均庫存 "+inv+" 百萬元 ÷ 銷貨成本 "+cost+" 百萬元 × 90 天。"),
        p(why,"ac-result"),modelTable(["同一交易日 · 淨買賣股數","外陸資","投信","自營商","合計"],
          [["千股",foreign,fund,dealer,foreign+fund+dealer]]),
        p("單日籌碼和季度需求期間不同。沒有成交金額、申贖及避險明細，無法推算現金流或持有動機。"));
    }
    scene.onchange=draw;draw();
  }

  function verify(root,lab,control){
    const [row,out]=lab(root,"同一事件的查證台 · 虛構案例，台北時間");
    const time=control(row,"可用截至",[["0","4/08 收盤"],["1","4/08 18:00"],["2","4/09 09:30"]],"asof");
    const filter=control(row,"證據處理",[["0","列出原始訊息"],["1","合併轉載"]],"dedup");
    const items=[
      [0,"4/08 12:10","匿名討論","傳聞 · 待證","據說停工一週","負"],
      [1,"4/08 16:30","甲廠公告 A","原始公告 · 高","4/08 上午例行停機兩小時","中"],
      [1,"4/08 17:00","乙報引述 A","轉載 · 同源","重刊停機兩小時","中"],
      [2,"4/09 08:10","丙站引述 A","轉載 · 同源","轉述甲廠原文","中"],
      [2,"4/09 09:00","研究筆記","推論 · 待驗","備援產線或可補回產量","正"]
    ];
    function draw(){
      const seen=items.filter(r=>r[0]<=+time.value),unique=seen.filter(r=>!r[3].startsWith("轉載"));
      const rows=+filter.value?unique:seen;
      out.replaceChildren(p("事件日 4/08。收盤後才可用的消息不能提前計入。"),
        modelTable(["可用時間","來源","類型與可信度","摘要","語氣"],rows.map(r=>r.slice(1))),
        p("原始 "+seen.length+" 則 · 重複 "+(seen.length-unique.length)+" 則 · 去重後 "+unique.length+" 則","ac-result"),
        p("語氣樣本含不同類型的文字，不代表獨立證據。"+["正","中","負"].map(v=>v+"向 "+unique.filter(r=>r[5]===v).length).join(" · ")),
        p(+time.value?"文件 A 只證實停機時間，沒有證實一週停工或營收影響。":"尚無可核對的公告，不能把匿名討論當成事實。"),
        p("未採樣其他社群、外語媒體與未發文者。單一事件無法估計情緒與報酬的相關性。"));
    }
    time.onchange=filter.onchange=draw;draw();
  }

  function macro(root,lab,control){
    const [row,out]=lab(root,"公布時點挑戰 · 合成資料，時間為 UTC");
    const name=control(row,"市場變數",[["cpi","物價 CPI"],["pmi","景氣 PMI"],["rate","政策利率"],
      ["curve","殖利率曲線"],["fx","匯率"],["vix","波動 VIX"]],"macro");
    let serial=0;
    async function draw(){
      const id=++serial;out.replaceChildren(p("讀取當時版本…"));
      try{
        const r=await post("macro",{name:name.value});if(id!==serial)return;
        const panel=element("div",undefined,"row"),answer=element("div");
        out.replaceChildren(p(r.name+" · "+r.frequency+"資料 · "+r.period+" · 公布 "+r.at),
          modelTable(["單位","前值","事前預期","首次公布"],[[r.unit,r.previous,r.expected,r.actual]]),
          p("當時公布值相對事前預期如何？"),panel,answer);
        for(const choice of ["高於","等於","低於"]){
          const b=button(choice,async()=>{
            for(const child of panel.children)child.disabled=true;
            try{
              const doc=await post("grade",{ticket:r.ticket,choice});
              const unit=r.unit==="%"?"個百分點":r.unit;
              answer.append(p((doc.correct?"判斷正確":"請重看比較基準")+" · "+doc.answer+"預期 · 差額 "+doc.difference+" "+unit,doc.correct?"ac-result":"quality-warn"),
                p(doc.why),p(doc.revision?"作答後複核 · "+doc.revision.at+" 修訂為 "+doc.revision.actual+" "+r.unit+"，本題仍按首次值評分。":"本例沒有後續修訂。"),
                button("重新判讀",draw));
            }catch(e){answer.append(p(e.message,"quality-warn"),button("重新載入",draw));}
          });
          b.dataset.macro=choice;panel.append(b);
        }
      }catch(e){if(id===serial)out.replaceChildren(p(e.message,"quality-warn"));}
    }
    name.onchange=draw;draw();
  }

  function chart(rows,currency){
    const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
    svg.setAttribute("viewBox","0 0 760 235");svg.setAttribute("role","img");
    svg.setAttribute("aria-label","已知日 K，紅漲綠跌，下方列出同一範圍數值");
    function mark(type,attrs,label){
      const v=document.createElementNS(svg.namespaceURI,type);
      for(const [k,a] of Object.entries(attrs))v.setAttribute(k,a);
      if(label!==undefined)v.textContent=label;svg.append(v);
    }
    const min=Math.min(...rows.map(b=>b.low)),max=Math.max(...rows.map(b=>b.high));
    const y=v=>min===max?105:190-165*(v-min)/(max-min);
    const step=660/rows.length;
    for(const v of new Set([min,(max+min)/2,max])){
      mark("line",{x1:12,x2:676,y1:y(v),y2:y(v),stroke:"var(--line)"});
      mark("text",{x:684,y:y(v)+4,fill:"var(--muted)"},num(v));
    }
    rows.forEach((b,i)=>{
      const x=12+step*(i+.5),color=b.close===b.open?"var(--muted)":b.close>b.open?"var(--negative)":"var(--positive)";
      mark("line",{x1:x,x2:x,y1:y(b.high),y2:y(b.low),stroke:color,"stroke-width":2});
      mark("rect",{x:x-step*.27,width:step*.54,y:y(Math.max(b.open,b.close)),height:Math.max(2,Math.abs(y(b.open)-y(b.close))),fill:color});
      if(!i||i===rows.length-1||i===Math.floor(rows.length/2))
        mark("text",{x,y:218,"text-anchor":"middle",fill:"var(--muted)"},b.date.slice(5));
    });
    mark("text",{x:684,y:218,fill:"var(--muted)"},currency);
    return svg;
  }

  function tutor(ticket){
    const box=element("details"),out=element("div");
    box.append(element("summary","圖表助教 · 先看離線解說"),out);
    box.ontoggle=async()=>{
      if(!box.open||out.children.length)return;
      out.append(p("核對已揭示的兩根日 K…"));
      try{
        const d=await post("tutor-preview",{ticket});
        const more=element("details"),msg=p("");
        more.append(element("summary","選用雲端 AI · 查看本次外傳內容"),
          p("目的地 "+d.endpoint+"。不含標的名稱或日誌，日期與價格仍可能間接辨識標的。可能產生 API 費用。"),
          element("pre",d.body));
        out.replaceChildren(p("[教材] v"+d.version+" · "+d.lesson),p("[圖表] "+d.local,"ac-result"),
          element("small","內容 SHA-256　"+d.fingerprint),more);
        if(!d.available){more.append(p("未設定 OPENAI_API_KEY，僅提供離線解說。"));return;}
        const check=element("input"),label=element("label","我同意將上列內容傳給 OpenAI，僅限本次");
        check.type="checkbox";label.prepend(check);
        const send=button("送出本次解說請求",async()=>{
          if(!check.checked)return;
          send.disabled=check.disabled=true;msg.textContent="正在取得 AI 解說…";
          try{
            const r=await post("tutor-send",{ticket:d.ticket,fingerprint:d.fingerprint,consent:true});
            if(r.fingerprint!==d.fingerprint)throw Error("版本不符");
            msg.textContent="AI 解說 · 請逐句核對上方證據。"+r.explanation;
          }catch(e){msg.textContent=e.message;}
        });
        send.disabled=true;check.onchange=()=>{send.disabled=!check.checked;};more.append(label,send,msg);
      }catch(e){out.replaceChildren(p(e.message,"quality-warn"));}
    };
    return box;
  }

  function recap(out,doc){
    const panel=element("div",undefined,"row"),text=p("");
    text.setAttribute("role","status");
    out.append(element("h3","回合複盤"),p("依這 8 次判斷，僅看多時持有的價格報酬相較買進持有如何？"),panel,text,
      p("從「學習紀錄與備份」核對每次理由與結果。"));
    const answer=doc.excess>0?"較高":doc.excess<0?"較低":"相同";
    for(const option of ["較高","相同","較低"])panel.append(button(option,()=>{
      text.className=answer===option?"ac-result":"quality-warn";
      text.textContent=(answer===option?"正確。":"請看同期間差額。")+"本回合"+answer+"，差額 "+doc.excess+
        " 個百分點。即使方向多次正確，錯過一次大漲也可能落後。單回合無法證明策略有效。";
    }));
  }

  function replay(root,lab,control){
    const [row,out]=lab(root,"隱藏未來行情 · 每回合 8 次判斷");
    const run=control(row,"練習資料",[["demo","合成日 K · 隨機"]],"run-source");
    const status=p("");status.setAttribute("role","status");
    const start=button("開始新回合",async()=>{
      run.disabled=start.disabled=true;status.textContent="正在準備…";
      out.replaceChildren();
      try{render(await post("start",{run:run.value}));status.textContent="";}
      catch(e){status.textContent=e.message;}
      finally{run.disabled=start.disabled=false;}
    });
    start.id="ac-start";row.append(start,status);
    run.onchange=()=>{out.replaceChildren();status.textContent="按開始新回合載入選定資料。";};
    post("runs").then(rows=>{
      for(const r of rows)run.append(new Option(r.key+" · 已公開回測 "+r.run.slice(0,8),r.run));
      if(!rows.length)run.options[0].textContent+="（尚無回測）";
    }).catch(()=>{run.options[0].textContent+="（回測讀取失敗）";});
    out.append(p("僅抽取本機已公開的回測區間，沒有歷史資料也可用合成行情。每回合從 12 根開始，隱藏財報、事件、最新快照和後續走勢。"));
    function render(doc){
      const rows=doc.bars,b=rows.at(-1),detail=element("details");
      detail.append(element("summary","查看 "+rows.length+" 根已知日 K 明細"),
        modelTable(["交易日","開","高","低","收","量（股）"],rows.slice().reverse().map(v=>[v.date,...[v.open,v.high,v.low,v.close,v.volume].map(n=>n==null?"缺漏":num(n))])));
      out.replaceChildren(p(doc.name+" · 截至 "+b.date+" · "+doc.currency+" · 紅漲綠跌 · 已揭示 "+(rows.length-12)+" / 8","ac-result"),
        chart(rows,doc.currency),p("開 "+num(b.open)+"　高 "+num(b.high)+"　低 "+num(b.low)+"　收 "+num(b.close)+"　成交量 "+(b.volume==null?"缺漏":num(b.volume)+" 股")),
        detail,tutor(doc.ticket));
      if(doc.verdict)out.append(p(doc.verdict+" · 本根報酬 "+doc.change+"%","ac-result"),
        modelTable(["同期間累計","僅看多持有","買進持有","差額（百分點）"],[["價格報酬",doc.strategy+"%",doc.baseline+"%",doc.excess]]),
        p("教學假設以作答當根收盤計，僅看多時持有到下一根，看空及觀望持現金。未計交易摩擦，不代表可成交績效。"));
      if(doc.finished){recap(out,doc);return;}
      const form=element("div",undefined,"ac-picks");
      const pick=control(form,"下一根收盤相對本根",[["","請選擇"],["看多","看多"],["看空","看空"],["觀望","觀望"]],"choice");
      const fields={};
      for(const [id,label] of Object.entries({reason:"理由",risk:"風險",invalid:"失效條件"})){
        const input=element("input"),wrap=element("label",label);
        input.id="ac-"+id;input.maxLength=200;input.autocomplete="off";fields[id]=input;wrap.append(input);form.append(wrap);
      }
      const msg=p("看多或看空需填完三項，觀望可留空。");
      const step=button("記錄並揭示下一根",async()=>{
        const entry={choice:pick.value};
        for(const [k,input] of Object.entries(fields))entry[k]=input.value.trim();
        if(!entry.choice||entry.choice!=="觀望"&&(!entry.reason||!entry.risk||!entry.invalid)){
          msg.textContent="請先作答並填完三項，或選擇觀望。";msg.className="quality-warn";return;
        }
        step.disabled=start.disabled=run.disabled=true;
        try{
          const next=await post("step",{ticket:doc.ticket,...entry});
          if(!step.isConnected)return;
          learning.record({...entry,source:run.selectedOptions[0].text,date:b.date,at:new Date().toISOString(),
            result:next.verdict+" · "+next.bars.at(-1).date+" "+next.change+"% · 僅看多 "+next.strategy+"% · 持有累計 "+next.baseline+"%"});
          render(next);
        }catch(e){msg.textContent=e.message;step.disabled=false;}
        finally{run.disabled=start.disabled=false;}
      },"primary");
      step.id="ac-step";out.append(form,msg,step);
    }
  }
  return {show:(key,...args)=>({supply,verify,macro,replay})[key](...args)};
})();
