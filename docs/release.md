# QuantPilot V2 離線驗收與回退

## 2.0.0.beta.8 · Phase 7.1～7.2b

- 修正 [新聞訓練切分](V2-QUANT.md) 受晚到標註影響的問題，保留既有快照及下載檔。
- [服務版本診斷](V2-LOCAL.md) 分離啟動身分與磁碟檢查。桌機驗收注入斷線、逾時、HTTP 拒絕、無效回應及版本差異。成功樣本記錄 probes，失敗時在 checks.json 的 stages.performance 查閱 failedStage、samples 和 partial。partial 包含最近階段、完成的輪次及版本探測結果，不記錄 token 或研究內容。
- [研究工作區](V2-WORKSPACE.md) 新增區間末日與事後分析模式。測試轉載、來源、統計分母及報酬到期。
- 不變更備份格式與原始研究資料。退回前版時保留此次驗證清單及原始輸入，舊的新聞驗證結果請勿作為獨立保留集證據。

## 2.0.0.beta.7 · Phase 7 測試通道

- 新增 PR 快檢、手動桌機驗收、六圖效能預算、兩版原始碼包、相依清冊與跨版回退演練。可由[提交紀錄](https://github.com/shonwang-iron/quantpilot/commits/main/)核對合併 PR 與來源 SHA。
- 改善六圖縮放，以二分搜尋定位交易日，重用相容的 Lightweight Charts 實例。全期縮圖按水平座標保留收盤價極值與首尾點，日期區間、主圖及交易資料仍使用原始索引。
- 修正完整離線測試遇到套件版本不同時仍可能通過的問題。缺件、跳過測試、外連或回退證據不一致均中止放行。
- 本次沒有新增資料結構遷移。沿用 V2 的備份副本升級機制。未驗證的舊格式或其他版本必須先個別演練。
- 測試清單 `quantpilot.candidate.v2` 獨立於 `quantpilot.version.v1`。不把 beta、RC 或 main 當作正式更新。未建立標籤、排程或自動發布。

## 從乾淨提交驗收

在 Windows x64 桌機的專案根目錄執行。快檢需 Python 3.14 與 Node 24。完整驗收另需 Git 歷史及本地 v1.49.0 標籤、Edge、Python 3.14.9 和 requirements-acceptance.txt 的已安裝套件。事先在獨立虛擬環境備妥相依。在沒有網路的桌機可使用已審查的本機 wheel 目錄。

```powershell
python -B -X utf8 -m tools.v2_acceptance quick
python -m pip install --no-index --find-links D:\wheels -r requirements-acceptance.txt
python -m pip check
python -B -X utf8 -m tools.v2_acceptance candidate
```

PR 僅跑快檢。Actions 的完整桌機工作只限維護者手動選取可信提交，使用一次性 Windows runner，準備工具及套件需要連網。驗收階段僅以合成資料、本機檔案、暫存瀏覽器設定檔及回環位址執行。CI 僅保存檢查與清冊，發行前仍需在目標離線桌機核對。環境遮罩及連線攔截無法取代隔離機，不提供金鑰或真實資料。真實來源測試另行核准。

### 如何讀結果

每次建立獨立的 `quant_output/acceptance/candidate-*` 目錄。失敗時保留現有證據。缺清單、非零結束碼或 failed 有項目均停止發行，先查 checks.json 的 stages 與執行紀錄。

|檢查|驗收依據|
|---|---|
|quick|需求清單、Python 語法、JS 語法、更新及 V1/V2 契約|
|restore|固定 v1.49.0 匯出，拒絕受損 ZIP，在 V2 試還原並重開，再切回舊版。比較報告、HTML、成交、回測校驗碼與備份雜湊|
|regression|原有完整離線套件、壓力測試冷暖一致性、19 種圖表、備份還原、六圖連動、失敗降級和競態|
|performance|20 個獨立 Edge 設定檔及各自暖啟。首屏可操作標的和日期 P95 < 3000 ms。每輪縮放 P95 < 100 ms、游標 < 50 ms、本機查詢 < 500 ms，主執行緒無 > 200 ms 長任務|

TC-PERF-001 固定 1280 × 800、DPR 1、停用 GPU。1,260、5,000、50,000 筆合成日線及 100,000 筆合成分鐘資料（每 200 筆合成一個交易日）各三輪。每輪在 Lightweight Charts 六圖做 40 次游標、10 次框選或重設，以 performance.mark 到雙動畫幀估計延遲。第一個市場讀取使用合成回應，後續互動不得增加查詢。每輪另測 100 次實際本機 /api/series 日線快照查詢，從 fetch 至 JSON 解碼完成。apiRows 為該固定快照的筆數，與介面壓力資料分開。指標保留樣本數、P50、P95、長任務、最差幀與取樣 DOM、JS heap，無法取得 heap 時為 0。這些結果不代表原生盤中交易、硬體加速或外部網站的延遲。

## 在沒有 Git 的桌機核對

交接 candidate.zip、rollback.zip、checks.json、changes.md、sbom.json、licenses.tsv、candidate.json 及 candidate.sha256。兩個 ZIP 僅包含版控內允許的原始碼、文件、測試與示範資料，需自備 Python。模型權重、第三方 Python 環境和使用者資料另行處理。從獨立可信的審核紀錄取得完整提交 SHA 及清單 SHA-256，使用已信任版本的工具核對，勿先執行待驗的程式。

```powershell
python -B -X utf8 -m tools.v2_acceptance verify D:\candidate --commit <完整提交SHA> --sha256 <清單SHA256>
```

以上尖括號需連同內容換成實際值。核對兩個 ZIP、版本及全部列管檔案。相同提交重建兩個 ZIP 應有相同 SHA-256。時間、桌機與量測會改變驗收檔和清單雜湊。隨附雜湊僅供傳輸比對。簽章機制尚未部署，規劃以獨立管道提供可信公鑰，換鑰時由舊鑰簽署交接並公告撤銷紀錄，失去信任時停止發行並重新驗證。

### 人工放行

技術通過仍保留 releaseReady=false。負責人需在受控審核紀錄確認同一 SHA、清單雜湊、乾淨桌機證據、未解 P0 為零、回退副本可用及權利檢查。確認專案授權、兩套圖表的授權與 NOTICE、backtesting 及其他套件的使用情境、新聞和資料條款、模型來源及商用權利。licenses.tsv 只摘錄安裝套件中繼資料或標示 NOASSERTION，SBOM 列驗收環境鎖定版本和隨附圖表，未表示已授權。任一未確認即停止對外發行。

### 操作與回退

1. 停止寫入並匯出原環境備份 ZIP。另存原程式、原資料副本、校驗紀錄和舊環境相依。確認可在隔離副本重開，再開始切換。
2. 在獨立目錄解壓已核對的候選包，停止舊服務後用 `python -m quantpilot.research.ui` 啟動本機 8765。從資料維護預覽備份並試還原，核對資料筆數、報告、成交與校驗碼，確認後才切換到副本。
3. 發現差異立即停止發行與寫入，保留新版紀錄。切回原環境並停止新版服務，使用核對過的 rollback.zip 和相符的 V1 資料副本重開，複查交易與報告。禁止把 V2 資料庫交給 V1，也不自動清除任何舊檔。
