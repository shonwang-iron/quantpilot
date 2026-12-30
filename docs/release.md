# QuantPilot V2 離線驗收與回退

## 2.0.0.beta.12 · Phase 8.3

- 新增[同市場多檔比較](V2-WORKSPACE.md#同市場多檔比較)及[查詢契約](V2-LOCAL.md#v2-同市場比較查詢)。沿用本機快照與工作階段，不更動舊版面及研究資料。
- `python -B -X utf8 -m tools.release_check comparison` 可單獨執行。完整離線驗收也會執行，結果在 `quant_output/acceptance/`。候選包審查須附本次版本的多檔查詢紀錄。
- 使用隔離的 Edge 與合成快照，經實際 HTTP、工作階段檢查和 V2 行情服務。1、5、20 檔各使用獨立測試環境，查詢 2026 年上半年，保持每分鐘 60 次限制。每頁 2,000 列，20 檔會讀取兩頁。多檔夾具中一檔刻意少一天，驗證共同日期與排除明細。
- 每組 10 對冷暖讀取。每對先清除隔離伺服器的歷史快取，暖讀保留同一批快照。兩次均新建前端快取，讓兩個同時讀取者共用同一批請求，完成後再讀一次驗證不重送。冷讀不代表清空作業系統磁碟快取或重啟瀏覽器。
- `query` 包含全部分頁、JSON 解碼和版本核對，`projection` 是前端共同日期及指數化計算，`render` 從建立圖表到兩個動畫幀。分別記錄毫秒樣本、P50 及 P95。每組冷暖查詢各須 P95 < 500 ms，10 個樣本採最近排名法時 P95 即最大值。另驗證單檔研究證據跨頁一致、條件改變拒絕舊游標、取消及快速改選。這些結果不能推論外部資料源或其他硬體的延遲。

## 2.0.0.beta.11 · Phase 8.2

- [桌機研究工作區](V2-WORKSPACE.md)支援同型圖表與不同參數、全螢幕、逐圖來源和 CSV／PNG 匯出。沿用本機快照與兩套離線引擎。
- 新存版面採用 [V3 格式](V2-WORKSPACE-API.md)，可載入 V1／V2。舊程式無法讀取 V3，升級前請保留原版面 JSON 或工作區 ZIP，回退時使用相容的舊副本。

## 2.0.0.beta.10 · Phase 8.1

- [申報檔案操作與欄位](V2-DISCLOSURES.md)涵蓋台股月營收與美股 10-K 年營收。沿用本機財報匯入版本與健檢補件，不連線、不變更備份格式。
- 回退前請另外保留有權使用的原件與版本對照。舊版沒有此範本和原件重驗功能，切勿直接將未知欄位當作已核對資料。

## 2.0.0.beta.9 · Phase 7.3

- 候選驗收新增 `review-template.json`。人工審查和回退演練另存紀錄，原始驗收與程式 ZIP 不變。未核可維持 beta。
- 新增 [離線審查流程](#離線發行審查)。在可信任的工具目錄用 `python -m tools.release_review --help` 查看指令。
- 回退子程序隔離使用者套件與環境路徑，無需 Git 或額外 Python 套件。沿用 V1 備份格式，沒有資料庫遷移或更新正式論點。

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
|regression|原有完整離線套件、壓力測試冷暖一致性、19 種圖表、備份還原、六圖連動、V2 多檔比較、失敗降級和競態|
|performance|20 個獨立 Edge 設定檔及各自暖啟。首屏可操作標的和日期 P95 < 3000 ms。每輪縮放 P95 < 100 ms、游標 < 50 ms、本機查詢 < 500 ms，主執行緒無 > 200 ms 長任務|

TC-PERF-001 固定 1280 × 800、DPR 1、停用 GPU。1,260、5,000、50,000 筆合成日線及 100,000 筆合成分鐘資料（每 200 筆合成一個交易日）各三輪。每輪在 Lightweight Charts 六圖做 40 次游標、10 次框選或重設，以 performance.mark 到雙動畫幀估計延遲。第一個市場讀取使用合成回應，後續互動不得增加查詢。每輪另測 100 次實際本機 /api/series 日線快照查詢，從 fetch 至 JSON 解碼完成。apiRows 為該固定快照的筆數，與介面壓力資料分開。指標保留樣本數、P50、P95、長任務、最差幀與取樣 DOM、JS heap，無法取得 heap 時為 0。這些結果不代表原生盤中交易、硬體加速或外部網站的延遲。

## 在沒有 Git 的桌機核對

交接 candidate.zip、rollback.zip、checks.json、changes.md、sbom.json、licenses.tsv、candidate.json 及 candidate.sha256。兩個 ZIP 僅包含版控內允許的原始碼、文件、測試與示範資料，需自備 Python。模型權重、第三方 Python 環境和使用者資料另行處理。從獨立可信的審核紀錄取得完整提交 SHA 及清單 SHA-256，使用已信任版本的工具核對，勿先執行待驗的程式。

```powershell
python -B -X utf8 -m tools.v2_acceptance verify D:\candidate --commit <完整提交SHA> --sha256 <清單SHA256>
```

以上尖括號需連同內容換成實際值。核對兩個 ZIP、版本及全部列管檔案。相同提交重建兩個 ZIP 應有相同 SHA-256。時間、桌機與量測會改變驗收檔和清單雜湊。隨附雜湊僅供傳輸比對。簽章機制尚未部署，規劃以獨立管道提供可信公鑰，換鑰時由舊鑰簽署交接並公告撤銷紀錄，失去信任時停止發行並重新驗證。

## 離線發行審查

### 先驗收，再交接

1. 以要交付的乾淨提交執行上面的 candidate。確認結束碼為 0，保存結果目錄、完整提交 SHA、版本及清單 SHA-256。每次重跑都會產生新清單，先前的核准不可沿用。PR 合併、版號更新或改到正式版時須重新驗收。
2. 交接清單列管的所有檔案、清單本身及空白審查表。人工核准表與結果放在受控目錄，避免提交到 Git 或 CI。請從獨立可信的審核管道取得識別值。相鄰的 candidate.sha256 只供傳輸比對。
3. 在乾淨 Windows 桌機的隔離帳戶，從**先前已信任**的工具根目錄執行。無需 Git、Node 或第三方 Python 套件。assess 會執行已核對的兩個程式包，先確認來源可信，切勿用待驗包內的程式自證。工具只在暫存副本演練，不讀取現有研究資料。下例假設已備妥 D:\candidate 和獨立的 D:\review 目錄。

```powershell
$folder = 'D:\candidate'
$commit = Read-Host '完整提交 SHA'
$version = Read-Host '候選版號，不含 v'
$manifest = Read-Host '可信候選清單 SHA-256'
$identity = @($folder, '--commit', $commit, '--version', $version, '--sha256', $manifest)
python -S -B -X utf8 -m tools.release_review assess @identity --record D:\review\trial.json
```

未附 --review 的演練一律待審。工具先比對清單、完整 SHA、版本、ZIP 與各檔案，再核對快檢、回歸套件、跳測、建置、效能預算、相依版本、啟動探測、SBOM 及授權表。通過才解壓。以 v1.49.0 產生合成資料與備份，V2 拒絕損毀檔、試還原並重新開啟，最後切回 V1，交易、回測校驗碼、報告、HTML、備份及執行編號須在本輪三步一致。每次演練會建立新的合成執行編號。

### 負責人填寫

從 review-template.json **複製一份**到 D:\review\owner.json。保留 format、commit、version 和 manifest。下列欄位由實際負責人核對，使用 UTF-8 JSON 儲存。證據欄填可追溯的審查紀錄編號或文件摘要，避免放入金鑰或私人研究資料。

|欄位|核對內容|
|---|---|
|owner、reviewedAt、decision|負責人、含時區的 ISO 8601 審查時間與決定。只有明確填 approved 才視為核准。|
|openP0、p0Evidence|未解 P0 數量必須是整數 0，附上缺陷複核依據。空白或布林值不接受。|
|cleanDesktop、desktopEvidence|確認目標桌機乾淨並通過離線演練後填 true，引用上一步的演練紀錄摘要。|
|rollbackCopy、rollbackEvidence|確認已保留可讀的舊程式、相符環境與資料副本後填 true，記錄副本校驗依據。合成測試無法代替這一步。|
|rights.project|核對兩版程式的使用和分發權利。不可因倉庫可讀而推定。|
|rights.dependencies|逐項核對 licenses.tsv 和 sbom.json，包括隨附圖表、NOTICE、backtesting 與僅供驗收的套件。|
|rights.data、rights.models|分開核對範例、新聞、資料條款及模型來源與商用權利。即使未隨附權重，仍須確認範圍並附依據。|

每類權利都需要 status、reviewer 和 evidence，只有 status 為 approved 且兩個文字欄位皆有內容才通過。licenses.tsv 保持原始盤點狀態，不得直接編輯它代替審查。人工聲明和責任人身分需由受控流程確認，程式不驗證自然人身分，也不代替授權判斷。

```powershell
python -S -B -X utf8 -m tools.release_review assess @identity --review D:\review\owner.json --record D:\review\decision.json
$recordHash = Read-Host '從可信審核紀錄取得 recordSHA256'
python -S -B -X utf8 -m tools.release_review verify @identity --record D:\review\decision.json --record-sha256 $recordHash
```

assess 每次都會重新演練，拒絕覆寫已有紀錄。將輸出的 recordSHA256 與候選識別值另存受控管道。verify 只讀複驗，不執行 ZIP。兩者都不會建立標籤、上傳或安裝。

|結束碼|處置|
|---|---|
|0|正式版號、技術證據、演練及人工審查均通過。仍由負責人另行決定發布。|
|1|校驗失敗、輸入不符、無法寫入或演練失敗。停止交接，保留原檔及終端機錯誤。|
|2|核驗完成但禁止正式發行。查看 blockers。任何 beta 都屬此類，即使人工審查已完成。|

原始 checks.json 的 releaseReady 始終是 false。正式放行只看與獨立可信雜湊一致的審查紀錄，不得只看技術驗收、CI 或 reviewApproved。

### 操作與回退

1. 停止寫入並匯出原環境備份 ZIP。另存原程式、原資料副本、校驗紀錄和舊環境相依。確認可在隔離副本重開，再開始切換。
2. 在獨立目錄解壓已核對的候選包，停止舊服務後用 `python -m quantpilot.research.ui` 啟動本機 8765。從資料維護預覽備份並試還原，核對資料筆數、報告、成交與校驗碼，確認後才切換到副本。
3. 發現差異立即停止發行與寫入，保留新版紀錄。切回原環境並停止新版服務，使用核對過的 rollback.zip 和相符的 V1 資料副本重開，複查交易與報告。禁止把 V2 資料庫交給 V1，也不自動清除任何舊檔。
