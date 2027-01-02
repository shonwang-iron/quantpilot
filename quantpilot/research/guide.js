"use strict";

// A destination only opens an existing view or control. Research always needs an explicit start.
const guideGroups=[
  ["開始使用",[
    {id:"start",title:"建立第一份研究",summary:"輸入股票、ETF 或指數的名稱或代號，建立一份可隨時回看的研究快照。",
      steps:["按「新增研究」，輸入 2330、0050、AAPL 或加權指數。","確認是否使用付費 AI，再按「開始研究」。執行期間可展開紀錄查看進度。","完成後在「研究總覽」切換標的，先核對行情日期，再查看走勢與評分。"],
      note:"預設使用公開資料。勾選 OpenAI API 可能產生費用。開啟表單不會發送研究請求。"},
    {id:"overview",title:"研究總覽",summary:"快速掌握最近一份研究的行情、風險與重要事件，並判斷資料是否需要更新。",
      steps:["按左上角選單按鈕展開或收合功能列。用 Tab 移動、Enter 展開群組或選取頁面。在側欄按 Esc 回到選單按鈕。","在總覽切換標的，核對頂端的快照行情日及資料版本。","選擇目前區塊跳轉，展開「本節事實」核對日期、單位和來源。捲動超過 300 像素可從右下角回到頂端。","按 ☆ 釘選功能。Alt + K 搜尋、Alt + J 選區塊、Alt + F 專注閱讀、Alt + T 回頂端。輸入時不攔截快捷鍵。","相同標的、快照與頁面可接續上次區塊。含指定條件的連結優先。","比較不同期間的報酬，往下對照技術圖與市場情緒。","按「重讀本機資料」讀取已儲存的結果。若需重新取得公開資料，按「線上更新」並確認標的。"],
      note:"畫面呈現研究時保存的快照。切換期間只會重畫本機資料，無法更新行情。"},
    {id:"health",title:"資料健康中心",target:".health",summary:"展開「資料補齊工作區」查看缺口、匯入範本、重試來源及凍結離線重播資料。",
      steps:["下載空白範本，填寫來源及數值後載入 JSON。預覽匯入並核對被取代的欄位，再儲存補充檔。","按「凍結目前資料」取得版本識別碼。命令列帳本僅供離線歷史模擬。","比對報價日、來源日線與實際採用日期。展開「資料版本與公司行動」檢視日曆、股息與分割。","有歷史缺日時，選日期並按「預覽補取」。核對還原因子與樣本變化，通過後可確認另存。","展開資料來源清單，查看受影響的分析與缺少的欄位。","若有「重新取得」按鈕，可單獨重試該來源。成功後到「研究報告」核對新快照。"],
      note:"官方收盤與日線無法對齊時，系統可能保留舊走勢並暫停新預測。空白或 N/A 表示資料不足或不適用。"},
    {id:"watch",title:"自選與批次",summary:"把常看的標的加入自選，一次更新多份研究。",
      steps:["輸入代號按「加入自選」，或在總覽按星號。","勾選標的，也可在額外代號欄以逗號或空格分隔代號。","核對清單與 AI 選項，按「開始批次研究」。完成後可只重試失敗項目。"],
      note:"批次 AI 與單檔 AI 分開設定。啟用後會逐檔計費，重大事件的補充研究也可能增加費用。"},
    {id:"archive",title:"研究報告",summary:"找回特定日期的完整報告，追溯當時的資料來源與判斷。",
      steps:["以名稱、代號或日期搜尋，依市場或報告類型篩選。","核對標的與時間，按「開啟報告」查看該版研究。","先讀研究摘要，再跳到關心的章節。報告末節列出來源與限制。"],
      note:"新報告有 16 節。舊報告沿用原有格式，重新研究會另存一份快照。"},
    {id:"compare",title:"歷史比較",summary:"對照同一標的的兩份研究，確認價格、財務、評分與重大事件有哪些變化。",
      steps:["選擇已有兩份以上報告的標的。","指定較早與較新的報告，核對行情日期和財報期間。","查看較新值減較早值的差異，必要時開啟兩份原始報告核對依據。"],
      note:"評分版本不同或未知時，只並列原值。若選單沒有標的，請先為同一標的完成第二次研究。"}
  ]],
  ["解讀研究總覽",[
    {id:"chart",title:"技術走勢與下行風險",target:".history-card",summary:"把 K 線、均線、成交量與風險指標放在同一條時間軸，對照價格變化與重要事件。",
      steps:["選擇 1 個月至 5 年的期間，核對圖上實際涵蓋的日期。","切到「整合技術圖」，開關 MA、RSI、MACD、KD、布林通道或回撤。","按「放大」並移動檢視區段。聚焦圖表後可用左右鍵逐日查看。"],
      note:"還原價考量配息或分割調整。資料不足時長均線會留空。事件標記以日期為準，未區分盤前與盤後。"},
    {id:"fundamentals",title:"基本面與估值",target:".profile-card",summary:"檢查獲利、現金流與估值是否同步變化。總覽會依股票、ETF 或指數切換內容。",
      steps:["選股票時，先比對相同財報期間的營收、EPS 與毛利率。","切換本益比 PE 或股價淨值比 PB，查看歷史估值位置。","選 ETF 時改看持股、產業集中度和追蹤品質。指數則查看可得的指數估值。"],
      note:"缺少完整持股時，已揭露部位不會放大到 100%。追蹤誤差需要至少 61 筆連續配對，基金與指數須分別標明幣別、含息口徑及來源。"},
    {id:"mood",title:"市場情緒與樣本",target:"#mood-panel",summary:"觀察新聞和討論的情緒方向，區分討論量增加與觀點改變。",
      steps:["先看「30 日樣本核對」的行情日、研究日和系統可用樣本，再切換 7、30、90 日。","先看有效樣本和來源分布，再看正向、中性、負向比例與情緒趨勢。","從事件連結核對原文，注意公告、媒體報導和傳聞的差別。"],
      note:"指數範圍為 −100 至 +100。有效樣本少於 5 筆會顯示未評估。討論熱度無法直接換算成上漲機率。"},
    {id:"models",title:"情境與模型比較",target:"#projection-panel",summary:"比較同一期間的樂觀、基準和悲觀情境，了解哪些假設會改變分析結論。",
      steps:["選擇 1、3、6、12 或 36 個月。","對照三種情境的報酬範圍、觸發條件與主要風險。","核對模型使用的價格或還原報酬口徑。想換假設時，另開「情境試算」。"],
      note:"情境範圍反映選定假設。若要查詢通過校準的統計區間，請到「樣本外驗證」。"},
    {id:"score",title:"綜合評分",target:"#score-panel",summary:"用雷達圖和分項依據找出優勢、風險，以及還缺哪些證據。",
      steps:["先讀評分版本和涵蓋率，再看各維度的分數與權重。","新版台股採七維、美股六維、ETF 九維，指數不評分。新增與批次研究可選 3、12、36 個月，首次預設 12 個月。","若有同版歷史報告，對照前次的分項變化和計算依據。"],
      note:"涵蓋率是已有資料可評估的權重。缺少必要項目時總分留空。研究分數不能換算成上漲機率。"}
  ]],
  ["進階研究",[
    {title:"籌碼與量價",summary:"把法人買賣超、持股比例與成交量放在一起，檢查價格變化是否有資金流支持。",
      steps:["選擇 7、30 或 90 天，先查看有效資料日數。","比對每日與累積買賣超，再查看外資持股、大戶持股及融資融券。","對照股價、成交量與 OBV。選 ETF 時也可查可用的申贖資料。"],
      note:"缺少的交易日不補零。持股與融資餘額屬於單日觀測，不能當成每日流量累加。"},
    {title:"產業與總經",summary:"比較產業供需、景氣循環與總體經濟指標，找出值得追查的同步變化。",
      steps:["挑選有資料的序列，核對單位和觀測月份。","查看趨勢和關聯熱圖，選取格子查閱配對樣本。","若缺少產業序列，展開「補充產業、籌碼、評級及基金資料」查看填寫方式。"],
      note:"產業週期需要最近連續三季的產業營收年增率。相關程度無法證明因果關係。"},
    {title:"議題與預期",summary:"找出最近最受關注的新聞主題，追蹤分析師評級與市場預期變化。",
      steps:["選取近 90 日事件六類或待核對項目，再比較不同期間的熱門議題與情緒熱圖。","選取熱圖格子，回看事件標題、分類方式與原始來源。","若有評級或市場預期序列，先核對機構、指標與目標年度，再比較變化。"],
      note:"評級與預期需要有來源的歷史資料。缺少資料時不能解讀成市場看法沒有改變。"},
    {title:"ETF 結構",summary:"追蹤基金持股集中度、資產規模、申贖、折溢價和追蹤誤差。",
      steps:["先在總覽切換至 ETF，例如 0050 或 SPY。","比較不同日期的持股及規模，核對已揭露權重。","查看申贖與折溢價，並核對指定追蹤指數、幣別及費用口徑。"],
      note:"此頁籤只在 ETF 顯示。部分歷史圖需累積多次研究，申贖額是單位變動乘淨值的估算。"},
    {title:"報酬日曆",summary:"按月、按年或用固定交易日視窗，觀察報酬分布和下跌集中在哪些時期。",
      steps:["月度熱圖採台股紅漲綠跌、美股綠漲紅跌。選取數值查看起迄日，展開圖表說明核對依據。","比較年度長條圖，確認當年資料截止日。","切換 20、60、120 或 252 個交易日查看滾動報酬。"],
      note:"最新月與年度只計算到最後一筆行情。缺月留空，指數採點位報酬。"},
    {title:"情境試算",summary:"調整價格、年化報酬與波動率，觀察不同假設如何改變未來情境扇形圖。",
      steps:["設定起始價格與試算月數，再調整年化報酬及波動率。","股票可測試營收成長、淨利率、EPS、PE 與 DCF。ETF 可套用已覆蓋成分股的獲利年增，並調整費用、集中度及匯率。","比較調整前後的結果，按「還原全部假設」回到初始值。"],
      note:"試算只影響目前頁面。它不會改寫研究、預測紀錄或正式投資論點。"}
  ]],
  ["驗證與風險",[
    {title:"預測實驗室",summary:"分開比較估值假設、歷史驗證、重抽樣與 AI 情境。",
      steps:["選擇 1、3、6、12 或 36 個月。","先核對實際行情截止日及單位，再比較三種情境的假設、價格範圍與失效條件。","統計預測另列保留測試樣本與誤差，完整校準請見樣本外驗證。"],
      note:"重抽樣路徑數不等於獨立實證筆數，估值權重不可解讀為發生機率。"},
    {title:"樣本外驗證",summary:"檢查過去預測的誤差，分開閱讀歷史回測和當時正式發布的到期預測。",
      steps:["先確認模型版本、報酬口徑及到期筆數。","切換期間，對照預測與實際結果。比較 MAE、RMSE 和零報酬基準，數值越小代表該樣本誤差越小。","查看各期校準結果，分辨樣本不足和覆蓋率未過關。"],
      note:"每期先取 39 筆校準，另需至少 40 筆測試。50%、80%、95% 三層都通過才顯示區間。舊快照試算不回填正式預測。"},
    {title:"蒙地卡羅",summary:"在歷史報酬特性延續的假設下，觀察不同期間可能出現的期末分布與尾端損失。",
      steps:["選擇模擬期間，先看歷史樣本區間與年化波動。","圖上抽樣展示 40 條路徑，統計使用完整 10,000 條路徑。","查看期末報酬中位數、虧損比例與最差 5% 的平均損失 CVaR。"],
      note:"至少需要 505 筆有效連續行情和有變化的區塊報酬。模擬比例只在這些假設下成立，無法預見歷史上未發生的衝擊。"},
    {title:"組合風險",summary:"查閱八大風險指標、ETF 穿透曝險、重疊持股、波動貢獻、VaR、CVaR 與壓力測試。",
      steps:["先研究要加進組合的標的，再更新主標的，確保比較快照不晚於主快照。","加入同市場及同幣別的標的，最多共六檔。按「等權試算」，或輸入合計 100% 的正權重後按「套用權重」。","查看主標的風險指標及缺口。核對直接與 ETF 間接持股，輸入漲跌幅後按「保留此成分」再選其他標的。相同代號僅套用一次。","核對波動貢獻、共同樣本和相關性，再切換壓力測試標的，查看最差連續區間。"],
      note:"持股須有同日官方來源。波動貢獻至少需要 60 筆起迄日相同的日報酬。假設每天再平衡，未計交易成本。試算不會下單或改變持倉。"}
  ]],
  ["AI 與研究工具",[
    {id:"assistant",title:"AI 分析",summary:"自行挑選要交給外部 AI 的資料和分析方向，再把回覆存回指定報告。",
      steps:["選擇報告，按「手動 AI 分析」，核對標的與報告日期。","選分析模式、資料與方向，填寫補充問題。按「重新產生提示詞」後複製到外部工具。","貼回 AI 回覆，選對 Markdown、純文字或 JSON 格式，按「儲存至這份報告」。"],
      note:"先檢查提示詞再交給外部工具。回覆會標示未查證，不會改變評分或正式論點。L3 事件另需補充研究和人工確認。"},
    {id:"backtest",title:"策略回測",summary:"用本機快照比較十五種策略，檢查成本、風險與樣本外表現。",
      steps:["在「資料」選擇市場、標的、快照、比較基準、期間和資金。","按「下一步」進入策略，可套用範本或自行勾選。只會顯示適用的指標與條件。","每種策略旁的「怎麼看？」提供合成練習。調整配置、滑價和量能，核對成交原因，不會覆寫目前表單。","勾選 ⑮ 設定分數門檻，回測後逐日核對 Ridge、動能與時點因子貢獻。","勾選 ⑬ 或 ⑭，設定群組條件、進出場 AND／OR、權重和配置上限。可在本機保存一份範本。","按「檢查資料」逐項核對暖機、行情最早起日、資料門檻與公司行動。ETF 不適用個股成長、估值及基本面混合策略。","缺資料時可按「先跑可執行策略」保留原期間，或確認共同起日後重新預檢。最新快照可按「依缺項健檢與補件」，帶入策略期間和缺項。","在「驗證」設定切分、成本及公司行動。核對策略、期間和保留集後按「開始回測」，確認才執行。預檢未通過時可定位第一個阻擋項目。","在「結果」切換策略查看績效、逐折選參與敏感度。確認定案後才揭露最終保留集。","在同條件策略排名選擇另一份回測，核對實際入金與成本後比較。","輸入名稱儲存研究，可重開紀錄、原設定重算或匯出 CSV、JSON 與 HTML。"],
      note:"探索會使用完整區間。曾與本機探索或開發重疊的保留集，只列試算。保留集一經揭露即登記使用，僅可核對首次結果。預設費率只供試算，請核對商品規則。"},
    {id:"events",title:"事件研究",summary:"核對產業、情緒、官方與傳聞事件的前後報酬，複核新聞分類。",
      steps:["選擇標的與事件類別。可指定同市場產業代理，另設定情緒、熱度和前後交易日。","確認大盤單控制或產業雙控制、估計窗與重疊排除。全窗 CAR 從前窗起算，事件後 CAR 從第 +1 日起算。","在資料管理中心匯入已核對的產業營收年增率、新聞與查無新聞日。返回事件研究查看最近三季並篩選逐日取樣狀態。","按來源和分類篩選新聞，人工標記後儲存複核。","按「怎麼看？」開啟學堂的事件查證課程，切換可用時點和合併轉載，辨認第一手證據。","有歷史版本佐證時可另存補充資料，再到策略回測勾選 ⑨～⑮。"],
      note:"事件窗只能觀察關聯。人工標記不回填歷史交易訊號。"},
    {id:"decision",title:"決策摘要",summary:"按快照檢查研究結論、AI 引文、回測委託及投資論點。",
      steps:["選擇標的與快照，展開核對依據，回到同版報告章節或來源。","按「投資學堂」練習財報或 ETF 讀法，亦可從每份報告旁的「怎麼看？」直接開課。","學堂可收藏課程或篩選錯題重練。「學習紀錄與備份」可單獨備份日誌，請自行保護明文檔案。","先看決策速覽，展開利多、風險及證據差異。選擇 1、3、6、12 或 36 個月，並排核對樂觀、基準及悲觀的觸發與失效條件。","從追溯交易選擇同版回測、策略與委託，核對訊號、費稅和模擬成交。","比對手動回覆、正式論點與草案，檢查 L3 補充來源。","僅最新綁定草案可人工確認。退回須填原因，仍保留未解決事件。"],
      note:"只有同版資料會出現在摘要。手動貼回不會修改正式論點。沒有具體價格反應依據時顯示未知。"},
    {id:"dashboard",title:"圖表中心",summary:"瀏覽 18 項研究圖表與預測模型排名，核對資料期及來源。",
      steps:["選擇研究標的和圖表，或在下方瀏覽全部 19 張圖表。","選擇起訖或近期筆數。移動滑鼠、點選資料列，或聚焦「逐筆讀值」後按左右方向鍵。","按「調整設定」可切換回測策略、事件窗與產業代理、預測期限、口徑、模型或封存試算。可從右上連結回到對應頁面。","下載目前範圍的 CSV、JSON 或離線 HTML。","在投資學堂的「市場實戰」切換總經案例或逐根日 K，先作答再查看結果。展開圖表助教可核對離線解說。雲端說明需逐次同意外傳內容。"],
      note:"同一次回測按原主指標排名。預測模型需至少 40 筆共同獨立測試。資料不足時請循右上方連結補充。"},
    {id:"data",title:"資料管理中心",summary:"離線核對最新快照的缺日、資料時效、修訂與策略暖機期。",
      steps:["選擇單一、自選或批次標的，勾選資料類型與含首尾的區間。","按「開始健檢」查看熱圖，選擇月份核對逐日狀態及缺口清單。","從策略回測按「依此策略健檢」帶入日期、指標與暖機需求。","在「資料來源管理」儲存本機檔案或網站設定，核對樣本與欄位對應後啟用。網站需閱讀條款並另行允許本次連線。","按「另存這批通過列」才寫入本機匯入庫。遇到欄位異動或數值衝突先核對，也可停用或切換首選。","展開「標準資料匯入」選擇類型，下載 CSV 或從健檢結果下載缺口待填表。","選取 CSV、JSON 或 JSONL，核對中英文對應後試匯。可下載錯誤列修正，再確認另存通過列。","勾選日線、公司行動及財報，可下載成交量、股息入帳日及財報發布的待填 CSV。展開財務事實逐類對帳核對各來源筆數。","核對原件後在標準匯入檔逐列填 reviewed 為「是」，保留文件、版本和各時間。按「一鍵補足資料」預設只查本機。另行連網補取日線須確認。","ETF 可分批核對持股、費率、基金淨值與追蹤指數。重新整理研究總覽後，展開「本機持股歷史」按日期核對權重，查看費率生效日與含息配對結果。","從策略回測按「檢查策略補件」，查看補前後的限制、取得剩餘缺口範本，或用補後版本返回回測。","在「本機任務中心」暫停、續傳、取消或只重試失敗項目。重新整理後可按任務編號找回與下載紀錄。","可匯入多份區間交換 JSON 比對本機快照。候選與衝突只暫存，不改寫正式研究。","在「來源健康度與資料維護」核對過期、格式改變和報告版差，展開各項查看原始資料。清理預覽只列已完成比對的重複交換檔暫存，須另行確認。","在「備份與跨機轉移」匯出完整 ZIP，匯入時先預覽、試還原，再確認切換。區間交換檔僅供資料交換。"],
      note:"連續樣本差額與缺漏天數分開計算。補足通過重驗後另存回測版本，保留原始研究。"},
    {id:"paper",title:"模擬交易",summary:"在本機手動建立獨立帳戶，依後續日線核對模擬成交、權益和觀察日誌。",
      steps:["選擇股票或 ETF，核對本金、費稅、滑價與交易單位後明確開始模擬。","最近收盤後到次日開盤前登記買賣方向、股數及理由，可關聯同版正式預測。","下一交易日收盤後先更新研究，再手動核對後續行情。可在開盤前撤銷待成交委託。","重播本機帳本或匯出 JSON。到預測追蹤的正式追蹤頁核對到期誤差及模型警示。"],
      note:"沒有券商連線、真實交易或排程。設定為模擬假設，資料缺口會暫停核對。"},
    {id:"tracking",title:"預測追蹤中心",summary:"比較三種基準與交易日候選模型，核對共同日期、誤差及穩健性。",
      steps:["選擇標的、交易日或月期與價格口徑。","在歷史重播切換模型，查看共同測試、最近三窗誤差、可用率與運算成本。可另選一種延伸模型。","展開「歷史標的池」下載 JSON 範本，分開填寫期初成分和含下市結果的期末報酬。核對選股差、存活差與缺件。","按「封存比較試算」保存完整結果，封存不會登記正式預測。","當日收盤後、下次開盤前按「建立正式預測」並確認。","到期後先更新研究，再按「核對本標的到期紀錄」。展開正式紀錄以追加註記或更正。","切換正式追蹤，按組核對共同樣本及排除原因。滿 40 筆後比較誤差及方向命中率。","檢查模型惡化提示，按重新驗證正式預測，以凍結行情另存核對結果。"],
      note:"原始預測不可覆寫。缺價不以後續日期替代，歷史分位及模擬範圍不代表預測機率。"},
    {id:"lab",title:"研究工具",summary:"在本機比較新聞情緒分類、Ridge 逐期驗證與新聞訊號回測。",
      steps:["選擇本機研究資料、匯入新聞或使用「合成示範」練習。","選情緒引擎及研究項目。若缺套件，查看「套件與模型」。","按「執行分析」，核對有效樣本、時間範圍和基準結果。"],
      note:"合成示範只供操作練習。工具不會寫回正式研究或下單，策略結果也不代表未來報酬。"}
  ]]
];

