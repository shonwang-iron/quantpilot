# QuantPilot

在自己的電腦上研究台股、美股、ETF 與指數。QuantPilot 把每次研究保存成一份有日期的快照，讓你回頭查資料來源、比較兩次判斷，再用當時可取得的資料回測策略、追蹤預測誤差。

[下載正式版](https://github.com/shonwang-iron/quantpilot/releases/latest) · [研究中心手冊](RESEARCH.md) · [命令列工具手冊](docs/CLI.md) · [範例資料](examples/) · [V2 離線驗收與回退](docs/release.md) · [發行審查](docs/release.md#離線發行審查)

在「資料管理中心 → 標準資料匯入 → 財報」可[離線匯入台股月營收與美股 10-K 年營收](docs/V2-DISCLOSURES.md)，查詢缺口與比對更正版本。

## 從研究中心開始

準備 **Python 3.10 以上**和支援 JavaScript 的桌機瀏覽器。核心介面、投資學堂與下方的離線示範只用 Python 標準函式庫，不需要 API 金鑰。還沒有 Python 可先看[安裝步驟](docs/CLI.md#安裝-python)。

從 [GitHub Releases](https://github.com/shonwang-iron/quantpilot/releases/latest) 下載 **Source code (zip)** 並解壓縮，或使用已有的 Git 工作目錄。在同時看得到 `README.md` 與 `quantpilot/` 的資料夾開啟終端機。

**Windows PowerShell**

```powershell
python --version
python -m quantpilot.research.ui
```

**macOS／Linux**

```sh
python3 --version
python3 -m quantpilot.research.ui
```

終端機會印出 [http://127.0.0.1:8765/](http://127.0.0.1:8765/) 並嘗試開啟瀏覽器。請保留終端機視窗。加上 `--no-browser` 可自行開啟連結，結束時在啟動服務的終端機按 `Ctrl+C`。

### 第一次使用，先離線跑一個範例

在 **研究工具 → 觀看教學** 或 **功能介紹 → 研究工具** 開啟 EP01《第一次新聞情緒分析》。影片長 3 分鐘，含繁中字幕、合成旁白與七個可跳轉章節。影片隨專案提供，可離線播放。按「前往研究工具」後再自行執行分析。

1. 從左側進入 **研究工具**，等「套件與模型」檢查完成。
2. 資料來源選 **合成示範（無投資意義）**，情緒引擎選 **研究規則**，研究項目選 **情緒分類**。
3. 按 **執行分析**。隨附範例會顯示正向、中性、負向各 4 筆。往下看「新聞明細」可核對每筆分類，這次練習不會建立正式報告。

想先練習讀圖，可以開啟左下角 **投資學堂 → 讀懂 K 線與成交量**。試著改變前期收盤價，觀察同一根 K 線的「開至收」與「相對前收」為何會不同。

### 建立第一份研究，需要連網

從 **研究總覽 → EP02 建立第一份研究** 或 **功能介紹 → 建立第一份研究** 觀看 4 分鐘離線教學。影片以 2330 示範如何查核行情日、資料來源與缺漏，再比較本機重讀和線上更新。03:16 起的歷史比較以同一份報告的兩日行情重建，報告時間為示意值。按「開啟新增研究」只會展開表單，按「開始研究」才會連網。

從 **資料管理中心 → EP03 資料管理與缺口檢查** 或 **功能介紹 → 資料管理中心** 觀看 4 分鐘離線教學。影片以合成資料示範如何從熱圖區分開市日缺漏與休市、核對補件來源，再比對重驗結果和回測的凍結版本。按「前往資料管理中心」只會開啟頁面。跟做時請使用自己的研究快照，缺漏日期會依資料而異。

1. 在 **研究總覽** 按 **新增研究**，輸入名稱或代號，例如 `2330`、`0050`、`AAPL`、`SPY` 或 `^GSPC`。保留預設的公開資料選項，按 **開始研究**。
2. 完成後開啟 **研究報告**，先核對行情日、來源和缺漏，再看評分與情境。ETF 可查看持股與費用，指數以點數顯示，沒有公司估值或研究評分。
3. 日後按 **線上更新** 取得新快照，再到 **歷史比較** 選同一標的的兩份報告。只想查看已保存的結果時，按 **重讀本機資料**。

![QuantPilot 桌機圖表中心，左側為導覽列，日 K 線與均線旁同步顯示所選交易日的表格數值](docs/images/chart-center.png)

*圖表中心使用合成資料示範。拖曳「逐筆讀值」可對照日期、價格與均線。畫面中的價格和績效僅供操作練習。*

## 按研究問題找功能

按 `Alt+K` 搜尋側欄功能，或在左下角 **功能介紹** 搜尋操作步驟。

| 想確認的問題 | 從哪裡開始 | 可以核對的內容 |
| --- | --- | --- |
| 多檔標的最近有何變化？ | [自選與批次](RESEARCH.md#研究工作區) | 合併重複代號、逐檔更新，針對失敗項目重試 |
| 報告缺了哪些交易日或財報？ | [資料管理中心](RESEARCH.md#資料管理中心與指定區間健檢phase-334) | 指定日期範圍、檢查缺口、匯入資料或連網補件，再做健檢 |
| 如何讓 AI 檢查反方論點？ | [AI 分析](RESEARCH.md#手動使用外部-ai) | 勾選資料和方向、預覽提示詞，把外部回覆貼回原報告 |
| 哪些證據會改變原本的判斷？ | [決策摘要](RESEARCH.md#更新與正式論點) | 查來源與待審核論點。L3 重大事件須補充研究並由使用者確認 |
| 策略扣除成本後還有優勢嗎？ | [策略回測](RESEARCH.md#策略回測) | 依「資料 → 策略 → 驗證 → 結果」操作，比較基準、回撤與成交明細 |
| 事件發生後的表現與大盤差多少？ | [事件研究](RESEARCH.md#跨頁核對-ar-與-car) | 對照事件日、基準、異常報酬與累積異常報酬 |
| 如何驗證當時的預測？ | [預測追蹤](RESEARCH.md#預測追蹤中心phase-293) | 比對預測與到期結果，分開查看歷史探索及正式結算 |
| 如何練習交易和檢討決策？ | [模擬交易](RESEARCH.md#手動模擬交易與模型重新驗證phase-321) | 手動建立模擬委託並查閱紀錄，不連接券商下單 |

## 本機資料與連網範圍

- **離線可用**　閱讀已保存的報告、比較歷史快照、使用合成教材，或用已備齊的本機資料回測。資料有缺口時，先查看預檢提示。
- **公開資料**　建立研究、更新行情及連網補件會向外部來源發出請求。美股 SEC 資料需要 `SEC_USER_AGENT`。來源可能延遲、限流或缺漏，請以報告列出的日期與原文為準。
- **選用 AI**　手動產生提示詞不需要金鑰。貼到外部服務前請先確認分享內容。介面的 OpenAI 自動研究預設關閉，啟用後會傳送研究資料且可能收費。詳見[網路研究設定](RESEARCH.md#網路研究設定)。

### 備份與換機

預設的 `research_output/<市場-代號>/<時間>/` 保存 `dashboard.html`、`report.md` 和 `report.json`。`quant_output/` 存放研究目錄資料庫、資料版本與量化紀錄。使用 `--output` 指定其他目錄時，請核對[實際儲存位置](RESEARCH.md#本機儲存)。

| 要帶走什麼 | 操作 |
| --- | --- |
| 研究資料與回測紀錄 | 等工作完成，到 **資料管理中心 → 備份與跨機轉移 → 匯出完整備份 ZIP**。新電腦先預覽並試還原，再確認是否切換環境 |
| 投資學堂的進度、錯題與日誌 | 到 **投資學堂 → 學習紀錄與備份** 另行匯出 JSON。需要日誌時記得勾選 |
| 只想核對程式版本 | 使用下方的版本清單，不含研究資料 |

完整備份 ZIP 未加密，可能包含私人研究。瀏覽器草稿和偏好需要另行勾選，API 金鑰須在新環境重新設定。詳見[跨機轉移步驟](RESEARCH.md#轉移到另一台電腦)。

### 離線檢查更新

從 v1.49.0 起，開啟 **版本紀錄 → 檢查更新** 可比對執行中與磁碟上的版本。

1. 在能上網的電腦，從[正式版下載頁](https://github.com/shonwang-iron/quantpilot/releases/latest) 取得 `quantpilot-version.json`，也可以從新版研究中心匯出本版清單。
2. 將檔案帶到離線電腦，按 **匯入版本清單** 查看版本差異與更新摘要。清單未簽章，請核對來源。
3. 如需升級，先備份資料，再手動更新程式。待工作結束後按 **重新啟動服務**，核對執行版號。

[檢查更新](RESEARCH.md#離線版檢查更新)不會自動安裝程式。本機 Git 快取可能落後，手動確認後的 GitHub 查詢讀取的是 `main` 分支，可能與最新正式版不同。

## 命令列與選用套件

在專案根目錄執行。下列研究指令都會連網取得公開資料，`--no-ai` 只會停用該次付費 AI 研究。若已設定 `OPENAI_API_KEY`，省略這個參數可能產生費用。

```powershell
python -m quantpilot.research 2330 --no-ai
python -m quantpilot.research "更新研究" --no-ai
```

「更新研究」會沿用最近一次研究的標的。避免同時從介面與命令列寫入同一份研究。更多用法見[研究命令列](RESEARCH.md#命令列)和[新聞、情緒、聊天與交易模型工具](docs/CLI.md)。

### 安裝進階功能

需要 SnowNLP、VADER、Ridge 或 backtesting.py 時，可在能連網的環境執行下列步驟。已有 `.venv` 時略過第一行。安裝與啟動使用同一個 Python。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-research.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m quantpilot.research.ui
```

macOS／Linux 使用 `python3 -m venv .venv` 建立環境，後續將 `.\.venv\Scripts\python.exe` 換成 `.venv/bin/python`。

- [研究套件](requirements-research.txt) 包含 [NLP](requirements-nlp.txt)、[交易特徵](requirements-strategy.txt) 與 [事件式回測](requirements-backtest.txt)。
- [全部模型套件](requirements-all.txt) 另含 [Transformer](requirements-deep.txt) 及 [Double DQN](requirements-rl.txt)。模型權重需另外準備，研究工具使用本機模型的方式見[情緒與模型](RESEARCH.md#情緒與模型)。

## 常見問題

| 狀況 | 先檢查 |
| --- | --- |
| PowerShell 執行後沒有輸出 | 用 `Get-Command python -All` 與 `python -c "import sys; print(sys.executable)"` 核對直譯器。若已有虛擬環境，直接執行 `.\.venv\Scripts\python.exe -m quantpilot.research.ui` |
| 出現 `No module named quantpilot` | 確認終端機所在目錄包含 `quantpilot/`，解壓縮後可能還要進入下一層 |
| 沒開瀏覽器或提示服務已在執行 | 手動開啟 [本機研究中心](http://127.0.0.1:8765/)。重複啟動會沿用原服務與資料夾。若連接埠被其他程式占用，先確認占用者 |
| 找不到報告或 `research_output` | 先確認研究已完成、服務使用的輸出路徑和目前環境。合成示範不會產生研究快照 |
| 已安裝套件卻無法選取 | 到 **研究工具 → 套件與模型 → 重新檢查**。工作程序優先使用專案的 `.venv`，找不到才使用啟動服務的 Python |

## 開發與驗收

- [V2 Phase 6 可查證研究與風險](docs/V2-ASSURANCE.md)包含主張與反證審核、五期限預測實驗室、組合凍結與尾損歸因、本機健康與去識別匯出。
- [V2 Phase 5 交易與模型稽核](docs/V2-QUANT.md)說明成交對帳、跨次試驗、標註切分、候選審查與正式預測版本追溯。
- [V2 桌機研究工作區](docs/V2-WORKSPACE.md)從「圖表中心 → 開啟研究工作區」進入。編輯版面可複製圖表，比較不同 RSI 週期。各圖可全螢幕檢視、查閱來源或匯出 CSV 與 PNG。
- [V2 Phase 3 六圖連動實驗](docs/V2-CHARTS.md)記錄分組框選、鍵盤查值、復原及兩套本機圖表引擎的效能比較。
- [V2 Phase 2 本機資料服務](docs/V2-LOCAL.md)說明批次行情、健檢續傳、來源版本與 V1 備份試還原。
- [V2 Phase 0～1 對照資料與重播手冊](docs/V2-BASELINE.md)涵蓋六圖量測、MACD 版本、事件時點、日曆匯入、價格口徑和執行清單。

- [研究介面與報告](quantpilot/research/) 和 [量化模組](quantpilot/quant/) 共用本機資料。[測試案例](tests/) 包含合成資料與暫存環境。
- 安裝所需相依套件後，以 `python -B -m unittest discover -s tests` 執行測試。
- 完整離線驗收使用[驗收套件清單](requirements-acceptance.txt)、Node.js 24 與 Edge 或 Chromium。執行 `python -m tools.release_check release` 會依序進行離線測試、壓力測試和桌機瀏覽器驗證，結果保存於 `quant_output/acceptance/`。詳見[發布驗收手冊](RESEARCH.md#每次發布驗收phase-371)。

研究評分、情緒與情境估值供核對假設，不能當成上漲機率或買賣訊號。回測與模擬結果受資料完整度、成本和樣本選擇影響，歷史表現不保證未來報酬。
