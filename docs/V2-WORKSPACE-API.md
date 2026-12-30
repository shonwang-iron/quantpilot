# V2 本機版面及證據介面

所有要求沿用 V2 本機工作階段、Token、來源、大小與限流檢查。操作只影響目前環境。

## 版面

以 POST 呼叫 `/api/v2/layouts`。傳入 `{"op":"list"}` 取得 `items`，每個槽位有 `rev` 和 `layout`。預覽用 `{"op":"preview","layout":…}`，只回傳正規化的版面，不寫檔。儲存範例如下。

```json
{"op":"save","slot":"study","rev":0,"layout":{
  "schemaVersion":3,"active":"A","window":30,
  "ranges":{"A":["2025-03-03","2025-04-30"],"B":["2025-03-03","2025-04-30"],"rsi-2":["2025-04-01","2025-04-30"]},
  "widgets":[{"id":"rsi","type":"rsi","option":"rsi","width":1,"height":1,"group":"A"},
             {"id":"rsi-2","type":"rsi","option":"rsi7","width":1,"height":1,"group":"rsi-2"}]
}}
```

- 槽位為 study、compare、custom。首次寫入 rev 為 0，後續依回應遞增。陳舊修訂回 409，可重新讀取或另存。依順序排列，寬高各為 1 或 2。日期含首尾，window 為 7、30 或 90。
- V3 最多 12 張。id 必須唯一，使用圖種名或圖種名加上 -2 至 -12。A、B 共用日期，獨立群組使用自身 id。ranges 恰好包含 A、B 與所有獨立群組，active 必須指向其中之一。
- option 預設等於圖種名。price 另接受 close，volume 接受 thousands，macd 接受 dif、signal，rsi 預設週期 14，另接受 rsi6、rsi7、rsi9、rsi21、rsi28、rsi30。mood 接受 count，benchmark 接受 relative。
- V1 簡版 `{"schemaVersion":1,"panels":["price","rsi"],"range":["2025-03-03","2025-04-30"]}` 先轉成 V2 的 A 組、標準尺寸、30 日。V2 每張只含 type、width、height、group。兩個舊版本仍限制每種圖一張。畫面載入時用圖種作為預設 id 與 option，再次匯出或存檔才使用 V3。
- 不接受未知版本、重複 ID、超出清單的參數、額外欄位或反向區間。版面不攜帶標的、行情、網址、指令或個人研究文字。
- 版面以暫存檔原子取代 `research_output/layouts.json`，一般 ZIP 備份自動納入並在試還原時驗證。舊備份沒有此檔時視為空集合。

## 行情證據

單標的 `/api/v2/market/query` 可加 `linked: true` 及 `workspace: true`，股票和 ETF 使用 adjusted，指數僅接受 raw。首個分頁的 `meta.sources[代號].workspace` 回傳事件、來源覆蓋及五日事件研究。股票附帶有時點的來源卡，ETF 附帶持股、費率及同幣別含息配對追蹤差。沒有跨標的公司估值。後續頁沿用同一份行情與證據指紋，資料修訂會使舊游標失效。

僅工作區查詢的 linked 欄位增加 DIF、訊號線、七日可評分筆數與各預設週期 RSI（欄名與 option 相同）。計算使用分頁前的完整連續行情，缺交易日重新預熱。調整參數、複製或縮放沿用已載入資料，無須重新請求行情。

研究用的公開揭露與補件會依交易所時區標記，財報缺時刻延到下一交易日。盤後與較晚取得的版本分別記錄公開反應日與可用日。此介面包含當前快照及本機已核對補件，僅用於事後研究，不提供 asOf 回測輸入。來源不足時不推估缺日或因果。