const guideTopics=guideGroups.flatMap(([category,entries])=>entries.map(entry=>({
  ...entry,category,key:entry.id||entry.title,
  search:[category,entry.title,entry.summary,...entry.steps,entry.note].join(" ").toLowerCase()
})));

function guideDestination(topic){
  const reports=latestItems();
  if(topic.id==="start")return {launch:true,label:"開啟新增研究"};
  if(topic.id&&pages[topic.id]&&topic.id!=="overview")return {page:topic.id,label:"前往"+topic.title};
  if(!reports.length)return {launch:true,label:"先建立研究"};
  if(topic.key==="ETF 結構"&&!reports.some(r=>r.key===$("instrument").value&&r.latest.type==="ETF")){
    return reports.some(r=>r.latest.type==="ETF")?
      {page:"overview",target:"#instrument",label:"前往選擇 ETF"}:{launch:true,label:"先建立 ETF 研究"};
  }
  return {page:"overview",target:topic.target||(!topic.id?".analytics":".overview-head"),
    study:topic.id?null:topic.title,label:"前往"+topic.title};
}

async function followGuide(topic){
  const to=guideDestination(topic);
  $("guide").close();
  if(to.launch){$("new-study").click();return;}
  if(pageKey()!==to.page){
    history.pushState(null,"","#"+to.page);
    await navigate();
    if(pageKey()!==to.page)return;
  }
  const section=to.target&&$("overview").querySelector(to.target);
  const tab=to.study&&Array.from(section?.querySelectorAll("[data-study]")||[]).find(b=>b.dataset.study===to.study);
  if(tab)tab.click();
  const node=tab||section||$("title");
  if(!node.matches("button,select"))node.tabIndex=-1;
  node.focus({preventScroll:true});
  (section||node).scrollIntoView({block:"start"});
}

