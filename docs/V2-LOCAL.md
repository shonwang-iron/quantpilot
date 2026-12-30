# V2 Phase 2｜本機資料服務

v2.0.0.beta.2 延續桌機版。以 `python -m quantpilot.research.ui` 啟動 [本機研究中心](http://127.0.0.1:8765/)。既有研究快照、`/api/series` 和資料任務仍可使用。新增的 API 只查本機快照及執行本機資料健檢，不負責抓取行情、改動正式論點或下單。

## 版本驗證（2.0.0.beta.8）

啟動及重連以 `GET /api/version?mode=identity` 核對執行中的服務、版本、建置及實例，無須掃描磁碟。完整 `GET /api/version` 仍重讀檔案，狀態輪詢繼續提示磁碟變更。網頁若顯示連線失敗、逾時、HTTP 錯誤、格式異常或版本不符，請核對畫面實際網址和終端機。只有一致的版本才會載入工作區。

## 使用介面

- **來源管理**。測試本機檔案或經確認的網路來源。狀態欄新增通過驗證的內容版本數。相同內容再次預覽只計一次。欄位改動需重新核對，啟用與正式匯入各自確認。
- **資料健檢與補件**。先選快照、期間與健檢項目，再檢查缺口。優先使用本機資料。經本次同意的公開日線補件會核對兩側交易日、價格與還原因子。完成後查看最近核對日和累計版本數。限流時查看任務錯誤中的等待秒數，之後再手動確認重試。
- **備份與還原**。匯入 ZIP 後先預覽清單，再試還原。成功後會出現獨立環境，確認切換才會改變目前環境。切換時所有舊分頁均需重新載入。要回退時，選擇原環境並確認。

## 本機 API

沿用 UI 工作階段。每次呼叫需符合 Host、同源檢查並帶 X-Quantpilot-Token，切換環境會更換 token。請勿將 token 貼到外部服務。可在研究中心頁面的開發者工具主控台執行以下唯讀範例，使用目前環境最新一份台股或美股快照。

```js
const headers = {
  "Content-Type": "application/json",
  "X-Quantpilot-Token": document.querySelector('meta[name="quantpilot-token"]').content
}
const snapshots = await (await fetch("/api/reports")).json()
const {key, stamp} = snapshots[0] // 需已有研究報告
const body = {
  symbols: [key], versions: {[key]: stamp}, interval: "1d", basis: "raw",
  range: {from: "2025-01-01", toExclusive: "2026-01-01"}, rev: 1, limit: 100
}
const read = async query => (await fetch("/api/v2/market/query", {
  method: "POST", headers, body: JSON.stringify(query)
})).json()
const page = await read(body)
console.log(page)
if (page.meta?.nextCursor) console.log(await read({...body, cursor: page.meta.nextCursor}))
```

|方法與路徑|內容|
|---|---|
|POST /api/v2/market/query|1～20 個不重複代號及逐一對應的報告 stamp。使用交易所當地日期，含起日、不含迄日。只接受 1d，raw 對應 V1 close，adjusted 對應還原價。指數只接受 raw。|
|GET /api/v2/health|目前工作階段的在途查詢數、一分鐘請求數與健檢忙碌狀態。|
|POST /api/v2/jobs|傳入 items 陣列，每項含 key 和 stamp，另附 idempotencyKey。最多 20 筆，執行本機預設日線健檢，回傳 202 和 jobId。|
|GET /api/v2/jobs/{id}|查詢狀態、是否可取消、完成數及各類結果計數。完整結果沿用資料任務頁。|
|POST /api/v2/jobs/{id}/cancel 或 /resume|傳入新的 idempotencyKey。重送同一動作沿用同一鍵，重啟後可繼續未驗證項目。|

行情的可選 asOf 必須含時區，限制快照的建立時間。此限制不取代事件的決策時點檢查。range.exchangeZone 可指定 Asia/Taipei 或 America/New_York，跨市場批次請省略。data.bars 每筆包含 symbol 及 [日期、開、高、低、收、成交量]。data.sessions 和 data.missing 讓使用端能區別缺值與休市。日曆範圍外會警示，無法推測缺少的交易日。meta.sources 依代號列出幣別或點位、時區、來源、日期與報告 SHA-256。

分頁依交易日、代號排序，包含缺漏日。預設 500 筆、最多 2,000 筆，每次請求上限 64 KiB。同一工作階段最多四筆在途、每分鐘 60 次。請沿用原始條件，只加上 meta.nextCursor。換版本、更換條件或重啟服務後請從首頁重新讀取。用戶端可用 rev 辨識過期回應。每次回應都有 requestId。

錯誤回傳 error.code、field、retryable 與繁體中文訊息。400 表示欄位或區間無效，403 表示工作階段驗證失敗，404 表示資源不存在，409 表示版本或工作狀態衝突，413 表示超出上限，422 表示無法核對口徑或快照，429 表示本機配額用盡，503 表示暫時無法讀取。完整代碼表見 [contracts.py](../quantpilot/api/contracts.py)。

## V2 同市場比較查詢

`POST /api/v2/market/query` 另支援 `comparison: true`。指定同市場、相同市場幣別的股票或 ETF，`basis` 固定為 `adjusted`，不與 `linked`、`workspace` 混用。未設定 comparison 的既有查詢仍可跨市場。多檔比較不對缺值前填，也不把缺行情解讀成零報酬。

瀏覽器依環境、代號與版本、日期、時區和價格口徑共用同一批查詢，逐頁核對回應序號、日期、行情版本、交易日曆與來源指紋。取消最後一個讀取者時中止瀏覽器請求，已進入本機服務的單頁可能仍會完成。切換後舊回應不能覆蓋畫面。伺服器按檔案內容識別快取版本，每頁重讀並核對快照，保留最多 20 筆行情歷史。一般批次查詢只轉換本頁的 OHLC。工作區證據投影另納入游標核對，補件變動時舊游標會失效。

## 資料保存與安全

健檢以單筆重驗成功為保存單位。工作取消時保留輸入與完成項，清理未完成輸出。工作遭強制中斷時，重新啟動後顯示 interrupted，續傳前清理未發布暫存。啟動鍵不得重用於另一組輸入。查詢不持有寫入鎖。

內建公開補件目前適用 Yahoo 日線。以每個缺口及兩側交易日形成重疊區間。有效資料依來源、標的、種類分開，內容相同不增加版本，修訂保留舊值。最近核對日只代表已完整檢查的指定窗口，不表示自上市以來都沒有缺口。HTTP 429 遵守 Retry-After，短暫逾時與連線中斷有限次退避。待續傳頁面只在同一工作與相同基底下重驗使用。自訂來源只保存預覽內容雜湊，實際匯入依既有確認流程。來源條款與再散布權仍須自行核對。

V2 匯出使用 quantpilot.portable.v2，包含執行規則版本，接受原 V1 清單與已知 SQLite 結構 4、5。舊結構只在獨立副本升級。驗證 ZIP 路徑、各檔校驗、執行清單、回測與報告關聯。舊報告沒有執行清單時沿用舊證據。備份不包含憑證、私人來源設定、補件快取與版本歷程或待續傳工作。日曆版本代碼不包含外部公告原檔。請保留原 V1 備份供舊版程式使用。

## 停用與驗證

在新的 PowerShell 工作階段按需要設定後再啟動。第一個選項阻止研究資料、更新、AI 與自訂來源連線，第二個只停用新增的 V2 路由。既有本機功能仍可操作。

```powershell
$env:QUANTPILOT_OFFLINE = "1"
$env:QUANTPILOT_V2 = "0"
python -m quantpilot.research.ui
```

測試請使用未設定上述開關的獨立工作階段。離線驗收工具另有網路攔截，只允許本機測試服務。

```powershell
python -m unittest tests.test_v2_platform
python -m tools.release_check release
```

[整合測試](../tests/test_v2_platform.py)使用合成的 TW-2330、TW-2454 快照，驗證跨頁資料、內容漂移、權限、429、取消、重啟與切回。另從 V1 提交 41ba924 的 WebTests 產生含一筆模擬成交與固定論點的實際 ZIP，在 V2 試還原。回測 checksum、成交內容雜湊、論點與原環境切回均相符。這是離線模擬驗收，沒有用真實帳戶或付費來源測試。
