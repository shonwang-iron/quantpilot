# V2 Phase 0～1｜離線驗收與重播手冊

此階段沿用桌機研究中心、原資料庫及本機操作。無須遷移舊報告，沒有開啟排程、外部查詢或自動交易。以下 PowerShell 指令從專案根目錄執行。

## Phase 0｜V1 對照與量測

### BASE-001　可重現的離線驗收

對照版為 [v1.49.0 對應提交 41ba924](https://github.com/shonwang-iron/quantpilot/commit/41ba924822430eee4ea35cfbc59c940ab1a8319f)。在乾淨的同一份程式上各跑兩次，依 [固定套件](../requirements-acceptance.txt) 與 [驗收手冊](../RESEARCH.md#每次發布驗收phase-371) 準備環境。若要重驗 V1，請從本分支呼叫比對工具並傳入 V1 產生的兩份報告。

```powershell
python -m tools.release_check release
python -m tools.release_check release
$reports = Get-ChildItem .\quant_output\acceptance\*-release-*.json |
    Sort-Object LastWriteTime | Select-Object -Last 2
python -m tools.baseline $reports[0].FullName $reports[1].FullName
```

[雙跑摘要](../tests/golden/v1-release.json)保留兩份報告的 SHA-256、執行環境及穩定結果。V1 兩次均完成 544 項測試、38 個 JS 檔案、20 檔批次、100 組候選、19 個圖表視圖，沒有跳過或相依版本差異。[合成輸入生成器](../tools/release_stress.py)與[帳本固定快照](../tests/golden/v1-ledger.json)均可離線使用。比對先核對報告旁的 .sha256。各次備份還原需完整相等，跨次只比對固定輸入、交易內容、HTML、批次與候選等穩定欄位。時間、UUID、路徑、帶執行識別碼的封存雜湊及截圖不作跨次等值判斷。驗收報告本身的雜湊只供溯源。

### BENCH-002　六圖互動量測

```powershell
python -m tools.release_check bench
```

獨立瀏覽器設定檔只容許兩個本機測試服務。讀取儀表板後，量測工具在測試頁呼叫原有 chartReader，同時畫六個 SVG，使用每圖 1,260 筆合成值、每次顯示 60 筆。這是預載資料的繪圖與互動成本，不涵蓋下載、實際使用者輸入或完整頁面啟動。三輪各清除瀏覽器快取後重載，接著同頁暖跑。每輪各 50 次游標、10 次區間重畫，從派送至兩次動畫幀回呼量測。P50／P95 取排序後向上取整的樣本位置，長任務取瀏覽器 longtask。requests 包含頁面載入，interactionRequests 也可能包含測試頁的背景輪詢。每次原始樣本存在 quant_output/acceptance。

[V1 量測摘要](../tests/golden/v1-bench.json)記錄原版產品程式加上量測工具的結果。Edge 159、1440 × 960、停用 GPU，跨機器比較前先核對資料雜湊與主機條件。

|量測（毫秒）|冷跑樣本|冷跑 P50／P95|暖跑樣本|暖跑 P50／P95|
|---|---:|---:|---:|---:|
|掛載|3|42.2／44.1|3|31.7／33.5|
|游標|150|33.4／34.4|150|33.4／48.7|
|區間重畫|30|50.0／52.4|30|50.1／82.8|
|長任務|0|無樣本|4|56.0／76.0|

三次掛載樣本只供參考。這些數字不設定跨機器通過門檻。

## Phase 1｜研究與回測規則

### IND-003　MACD

|版本|起算方式|12／26／9 第一筆完整訊號|
|---|---|---:|
|first-v1|V1 研究與圖表以首值起算 EMA|第 35 根|
|sma-v1|V1 策略以各期簡單平均起算 EMA|第 34 根|
|sma-v2|新版圖表、研究及策略共用同一串流計算，沿用策略種子|第 34 根|

研究 technical 與 timeline 可傳 indicator_version，策略設定使用 indicatorVersion。比較時需使用相同連續區間、週期與價格口徑。策略遇拆股先等比例調整累積狀態，圖表沿用還原價。現金配息造成的價差不應誤判為演算法差異。測試以 35 根固定輸入核對舊值，並在暖機前中後測拆股，容許誤差 1e-9。

### PIT-004　資訊可用時間

交易以帶時區的可用時點嚴格早於決策為準。實得資料取發布或修訂、首次取得、計算完成與額外可得限制的最晚時間。歷史回放另需版本、來源網址與 historical_available_at，再加入非負延遲。缺時區或必要證據就排除。只有日期的修訂推遲至下一開市，原日期不變。select 的 timing 記錄來源、UTC 時點和延遲，舊 known 截至查詢預設含當下。CLI 新聞 CSV 以 available_at 作為必要下限，若另列發布、修訂、取得、計算時間則一併檢查。報酬驗證切窗沿用原本含端點的標籤規則。

### CAL-005　交易所日曆預覽、核准與回退

保存[證交所公告](https://www.twse.com.tw/holidaySchedule/holidaySchedule?response=html)或[美股交易所公告](https://www.nyse.com/markets/hours-calendars)原檔，人工核對來源及逐日異動，另存 UTF-8 JSON。下列為測試格式，日期及狀態均為合成示例，請勿用於正式日曆。

```json
{
  "market": "US",
  "source": "https://www.nyse.com/markets/hours-calendars",
  "published_at": "2026-12-10T09:00:00-05:00",
  "days": {"2026-12-15": "休市"}
}
```

```powershell
python -m tools.calendar_import .\change.json .\bulletin.pdf
# 看過差異並核對公告後，以預覽的 approval 取代下方字串
python -m tools.calendar_import .\change.json .\bulletin.pdf --approve "完整核准碼"
# 只在目前 PowerShell 選用輸出檔，下一次啟動程序才生效
$env:QUANTPILOT_CALENDAR = (Resolve-Path ".\quant_output\calendars\完整核准碼.json").Path
python -m quantpilot.research.ui
```

只接受指定交易所 HTTPS 主機、明確時區、開市、休市及美股半日市。工具記錄原檔 SHA-256 並核對預覽與套用內容，無法自動證明附件真偽或轉錄正確性。原始公告請自行保留。既有年份可逐日修正，延伸僅接受緊接下一整年含週末的所有日期，未核對年份維持未知。再次增量預覽前須先選用基底版本。每次另存完整異動歷程，拒絕覆寫或載入雜湊不符的檔案。舊帳戶沿用既有快照和延續確認流程，不改寫已結算紀錄。若需回退，結束該程序，執行 `Remove-Item Env:QUANTPILOT_CALENDAR` 或選回原版本後重啟。請勿在同一連接埠重複啟動服務。

### PRICE-006　價格與現金

模擬成交採原始價，拒絕標為僅調整價的行情。拆股先改股數，同日股息按拆後每股計。除息列應收，付款日才轉為可用現金，缺付款日不提前支付。逐日核對累計股息減已付等於未付。priceBasis 另保存 adjusted/close 因子與供應商調整價報酬，缺資料時留空，該序列不再加股息。來源未明示配息再投資時，不保證調整價等於含息總報酬。固定帳本案例驗證持有 8 股、應收 16 元、拆股後 16 股、延付期間可用現金仍為 199 元。

### RUN-007 與 BOUND-008　執行清單與相容性

研究報告的 manifest.runManifest、網頁回測及帳本結果的 runManifest 與 runs.settings 保存來源樹 SHA-256、可得的 Git 完整 SHA 與異動狀態、輸入版本、參數、模型、種子、環境和規則版本。無 Git 的安裝以程式檔雜湊辨識發行內容，並非壓縮檔位元組簽章。重算以清單 digest 比對，另核對結果 checksum。沒有清單的舊檔標為無法核對，不補寫推測的版本。

共用契約放在 quantpilot/domain。舊 sessions、evaluation、simulation 匯入路徑保留，核心不可反向匯入研究 UI。以下測試也會在新程序重播 V1 帳本並核對整份結果雜湊。回退程式前請留存新版本快照、日曆和備份，舊版只開啟相符的獨立資料副本。

```powershell
python -m unittest tests.test_v2_contracts
```