function guideDirectory(visible){
  $("guide").classList.toggle("browsing",visible);
  $("guide-index").setAttribute("aria-expanded",String(visible));
  $("guide-index").textContent=visible?"返回介紹":"功能目錄";
}
function guideFilter(){
  const words=$("guide-search").value.toLowerCase().trim().split(/\s+/);
  const list=$("guide-list");
  for(const group of list.children){
    const buttons=Array.from(group.querySelectorAll("button"));
    for(const b of buttons){
      const topic=guideTopics[Number(b.value)];
      b.hidden=!words.every(w=>topic.search.includes(w));
    }
    group.hidden=buttons.every(b=>b.hidden);
  }
  $("guide-empty").hidden=!!list.querySelector("button:not([hidden])");
  list.scrollTop=0;
}
function showGuideTopic(index,focus=true){
  const topic=guideTopics[index],next=(index+1)%guideTopics.length;
  guideDirectory(false);
  $("guide-category").textContent=topic.category;
  $("guide-topic").textContent=topic.title;
  $("guide-summary").textContent=topic.summary;
  $("guide-data-tutorial").hidden=topic.id!=="data";
  $("guide-research-tutorial").hidden=!["start","overview","archive","compare"].includes(topic.id);
  $("guide-tutorial").hidden=topic.id!=="lab" && topic.id!=="start";
  $("guide-steps").replaceChildren(...topic.steps.map(s=>element("li",s)));
  $("guide-note").textContent=topic.note;
  $("guide-go").textContent=guideDestination(topic).label;
  $("guide-go").onclick=()=>followGuide(topic);
  $("guide-next").textContent="接著看　"+guideTopics[next].title+" →";
  $("guide-next").onclick=()=>{
    $("guide-search").value="";
    guideFilter();showGuideTopic(next);
  };
  for(const b of $("guide-list").querySelectorAll("button")){
    const current=Number(b.value)===index;
    b.setAttribute("aria-current",String(current));
    if(current)b.scrollIntoView({block:"nearest",inline:"nearest"});
  }
  $("guide-detail").scrollTop=0;
  if(focus)$("guide-topic").focus({preventScroll:true});
}
function releaseLabel(entry){
  return entry.version?"v"+entry.version:"早期更新 · PR #"+entry.pr;
}
function matchesRelease(entry,query){
  const words=query.normalize("NFKC").toLowerCase().trim()
    .replace(/phase\s*(\d+)\s*[~–—-]\s*(\d+)/g,"phase$1 phase$2")
    .replace(/phase\s*(\d+(?:\.\d+)?)/g,"phase$1").replace(/pr\s*#?\s*(\d+)/g,"#$1").split(/\s+/);
  const features=entry.features.map(([text,key])=>text+" "+(guideTopics.find(t=>t.key===key)?.title||""));
  const haystack=[releaseLabel(entry),entry.title,entry.merged,...features].join(" ").toLowerCase();
  return words.every(word=>{
    if(/^phase\d/.test(word))return entry.phases.includes(word.slice(5));
    if(entry.phases.includes(word))return true;
    if(/^#\d+$/.test(word))return word==="#"+entry.pr;
    if(/^v?\d+\.\d+(?:\.\d+(?:\.beta\.\d+)?)?$/.test(word)){
      const version=word.replace(/^v/,"");
      if(version.includes(".beta."))return entry.version===version;
      const base=entry.version?.split(".beta.")[0];
      return base===version||base===version+".0";
    }
    return haystack.includes(word);
  });
}
function showHistory(visible){
  $("guide-title").textContent=visible?"各版本新增功能":"功能介紹";
  $("guide-history").textContent=visible?"功能介紹":"版本紀錄";
  $("guide-history").setAttribute("aria-controls",visible?"guide-body":"release-panel");
  $("guide-index").hidden=visible;
  $("guide-body").hidden=visible;
  $("release-panel").hidden=!visible;
}
function releaseCard(entry,current){
  const card=element("article",undefined,"release-card");
  const meta=element("div",undefined,"release-meta");
  meta.append(element("strong",entry.version?"v"+entry.version:"早期更新"));
  if(current)meta.append(element("span","目前版本","release-current"));
  if(entry.phases.length)meta.append(element("span","Phase "+entry.phases.join("～")));
  if(entry.merged)meta.append(element("span",entry.merged+" 合併"));
  if(entry.pr)meta.append(referenceLink("https://github.com/shonwang-iron/quantpilot/pull/"+entry.pr,"PR #"+entry.pr+" ↗"));
  const items=element("ul"),links=element("div",undefined,"release-links");
  const targets=new Set();
  for(const [text,key] of entry.features){
    items.append(element("li",text));
    if(key)targets.add(key);
  }
  for(const key of targets){
    const index=guideTopics.findIndex(t=>t.key===key);
    if(index<0)continue;
    const link=button(guideTopics[index].title+" →",()=>{
      showHistory(false);
      $("guide-search").value="";
      guideFilter();
      showGuideTopic(index);
    },"quiet");
    link.setAttribute("aria-label","查看操作說明 · "+guideTopics[index].title);
    links.append(link);
  }
  card.append(meta,element("h3",entry.title),items);
  if(links.childElementCount){
    links.prepend(element("small","操作說明"));
    card.append(links);
  }
  return card;
}
function initHistory(){
  const panel=$("release-panel"),list=$("release-list"),search=$("release-search"),select=$("release-version");
  const entries=JSON.parse(panel.dataset.releases);
  const cards=entries.map((entry,i)=>{
    select.add(new Option(releaseLabel(entry),String(i)));
    return releaseCard(entry,i===0);
  });
  list.append(...cards);
  function filter(){
    let count=0;
    entries.forEach((entry,i)=>{
      const visible=(!select.value||select.value===String(i))&&matchesRelease(entry,search.value);
      cards[i].hidden=!visible;
      if(visible)count++;
    });
    $("release-count").textContent=count?"顯示 "+count+" / "+entries.length+" 筆更新 · 由新到舊":
      "找不到符合的更新。請調整關鍵字或清除篩選。";
    list.scrollTop=0;
  }
  function reset(){
    search.value=select.value="";
    filter();
  }
  search.oninput=select.onchange=filter;
  $("release-clear").onclick=()=>{reset();search.focus();};
  $("guide").addEventListener("close",reset);
  $("guide-history").onclick=()=>{
    const opening=panel.hidden;
    showHistory(opening);
    if(opening)$("guide-title").focus({preventScroll:true});
  };
  $("version").onclick=()=>openGuide("start",true);
  $("version").disabled=false;
  reset();
}
function openGuide(key,historyMode=false){
  showHistory(historyMode);
  const index=guideTopics.findIndex(t=>t.key===key);
  $("guide-search").value="";
  guideDirectory(false);
  $("guide").showModal();
  guideFilter();
  showGuideTopic(Math.max(0,index),false);
  if(historyMode)$("guide-title").focus({preventScroll:true});
}
function initTutorial(){
  const dialog=$("tutorial"), player=$("tutorial-player"), chapters=$("tutorial-chapters");
  const status=$("tutorial-status");
  const clock=t=>String(Math.floor(t/60)).padStart(2,"0")+":"+String(t%60).padStart(2,"0");
  let active;
  async function open(episode,topicId,practiceLabel){
    const base="/tutorials/"+episode+"/";
    $("tutorial-title").textContent=episode+"　教學影片";
    $("tutorial-practice").textContent=practiceLabel;
    $("tutorial-practice").onclick=()=>{
      dialog.close();
      followGuide(guideTopics.find(topic=>topic.id===topicId));
    };
    const session=new AbortController();
    active=session;
    dialog.showModal();
    status.textContent="正在載入本機教學…";
    try {
      const response=await fetch(base+episode+".json",{signal:session.signal});
      if(!response.ok)throw new Error("missing lesson");
      const lesson=await response.json();
      if(session.signal.aborted)return;
      $("tutorial-title").textContent=episode+"　"+lesson.title;
      const video=element("video"), track=element("track");
      video.controls=true;
      video.playsInline=true;
      video.preload="metadata";
      video.poster=base+lesson.poster;
      video.setAttribute("aria-label",lesson.title);
      track.kind="captions";
      track.srclang="zh-TW";
      track.label="繁體中文";
      track.default=true;
      track.src=base+lesson.captions;
      track.onerror=()=>{if(!video.error)status.textContent="字幕未載入，仍可播放影片。";};
      video.append(track);
      video.onerror=()=>{
        chapters.replaceChildren();
        status.textContent="無法播放本機影片，請確認檔案完整或改看功能介紹的文字步驟。";
      };
      const scope=episode==="EP02"?"公開資料與歷史行情重建":"合成示範";
      status.textContent=scope+" · "+clock(lesson.durationSeconds)+" · 繁中字幕與合成旁白";
      video.src=base+lesson.video;
      player.append(video);
      for(const {startSeconds:t,title} of lesson.chapters){
        const jump=element("button",undefined,"quiet");
        jump.type="button";
        jump.append(element("span",clock(t)),title);
        jump.onclick=()=>{
          video.currentTime=t;
          video.play().catch(()=>{if(!video.error)status.textContent="請按播放鍵繼續。";});
        };
        chapters.append(jump);
      }
      video.ontimeupdate=()=>{
        lesson.chapters.forEach(({startSeconds:t},i)=>{
          const current=video.currentTime>=t && video.currentTime<(lesson.chapters[i+1]?.startSeconds??Infinity);
          chapters.children[i]?.setAttribute("aria-current",String(current));
        });
      };
    } catch(error) {
      if(!session.signal.aborted)status.textContent="教學檔案無法載入，請改看功能介紹的文字步驟。";
    }
  }
  dialog.onclose=()=>{
    active.abort();
    const video=player.querySelector("video");
    if(video){
      video.pause();
      video.onerror=video.ontimeupdate=video.firstElementChild.onerror=null;
      video.removeAttribute("src");
      video.load();
    }
    player.replaceChildren();
    chapters.replaceChildren();
  };
  $("tutorial-close").onclick=()=>dialog.close();
  function bindLesson(button,guideButton,episode,topicId,label){
    $(button).disabled=false;
    $(button).onclick=$(guideButton).onclick=()=>open(episode,topicId,label);
  }
  bindLesson("lab-tutorial","guide-tutorial","EP01","lab","前往研究工具");
  bindLesson("overview-tutorial","guide-research-tutorial","EP02","start","開啟新增研究");
  bindLesson("data-tutorial","guide-data-tutorial","EP03","data","前往資料管理中心");
}
function initGuide(){
  initTutorial();
  const dialog=$("guide"),search=$("guide-search"),list=$("guide-list");
  for(const [category] of guideGroups){
    const group=element("div");
    group.append(element("h3",category));
    guideTopics.forEach((t,i)=>{
      if(t.category!==category)return;
      const b=button(t.title,()=>showGuideTopic(i),"quiet");
      b.value=i;
      b.setAttribute("aria-controls","guide-detail");
      group.append(b);
    });
    list.append(group);
  }
  search.oninput=guideFilter;
  search.onkeydown=e=>{
    if(e.isComposing)return;
    const results=Array.from(list.querySelectorAll("button:not([hidden])"));
    const term=search.value.trim().toLowerCase();
    const first=results.find(b=>b.textContent.toLowerCase().includes(term))||results[0];
    if(e.key==="Enter"&&first){e.preventDefault();first.click();}
    if(e.key==="ArrowDown"&&first){e.preventDefault();first.focus();}
  };
  initHistory();
  $("guide-open").disabled=false;
  $("guide-open").onclick=()=>openGuide(pageKey()==="overview"?"start":pageKey());
  $("guide-close").onclick=()=>dialog.close();
  $("guide-index").onclick=()=>{
    const show=!dialog.classList.contains("browsing");
    guideDirectory(show);
    if(show)list.querySelector('[aria-current="true"]')?.scrollIntoView({block:"nearest"});
    else $("guide-topic").focus({preventScroll:true});
  };
}
