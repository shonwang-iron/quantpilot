"use strict";
// One disclosure format for the interactive board and the standalone report.
const chartNames={"歷史股價走勢":"Historical price","未來股價三情境":"Three price scenarios","股價預測不確定性區間":"Scenario bands",
  "營收及 EPS 成長趨勢":"Revenue and EPS growth","歷史本益比及估值區間":"Historical P/E bands",
  "產業成長趨勢":"Industry growth","產業上下游供應鏈關聯":"Supply chain","正向、中性、負向情緒占比":"Sentiment mix",
  "市場情緒與股價對照":"Sentiment and price","新聞事件與股價時間軸":"News and price timeline",
  "個股與競爭對手比較":"Peer comparison","投資風險雷達":"Investment risk radar","未來重大事件時間軸":"Upcoming events",
  "日 K 線與成交量":"Candlesticks and volume","月度報酬熱圖":"Monthly returns","收盤價走勢":"Closing price",
  "技術與風險共用時間軸":"Technical indicators and risk","熱門議題":"Popular topics","評分維度":"Score breakdown",
  "議題情緒熱圖":"Sentiment by topic","市場情緒占比":"Sentiment mix","同版研究趨勢":"Score history"};
const chartTopics=[
  [/多策略排名/,"Strategy ranking","比較同口徑成本後績效","選參及短期結果可能誤導","限同一次回測與相同入金條件","本機回測帳本",0],
  [/預測模型排名/,"Forecast ranking","比較相同日期的樣本外誤差與方向命中率","短樣本或市場變化可能改變名次","僅採共同獨立測試，不代表正式預測績效","本機交易日重播",0],
  [/事件前後異常報酬/,"Event study","比較實際與事前模型預期報酬","事件重疊與同期財報可能混淆結果","無法推論因果，未扣成本","快照日線與控制序列",0],
  [/產業景氣與股價/,"Industry cycle","觀察產業營收變化與價格時序","發布延遲與修訂影響解讀","公開時點僅供描述","產業序列與快照行情",0],
  [/情緒與股價/,"Sentiment and price","觀察討論與價格的相對時間","來源集中與取樣偏差","情緒不能直接推論價格","公開新聞與快照行情",0],
  [/預測與實際/,"Predicted vs realized","比較預測與實際報酬","基準模型可能落後市場","區分歷史重播與正式結算","本機凍結紀錄",0],
  [/預測誤差變化/,"Forecast errors","觀察高估與低估情形","過往誤差可能無法延續","誤差採百分點","本機日線",0],
  [/三情境報酬區間/,"Historical scenarios","比較三種報酬範圍","極端損失可能超過分位帶","情境未分配機率","本機日線",0],
  [/蒙地卡羅扇形圖/,"Monte Carlo fan","檢視分位帶隨期限拓寬或收窄","未觀測的結構變化可能被低估","模擬分位未校準","本機日線",0],
  [/月／年報酬熱圖/,"Period returns","比較不同月份與年度的策略報酬","部分年度不可直接比較","按實際可見日期複利","本機回測帳本",0],
  [/日報酬分布/,"Daily returns","查看報酬集中與尾端損失","極端損失樣本可能稀少","已扣除外部入金","本機回測帳本",0],
  [/參數敏感度熱圖/,"Parameter sensitivity","檢查鄰近參數是否穩定","只看最佳組合會高估效果","無效候選保留缺值","本機參數試驗",0],
  [/樣本內外比較/,"Out-of-sample comparison","核對前推報酬與基準差異","驗證折數少且可能相依","各折重設帳戶","本機逐折試驗",0],
  [/收盤訊號與開盤成交/,"Signals and fills","核對決策與最早成交日及實際模擬價格","跳空、成交量與成本可能使委託未能完全成交","日線無法還原盤中撮合順序","凍結日線與離線帳本",0],
  [/策略與基準淨值/,"Portfolio and benchmark equity","在相同入金條件下比較淨值與投入本金","期末權益同時受到入金及市場變化影響","比較報酬請另看時間加權曲線","離線交易帳本",0],
  [/回撤曲線/,"Drawdown","衡量時間加權淨值相對過去高點的跌幅","下次回撤可能超出歷史紀錄","以每日收盤估值","離線交易帳本",0],
  [/營收成長 ×|EPS ×|DCF|敏感度|扇形|試算/,"Sensitivity analysis","看假設改變對估值與期末價格的影響","成長、獲利率及估值可能同時變動","本機假設試算，未經機率校準","使用者假設與快照資料",0],
  [/模擬|等值分布/,"Simulation","檢視歷史重抽下的可能分布","未發生過的衝擊可能被低估","模擬百分位沒有經過校準","歷史還原行情及本機模擬",0],
  [/預測減|到期|驗證|三層/,"Forecast evaluation","比較預測與實際結果","樣本不足會使誤差不穩定","僅比較同期間與同模型版本","本機預測紀錄與歷史行情",0],
  [/情境|預測|不確定性/,"Price scenarios","比較不同情境的價格範圍","假設失效時可能超出上下界","假設範圍不代表發生機率","快照情境模型與收盤價",11],
  [/評分|同版/,"Research score","檢查評分優勢與未評項目","權重及缺項會影響可比較性","限同版本比較，分數不代表上漲機率","快照評分規則與各維度證據",0],
  [/相關|關聯矩陣/,"Correlation matrix","比較已配對資料的連動程度","樣本期間改變可能使關聯逆轉","相關性無法證明因果關係","本機配對觀測",0],
  [/風險雷達|連續期間|分布|年化波動|壓力測試/,"Risk exposure","比較波動或下行衝擊","尾端事件可能超過樣本範圍","未覆蓋所有市場狀態","研究風險項目或歷史行情",13],
  [/事件|新聞|情緒|議題|討論/,"News and sentiment","辨識討論方向與事件密度","來源集中或傳聞可能扭曲解讀","公開樣本不代表整體市場，情緒無法直接預測報酬","本機去重事件與原始報導",5],
  [/評級|目標價|市場預期/,"Analyst views","檢視分析師觀點變化","評級量尺及目標期間可能不同","只比較同來源及同口徑資料","分析師序列與逐期來源",4],
  [/同業|競爭|相對|共同交易/,"Peer comparison","對照同業表現與相對位置","樣本選擇可能造成偏差","限可比較期間、單位與幣別","同業資料與配對快照",9],
  [/基金產業權重/,"Sector weights","核對基金產業集中程度","未分類持股可能使產業集中度被低估","僅列有分類的部位","發行商持股與產業對照",0],
  [/產業|供應鏈|總經|生產|需求|庫存|市占|指標|共同月份/,"Industry indicators","追蹤產業與供需變化","資料可能延遲或事後修訂","不同口徑不可直接推算個股獲利","產業及總經觀測，逐期來源見明細",7],
  [/持股|權重|集中|基金|資產規模|申贖|折溢|追蹤|含息|地區/,"Fund structure","檢查已揭露部位與追蹤表現","揭露不全可能低估集中程度","只涵蓋有來源的資料期，未推估缺漏部位","發行商揭露或有來源的本機補充",0],
  [/營收|EPS|毛利|利益|現金|股息|負債|資本支出|利潤|獲利|股利|ROE|ROIC/,"Financial results","比較同口徑財務表現","一次性損益可能影響成長率","資料期與發布日可能不同","快照財報及原始申報",6],
  [/估值|本益比|倍數|淨值比/,"Valuation","檢視歷史估值位置","獲利轉折可能使倍數失真","歷史倍數不保證未來估值","本機估值模型與月末資料",11],
  [/報酬|績效/,"Investment returns","衡量指定期間的漲跌幅度","缺日、未結束期間會影響比較","過往報酬不保證未來表現","歷史行情，依圖示報酬口徑",2],
  [/法人|淨額|籌碼|累積|融資|融券|外資/,"Capital flows","檢視資金方向與累積量","缺日可能扭曲資金趨勢","僅計有觀測的交易日","快照籌碼與量價資料",10],
  [/收盤|股價|技術|日 K|成交量|OBV|點位/,"Price and volume","觀察價格、成交或技術趨勢","短期波動可能受事件及流動性影響","技術訊號不宜單獨判定長期價值","歷史行情",10],
  [/.*/,"Research series","核對當期數值及可比觀測","樣本及量尺可能改變","限同口徑觀測，資料缺口不補零","研究快照及本節來源",0]
];

function chartObservation(rows,get=r=>r.value,unit=""){
  const now=rows.at(-1),prev=rows.at(-2),value=now&&get(now),before=prev&&get(prev);
  const fmt=v=>v.toLocaleString("zh-TW",{maximumFractionDigits:4});
  const result={latest:Number.isFinite(value)?fmt(value)+unit:"末期無有效觀測",asof:now?.date};
  if(Number.isFinite(value)&&Number.isFinite(before)){
    const delta=value-before;
    result.trend=delta>0?"較前筆增加":delta<0?"較前筆減少":"與前筆相同";
    result.change=(prev.date||"前筆")+" 至 "+(now.date||"末筆")+" · "+(delta>0?"+":"")+fmt(delta)+(unit==="%"?" 個百分點":unit);
  }
  return result;
}

function chartBrief(root,title,meta={}){
  const [,topic,purpose,risk,limit,source,section]=chartTopics.find(([re])=>re.test(title));
  const english=chartNames[title]||topic;
  const node=(tag,text)=>{const el=document.createElement(tag);el.textContent=text;return el;};
  const box=node("details",""),list=node("dl","");
  box.className="chart-brief";
  const summary=node("summary","圖表說明 · "+title.split("，")[0]+" / "+english);
  if(meta.trend&&meta.change&&meta.asof){
    const note=node("p","最近一筆"+meta.trend+"。"+risk+"。");
    note.className="chart-takeaway";root.append(note);
  }
  box.append(summary,list);root.append(box);
  function fill(){
    const context=meta.context||box.closest(".research-board")?.chartContext||{};
    const claim=meta.ai||context.ai?.[section];
    const asof=meta.asof||context.date;
    const fields=[
      ["圖表名稱",title+" / "+english],["分析目的",purpose],
      ["實際數據圖表",meta.scope||(section===0&&/假設|試算|模擬|敏感度|DCF|EPS ×/.test(title)?"假設試算，非實際結果":"見上圖及資料標示")],
      ["最新關鍵數值",meta.latest||"無單一代表值，請按圖例逐項查看"],
      ["趨勢方向",meta.trend||"缺少可比前期或非時間序列"],
      ["重要變化",meta.change||"未計算跨期差異"],
      ["AI 重點解讀",claim?"同主題研究摘要 · "+claim:"本快照沒有可引用的對應 AI 解讀"],
      ["潛在風險",risk],["資料來源",meta.source||context.sources?.[section]||source],
      ["資料更新日期",(meta.asof?"資料期 ":"研究日 ")+(asof||"未記錄")+(meta.asof&&context.date?" · 研究日 "+context.date:"")],
      ["分析限制",meta.limit||limit]
    ];
    list.replaceChildren();
    for(const [key,value] of fields)list.append(node("dt",key),node("dd",value));
  }
  fill();
  box.addEventListener("toggle",()=>{if(box.open)fill();});
  return box;
}
