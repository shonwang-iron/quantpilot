# QuantPilot 命令列工具手冊

[回到專案首頁](../README.md) · [啟動桌機研究中心](../README.md#從研究中心開始) · [個股、ETF 與指數命令列](../RESEARCH.md#命令列)

這裡收錄可獨立執行的 Python 模組。所有範例都從專案根目錄執行，`examples/` 指的是[專案範例資料夾](../examples/)。若已建立虛擬環境，請統一使用 `.\.venv\Scripts\python.exe`（Windows）或 `.venv/bin/python`（macOS／Linux）。

| 目的 | 先看這裡 |
| --- | --- |
| 準備環境 | [安裝 Python](#安裝-python) · [選擇套件](#安裝專案套件) |
| 整理新聞 | [收集與清理](#多來源新聞收集與情緒分析前處理) · [輸入格式](#執行前準備) |
| 分析文字 | [基準方法](#基準情緒方法與訓練資料) · [NLP 套件](#使用-python-nlp-套件) · [深度學習](#深度學習情緒分析) |
| 驗證策略 | [方法比較](#台股情緒方法比較與策略回測) · [交易特徵](#情緒與詞彙向量作為交易特徵) · [事件式回測](#使用現有套件的事件式回測框架) |
| 互動查詢 | [財務比率](#nlp-財務比率會話聊天機器人雛形) · [新聞與情緒](#聊天機器人公司產業新聞與情緒) |
| 訓練交易代理 | [Q-learning](#強化學習交易策略政策制定參數最佳化回溯測試) · [Double DQN](#深度強化學習案例交易代理與已實現-pnl) |

## 用隨附資料試跑

在 Windows PowerShell 執行下列指令即可離線測試三種基準情緒方法。macOS／Linux 可將 `python` 換成 `python3`。若目錄已有同名輸出檔，請換一個檔名。

```powershell
python -m quantpilot.sentiment --input examples/news_demo.csv --train examples/train_demo.csv --output sentiment-demo.jsonl
```

每行輸出對應一則新聞。檢查 `supervised`、`unsupervised_cluster` 和 `unsupervised_lexicon` 即可比較三種方法。其他章節的 RSS 收集、遠端財務查詢、套件安裝和首次下載模型需要網路。

## 安裝 Python

下方所有進入目錄的指令都使用示意路徑，請替換為 repo 存放在電腦上的實際完整路徑（包含 quantpilot 資料夾），不要直接照貼示意路徑。

新環境可先選 Python 3.13 的一般版本（非 free-threaded 版本），再依功能安裝專案套件。以下以 3.13 示範；若使用其他版本，請替換指令中的版本號並確認套件支援。已安裝 Python 的使用者可先執行版本確認，無須重複安裝。

### Windows：官方 Python install manager

1. 開啟 [Python 官方 Windows 下載頁](https://www.python.org/downloads/windows/)，下載並安裝 Python install manager（也可透過 Microsoft Store 安裝）。
2. 安裝完成後重新開啟 PowerShell，執行以下指令安裝 Python 執行環境並確認版本。`pymanager` 用來避免與舊版 `py` launcher 的管理命令混淆。

```powershell
pymanager install 3.13
py -3.13 --version
py -3.13 -m pip --version
```

3. 進入專案，建立虛擬環境並更新 pip：

```powershell
Set-Location "C:\repo\存放在電腦上的實際路徑\quantpilot"
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe --version
```

若使用舊版 `.exe` 安裝程式，請選符合電腦架構的 installer，並勾選 **Add python.exe to PATH**；安裝後重新開啟 PowerShell，再確認 `py -3.13` 或 `python` 是否可用。新的 install manager 安裝介面與舊版 installer 不同。

若指令無法辨識，先重新開啟終端機；再依 [Python 官方 Windows 安裝與疑難排解](https://docs.python.org/3/using/windows.html) 檢查 App execution aliases 與 PATH。舊 launcher 占用 `py` 時可用 `pymanager exec -3.13 --version` 確認 install manager 的執行環境。

### macOS：官方安裝程式

1. 開啟 [Python 官方 macOS 下載頁](https://www.python.org/downloads/macos/)，選 Python 3.13 的 macOS installer（`.pkg`）。universal2 安裝程式支援 Apple Silicon 與 Intel，仍需確認該版要求的 macOS 版本。
2. 開啟 `.pkg` 並依安裝精靈完成安裝。
3. 在 Finder 的 `/Applications/Python 3.13/` 執行 **Install Certificates.command**，完成官方安裝程式的 HTTPS 憑證設定；RSS 收集與模型下載會使用 HTTPS。步驟見 [Python 官方 macOS 說明](https://docs.python.org/3/using/mac.html)。
4. 重新開啟 Terminal，確認版本並建立專案虛擬環境：

```sh
python3.13 --version
python3.13 -m pip --version
cd "/repo/存放在電腦上的實際路徑/quantpilot"
python3.13 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python --version
```

若 `python3.13` 無法辨識，確認安裝成功，並查看安裝目錄中的 Update Shell Profile.command，再重新開啟 Terminal。使用明確版本的指令可避免誤用電腦上既有的其他 Python。

### 安裝專案套件

虛擬環境建立後，依功能選擇套件清單。基準情緒分析及 RSS 收集不用額外套件：

| 功能 | 套件清單 |
| --- | --- |
| SnowNLP／VADER 情緒分析 | requirements-nlp.txt |
| TF-IDF／Ridge 交易特徵 | requirements-strategy.txt |
| backtesting.py 回測 | requirements-backtest.txt |
| Transformer 深度學習情緒 | requirements-deep.txt |
| Double DQN 深度強化學習交易 | requirements-rl.txt |

例如安裝回測套件：

```sh
# macOS
.venv/bin/python -m pip install -r requirements-backtest.txt
```

```powershell
# Windows
.\.venv\Scripts\python.exe -m pip install -r requirements-backtest.txt
```

後面的 `python3`／`py -3` 基準指令，可改用上述虛擬環境 Python 路徑，確保使用同一個環境。直接執行虛擬環境 Python 不需要啟用腳本，也不需要修改 PowerShell 執行政策。若 `.venv` 已存在，先確認其中的 Python 版本；建立環境時不會自動把舊環境升級為新的 Python 版本。

## 命令列功能清單

| 類別 | 已實作功能 |
| --- | --- |
| 新聞收集 | 中央社／Yahoo 股市 RSS、CSV／JSONL 匯入、原始資料累積與來源報告 |
| 新聞前處理 | HTML 清理、Unicode 正規化、時間統一、完全去重、品質檢查、來源與實際取得時間保留 |
| 基準情緒分析 | 情緒詞典、監督式 Naive Bayes、TF-IDF＋K-means 分群及詞典情緒解讀 |
| Python NLP | SnowNLP 中文情緒／斷詞／繁簡轉換、VADER 英文情緒分析 |
| 深度學習 | 可選多語言 DistilBERT／FinBERT、批次推論、三類機率及長文截斷標記 |
| 方法比較 | 情緒一致率、accuracy、macro-F1、各類別 precision／recall／F1 與混淆矩陣 |
| 交易特徵 | 情緒統計＋TF-IDF、Ridge 報酬預測、只用情緒／只用詞彙／合併特徵的消融比較 |
| 強化學習 | Q-learning 基準與 Double DQN 買進／賣出／持有代理、驗證集調參、獨立測試回測及政策匯出 |
| 時序驗證 | 逐期以已完成歷史資料訓練，詞彙表、IDF 及標準化僅在訓練資料擬合 |
| 策略回測 | 期間報酬比較及 backtesting.py 引擎、下一根開盤成交、持有根數、資金配置與雙邊成本 |
| 回測報告 | 扣成本報酬、最大回撤、勝率、交易數、交易明細、資金曲線與訊號對齊表 |
| 財務聊天 | 終端機互動、公司名稱／代號辨識、同公司追問、跨公司比較、比率定義及有來源的數值檢索 |
| 財務資料 | 證交所本益比／股價淨值比／殖利率快取；ROE、毛利率、EPS 等可透過標準 CSV／JSON 匯入 |
| 新聞聊天 | 公司／產業新聞檢索、對話中更新 RSS、逐則情緒與樣本分布、對話脈絡及來源失敗提示 |
| 跨平台操作 | Windows／macOS Python 安裝、虛擬環境、各功能套件及執行指令 |

### 驗證狀態與目前範圍

- 執行 `python -B -m unittest discover -s tests` 可檢查資料處理、研究介面、時序限制、回測成交及聊天功能。完整驗證請使用已安裝全部依賴的虛擬環境。
- 已實際驗證多來源 RSS 收集、新聞 NLP 分析、證交所正式財務資料、公司追問及產業新聞更新。
- 交易特徵與回測以合成資料驗證流程；尚未以真實台股資料證明策略收益。
- Transformer 介面測試使用模擬模型；尚未驗證真實深度模型推論與準確率提升。
- 聊天機器人目前為終端機原型，尚無網頁介面、歷史期間對話查詢或自動下單。
- 產業關聯採關鍵字篩選；情緒模型仍需領域人工標註驗證，不可將分數直接視為交易建議。

## 執行前準備

### 基準情緒方法與訓練資料

- **監督式**：Multinomial Naive Bayes，以人工標註新聞訓練，輸出 negative / neutral / positive、類別機率及情緒分數。
- **非監督式學習**：TF-IDF 與 spherical k-means，依新聞文字相似度分成最多三群，再以群內詞典情緒平均解讀群組。群組可能反映主題而非情緒；正負標籤來自詞典解讀，不是分群自行學到的語義。
- **非監督／免標註基準**：情緒詞典計分，輸出情緒、分數及命中詞。這是規則式方法，不是從未標註資料學習的分群模型；分群本身也不能直接決定正負情緒。

準備 UTF-8 CSV，新聞檔包含 `text`，訓練檔包含 `text,label`，標籤必須涵蓋三種類別。其他新聞欄位（例如 id、日期、來源）會保留。

```csv
text,label
公司獲利成長,positive
公司虧損惡化,negative
公司公布股東會日期,neutral
```

### 新聞輸入與執行目錄


安裝 Python 3，確認終端機可以執行 Python。基準分析與比較工具只使用標準函式庫，不需要第三方套件；啟用深度學習時請依下方說明安裝。

將 `news.csv` 與 `labeled_news.csv` 放在專案根目錄（與 README.md 同一層）。`news.csv` 範例：

```csv
text
公司獲利成長
公司虧損惡化
公司公布股東會日期
```

`labeled_news.csv` 使用上方的 `text,label` 格式。CSV 請儲存為 UTF-8 或 UTF-8 BOM。以下指令必須在專案根目錄執行；輸出檔案若已存在會被覆寫。

## macOS（Terminal）

開啟 Terminal，進入專案並確認 Python 版本：

```sh
cd "/repo/存放在電腦上的實際路徑/quantpilot"
python3 --version
```

同時執行監督式、非監督式分群及詞典分析：

```sh
python3 -m quantpilot.sentiment --input news.csv --train labeled_news.csv --output sentiment.jsonl
```

沒有標註資料時，僅執行分群與詞典分析，`supervised` 輸出 `null`：

```sh
python3 -m quantpilot.sentiment --input news.csv --output sentiment.jsonl
```

執行測試及查看結果：

```sh
python3 -m unittest discover -s tests
cat sentiment.jsonl
```

## Windows（PowerShell）

開啟 PowerShell，將下方路徑替換成 Windows 上的實際專案路徑：

```powershell
Set-Location "C:\repo\存放在電腦上的實際路徑\quantpilot"
py -3 --version
```

同時執行監督式、非監督式分群及詞典分析：

```powershell
py -3 -m quantpilot.sentiment --input news.csv --train labeled_news.csv --output sentiment.jsonl
```

沒有標註資料時，僅執行分群與詞典分析，`supervised` 輸出 `null`：

```powershell
py -3 -m quantpilot.sentiment --input news.csv --output sentiment.jsonl
```

執行測試及以 UTF-8 查看結果：

```powershell
py -3 -m unittest discover -s tests
Get-Content -Encoding UTF8 sentiment.jsonl
```

若無法辨識 `py`，但 `python --version` 顯示 Python 3，可將上述 `py -3` 改為 `python`。若兩者皆無法執行，請先安裝 Python 3 並確認其命令可在終端機使用，再重新開啟 PowerShell。

## 常見問題

- `No module named quantpilot`：確認目前目錄為專案根目錄，且其下有 `quantpilot` 資料夾。
- 找不到 CSV：確認檔名與所在目錄，或在 `--input`、`--train` 後指定完整路徑；含空白的路徑需加雙引號。
- 訓練資料缺少類別：`label` 必須包含 `negative`、`neutral`、`positive` 三種類別，且每類至少一筆有效新聞。
- 只想確認指令參數：macOS 執行 `python3 -m quantpilot.sentiment --help`，Windows 執行 `py -3 -m quantpilot.sentiment --help`。

## 輸出與限制

輸出每行一則 JSON，`supervised` 與 `unsupervised_lexicon` 分別保留結果。分數範圍為 -1 到 1：Naive Bayes 使用 P(positive) − P(negative)，詞典使用命中詞極性平均。兩種分數不可視為同一尺度的信心水準。無已知詞或無詞典命中時回傳 neutral 與明確 status，表示缺乏證據。

`unsupervised_cluster` 包含群組編號、詞典解讀標籤及群內平均分數。分群對整批輸入重新擬合，群組編號在不同批次之間不可比較；使用確定性的最遠點初始化與最多 100 次迭代，適合小型基準分析。

這些是可解釋的基準模型，尚未用真實新聞驗證。正式使用前應準備獨立人工標註測試集，以時間切分並去除重複新聞，檢查 macro-F1、各類別 precision/recall 及混淆矩陣。Naive Bayes 機率未校準；詞典、簡單否定規則及中文字元切詞不能可靠處理反諷、複雜否定或事件對不同公司的影響。上面的三筆資料僅說明格式，不足以訓練實用模型。


## 深度學習情緒分析

使用預訓練 Transformer，依上下文產生三類情緒機率。預設為 [多語言 DistilBERT](https://huggingface.co/lxyuan/distilbert-base-multilingual-cased-sentiments-student)，中文新聞可先使用此模型作為深度學習基準；它不是針對台灣財經新聞微調的模型，繁體中文效果需要實際驗證。英文財經新聞可指定 [FinBERT](https://huggingface.co/ProsusAI/finbert)。推論介面依據 [Transformers 官方文件](https://huggingface.co/docs/transformers/main_classes/pipelines)。

建議依上方 Python 安裝章節建立獨立環境，並確認 PyTorch／Transformers 支援所選的 Python 版本。以下指令均在專案根目錄執行。

### macOS

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-deep.txt
.venv/bin/python -m quantpilot.sentiment --input news.csv --deep-learning --output sentiment.jsonl
.venv/bin/python -m unittest discover -s tests
```

Apple Silicon 若 PyTorch 支援 MPS，可在分析指令加上 `--device mps`；預設 CPU 不要求 GPU。

### Windows（PowerShell）

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-deep.txt
.\.venv\Scripts\python.exe -m quantpilot.sentiment --input news.csv --deep-learning --output sentiment.jsonl
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

直接使用虛擬環境中的 Python，無須啟用 PowerShell 啟用腳本。使用 NVIDIA GPU 時，須先安裝適用的 CUDA 版 PyTorch，再指定 `--device cuda:0`。

### 選項與結果

- `--deep-learning`：啟用模型。首次執行會從 Hugging Face 下載模型與 tokenizer；後續可使用本機快取。新聞推論在本機執行。
- `--deep-model ProsusAI/finbert`：切換英文財經模型，也可指定相容的本機模型目錄。模型的 `id2label` 必須明確對應三種情緒名稱。
- `--batch-size 8`：每批新聞數量；記憶體不足時可降至 1。
- `--max-length 512`：最大 token 數，包含特殊 token，且不超過模型支援上限。超過長度只分析前段，輸出 `status: truncated`。完整長文需另行切段與驗證聚合方式。
- 可同時加上 `--train labeled_news.csv`，比較 Naive Bayes 與深度學習輸出。`--train` 只訓練 Naive Bayes，不會微調 Transformer。

新增的 `deep_learning` 欄位包含 `label`、`probabilities`、`confidence`、`score`（P(positive) − P(negative)）、模型名稱、原始 token 數與截斷狀態。未啟用時為 `null`。機率與 confidence 未校準，不能當成準確率；程式也不會將模型錯誤偽裝成 neutral。

此整合使用現有模型推論，尚未以專案新聞資料驗證準確率提升。正式比較請使用同一份獨立人工標註測試集，計算 macro-F1 與各類別 precision/recall；若要提高特定財經領域的效果，後續需要足量標註資料進行微調。單元測試使用模擬模型驗證整合邏輯，不代表已執行真實模型推論。


## 台股情緒方法比較與策略回測

| 方法 | 優點 | 比較時須注意 | 策略研究用途 |
| --- | --- | --- | --- |
| 情緒詞典 | 快速、可解釋、免訓練 | 否定、語境與新詞可能誤判 | 作為成本低的基準 |
| Naive Bayes | 可用領域標註資料訓練 | 依賴標註品質，弱於複雜語境 | 檢查領域標註是否有幫助 |
| TF-IDF + K-means | 可觀察新聞群組 | 群組通常可能反映主題；情緒仍依賴詞典 | 作為探索性對照，不是獨立情緒真值 |
| 多語言 DistilBERT | 可使用上下文 | 繁體中文財經需驗證；長文可能截斷 | 與基準比較是否改善分類與交易績效 |
| FinBERT | 英文財經領域模型 | 不能直接當成台股中文模型 | 有英文新聞時另行比較 |

### 資料與時間規則

每次比較一個標的，請先篩選與該公司相關的新聞。`--news` CSV 需有 `text,available_at`；`label` 可選，提供後才能計算分類指標。`available_at` 是實際取得新聞、可產生訊號的時間，必須含時區（台股使用 `+08:00`）。資料依時間排序，完全相同的文字只保留最早一筆；近似轉載仍需自行清理。

`--train` CSV 需有 `text,available_at,label`。所有訓練新聞必須早於第一筆進場時間，且不能與評估新聞文字重複。訓練標註也必須在回測起點前可取得。模型於回測期間固定，不會拿未來標註重訓。

`--periods` CSV 指定實際可成交的進出場時間與價格：

```csv
symbol,entry_at,exit_at,entry_price,exit_price
DEMO,2026-01-06T09:01:00+08:00,2026-01-07T09:01:00+08:00,100,102
```

價格請使用與進出場時點一致的資料，並一致處理除權息、拆股與股利；本工具不自動調整。隔日交易可用次日同一時點出場，持有數日則延後出場時間。交易期間不可重疊；一個標的每期至多一筆持倉。範例時間與價格都是合成資料。

只有嚴格早於進場的新聞可產生訊號；每筆新聞在第一次可用的交易期間使用一次。同期間多則新聞取平均情緒分數。請讓評估新聞從研究起始日開始，避免第一期混入過久的舊新聞；本版沒有自動新聞衰減。分群在每期只使用當時已取得的歷史新聞重新擬合，不使用 `sentiment.jsonl` 中整批擬合的群組，避免未來資訊洩漏。

### 執行比較

以下範例純粹驗證流程，不是投資績效證據。`examples/` 中的新聞、標註及價格均為合成資料。

macOS：

```sh
python3 -m quantpilot.compare --news examples/news_demo.csv --train examples/train_demo.csv --periods examples/periods_demo.csv --threshold 0.2 --cost-bps 10 --output comparison.json
```

Windows PowerShell：

```powershell
py -3 -m quantpilot.compare --news examples/news_demo.csv --train examples/train_demo.csv --periods examples/periods_demo.csv --threshold 0.2 --cost-bps 10 --output comparison.json
```

加入深度學習比較（先安裝 requirements-deep.txt；Windows 改用虛擬環境 Python）：

```sh
.venv/bin/python -m quantpilot.compare --news news_eval.csv --train train_history.csv --periods periods.csv --deep-model lxyuan/distilbert-base-multilingual-cased-sentiments-student --threshold 0.2 --cost-bps 10 --output comparison.json
```

`--deep-model` 可重複指定以比較多個三類情緒模型；請確認每個模型適用於輸入新聞語言。若沒有訓練資料可省略 `--train`，結果不包含 Naive Bayes。

### 策略與績效解讀

預設做多／空手：平均情緒分數大於 threshold 時做多，其餘空手；無新聞也空手。每期進場與出場後歸零，下一期重新判斷；資金逐期複利。`--allow-short` 才啟用負面訊號放空，但未模擬台股融券可用性、借券費、漲跌停與成交限制。

`--cost-bps` 是每邊有效成本，每筆完整交易扣兩次，涵蓋自訂手續費、滑價與交易稅的近似值。若買賣成本不對稱，可把完整來回成本除以二作為此參數。10 bps 只是流程範例，不是台股適用成本建議；請依交易標的、券商及交易方式設定。工具假設可按指定價格完整成交，不含容量、市場衝擊、隔夜跳空成交限制與閒置資金利息。

`comparison.json` 提供：

- 人工標註對照：accuracy、macro-F1、每類 precision/recall/F1、support 及混淆矩陣；缺少人工標註時為 null。
- 方法間的情緒標籤一致率，以及每期訊號、部位、成本前後報酬。
- 成本前後總報酬、期末資金最大回撤、完整交易數、勝率及交易期間占比。
- 同期間每期做多並完整出場的基準與空手基準。做多基準不是連續買入持有；區間外報酬不計入。

`untruncated_ok_news` 表示狀態為 ok 的新聞數，並非準確率；分群的情緒解讀仍來自詞典。最大回撤只觀察各期間結束時的資金，無法顯示持倉期間內的回撤。不計算年化 Sharpe，因為使用者提供的期間可能不等長。

各方法的分數尺度不同，先用固定門檻對照，再於獨立驗證期間分別選定門檻，最後用未參與選擇的測試期間比較。不要在同一段測試資料反覆調參後挑最高報酬；分類 F1 高也不代表可獲利。時間順序切分的原則見 [scikit-learn 官方文件](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.TimeSeriesSplit.html)。此工具檢查資料時間，但無法驗證新聞的真實首次取得時間或預訓練模型的歷史可用性；使用回測當時尚未發布的模型，結果只能視為回溯研究。

目前未提供真實台股回測結論。應以獨立期間的扣成本報酬、回撤、交易數及不同市場階段穩定性決定是否值得繼續研究。回測為假設績效，與實際交易表現不同，參考 [SEC 投資人績效說明](https://www.investor.gov/introduction-investing/general-resources/news-alerts/alerts-bulletins/investor-bulletins-47)。


## 情緒與詞彙向量作為交易特徵

新增 `quantpilot.feature_strategy`：使用 Ridge 正則化迴歸預測每個持有期間的價格報酬，不把正面情緒直接等同上漲。每期彙整在進場前已取得且尚未使用的新聞，建立以下特徵：

- 情緒平均值、情緒分散程度、正面／負面／中性新聞比例。
- `log(1 + 新聞數)` 與有效且未截斷的情緒結果比例。
- TF-IDF 詞彙向量，使用現有英文詞及中文字元 unigram／bigram 切詞，預設最多 2,000 維。這是稀疏詞彙向量，尚未加入 Word2Vec 或 Transformer 語意 embedding。

預設情緒由詞典產生；可用 `--deep-model` 改為 Transformer，並安裝 requirements-deep.txt。此流程不使用人工新聞 label 作為交易特徵，也不使用未來價格作為輸入特徵。迴歸目標為 `exit_price / entry_price - 1`，僅供監督式訓練及事後評估。

### 安裝與執行

在專案根目錄執行。新聞與價格使用前述 `available_at` 及進出場 CSV 格式，資料應同時涵蓋訓練與後續測試期間；所有時間必須包含時區，且一次只研究一個標的。以下資料為合成範例，12 個期間中後 6 個用來測試；日期與價格不代表真實台股交易。

macOS：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-strategy.txt
.venv/bin/python -m quantpilot.feature_strategy --news examples/feature_news_demo.csv --periods examples/feature_periods_demo.csv --test-start 2026-01-23T09:01:00+08:00 --min-train 3 --output feature_comparison.json
.venv/bin/python -m unittest discover -s tests
```

Windows PowerShell：

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-strategy.txt
.\.venv\Scripts\python.exe -m quantpilot.feature_strategy --news examples/feature_news_demo.csv --periods examples/feature_periods_demo.csv --test-start 2026-01-23T09:01:00+08:00 --min-train 3 --output feature_comparison.json
.\.venv\Scripts\python.exe -m unittest discover -s tests
```

正式研究請替換為歷史資料，省略 `--min-train 3` 以使用預設最少 30 個歷史期間；30 只是最低樣本門檻，並非足以支持 2,000 維模型或交易結論的保證。

### 逐期訓練與消融比較

每個測試進場時點，使用出場時間**嚴格早於進場**的全部歷史期間重新訓練（expanding window）。TF-IDF 詞彙、IDF、情緒特徵標準化與 Ridge 係數均只使用當時的訓練資料。後續測試期間已出場的結果可以用於下一期重訓，這是逐期更新的策略，不是固定模型留出測試。前處理與資料洩漏原則見 [scikit-learn 官方文件](https://scikit-learn.org/stable/common_pitfalls.html#data-leakage)。

報告在相同測試期間比較六組策略：

| 名稱 | 輸入與行為 |
| --- | --- |
| sentiment_only | 只用七個情緒／新聞統計特徵 |
| words_only | 只用 TF-IDF 詞彙向量 |
| combined | 合併情緒統計與 TF-IDF |
| historical_mean | 用已完成歷史期間平均報酬預測 |
| long_every_period | 每個評估期間做多並完整出場 |
| cash | 全程空手 |

前三組採相同 Ridge 設定，藉此檢查合併特徵是否比單組特徵提供更好的樣本外預測與交易績效。合併不一定較好；高維詞彙特徵可能過擬合。

### 決策與可設定參數

預設做多／空手，條件為 `預測報酬 > 2 × cost-bps / 10000 + edge`。`--edge` 預設 0.001（額外要求 0.1% 預測淨報酬），`--cost-bps` 預設 10 僅為示範，台股成本需自行設定。無新新聞時，四組預測策略皆空手。

- `--alpha 1`：Ridge 正則化強度，必須大於零。
- `--max-features 2000`：TF-IDF 維度上限；資料較少時可降低。
- `--min-train 30`：最少已完成歷史期間；不足的測試期會跳過並記錄。
- `--test-start`：含時區的測試起點。
- `--deep-model lxyuan/distilbert-base-multilingual-cased-sentiments-student`：改用深度情緒特徵。

報告包含預測 MAE／RMSE、扣成本前後報酬、最大回撤、交易數、勝率、每期特徵、預測值、訓練筆數、詞彙數及最近訓練出場時間。向量依每期訓練詞彙表重新建立；報告不展開所有稀疏向量。無有效文字的訓練資料使用零詞彙特徵及截距基準。

調整 alpha、詞彙維度、edge 與成本前，先保留獨立驗證期間，再鎖定設定測試後續期間。未加入超參數搜尋、成交限制、新聞時間衰減、持倉期間內價格路徑、保存模型或即時下單；交易成本與期間邊界假設與前述回測一致。預訓練模型在歷史上的可用性、新聞與價格品質仍需自行驗證。

單元測試以真實 scikit-learn 迴歸驗證整合、訓練時序、未來資料不影響過去決策與成本。範例僅驗證流程，尚無真實台股資料證明合併特徵提升收益。


## 多來源新聞收集與情緒分析前處理

新增 `quantpilot.news_data`，只使用 Python 標準函式庫。支援 RSS／Atom 收集及 CSV／JSONL 匯入。預設來源設定位於 `examples/rss_sources.json`：

- [中央社 RSS 服務](https://www.cna.com.tw/about/rss.aspx)：產經證券，`https://feeds.feedburner.com/rsscna/finance`。
- [Yahoo 股市 RSS 服務](https://tw.stock.yahoo.com/rss-index)：台股動態，`https://tw.stock.yahoo.com/rss?category=tw-market`。

RSS 主要包含標題、摘要與文章連結，本程式不抓取文章全文。這兩個官方 RSS 的免費使用規範限私人／非商業用途，請保留來源；商業策略用途須確認授權。來源條款見中央社上述服務頁及 [Yahoo 使用說明](https://tw.stock.yahoo.com/rss-help)。設定檔可替換為已取得授權的 HTTPS RSS／Atom。

### 收集、清理、分析

請先建立 data 資料夾。collect 會**追加**到原始 JSONL，而 prepare 會讀取累積資料、重新產生去重後的 CSV。重跑收集可保留首次取得時間，不需另外的第三方套件。

macOS：

```sh
mkdir -p data
python3 -m quantpilot.news_data collect --sources examples/rss_sources.json --raw-output data/news_raw.jsonl --report data/collection_report.json
python3 -m quantpilot.news_data prepare --input data/news_raw.jsonl --output data/news_clean.csv --report data/quality_report.json
python3 -m quantpilot.sentiment --input data/news_clean.csv --output data/news_sentiment.jsonl
```

Windows PowerShell：

```powershell
New-Item -ItemType Directory -Force data
py -3 -m quantpilot.news_data collect --sources examples/rss_sources.json --raw-output data/news_raw.jsonl --report data/collection_report.json
py -3 -m quantpilot.news_data prepare --input data/news_raw.jsonl --output data/news_clean.csv --report data/quality_report.json
py -3 -m quantpilot.sentiment --input data/news_clean.csv --output data/news_sentiment.jsonl
```

需要深度情緒時，安裝 requirements-deep.txt，以虛擬環境 Python 執行最後一個指令並加 `--deep-learning`。本次實際收集的 data/news_sentiment.jsonl 僅執行詞典與分群，supervised 與 deep_learning 為 null；新聞尚無人工情緒標註。

collect 的來源報告列出各來源成功／失敗、筆數與取得時間；來源失敗不會丟失其他來源的成功資料，但指令以非零狀態結束，方便偵測缺失。每個來源有 20 秒 timeout 與 5 MiB 上限。若整批來源都失敗，本次不新增新聞；舊 raw 資料仍保留，不應誤認為本次的新資料。尚未加入排程、API 金鑰來源或重試機制。

### 匯入與篩選

可重複指定 input 合併不同的 CSV／JSONL：

```sh
python3 -m quantpilot.news_data prepare --input data/news_raw.jsonl --input vendor_news.csv --keyword 台積電 --keyword TSMC --output data/tsmc_news.csv --report data/tsmc_quality.json
```

多個 keyword 採任一命中；這是文字篩選，不是公司實體辨識，仍需人工檢查關聯性。匯入資料必須有帶時區的 `available_at`，及 `text` 或 `title`／`summary`。建議另附 `source,url,published_at,label`；label 可省略。available_at 必須是可信的實際取得時間，程式不會用發布時間補填或替使用者推定歷史可用時間。

### 前處理與品質紀錄

- 清除 HTML 標籤、script／style、控制字元與多餘空白，進行 Unicode NFKC（如全形數字與百分比）正規化。保留否定詞、標點、數字、百分比與中英混合內容，不自動翻譯或轉換繁簡體。原始文字保留在 raw JSONL。
- RSS／Atom 發布時間統一為含時區的 UTC；缺少或無法解析則留空並標記。available_at 是每個來源完整讀取後的實際時間；發布晚於取得的資料進入品質報告，不輸出到分析 CSV。
- 依清理後文字 casefold 雜湊做完全去重，保留最早 available_at 與當時的 title、summary、url、label。不同來源的相同內容可合併；不同摘要或近似轉載仍會保留。URL 移除 utm、fbclid、gclid 與 fragment，但保留文章識別參數；相同 URL 的不同文字視為不同版本。
- 保留來源、連結及資料 ID；sources 記錄所有重複來源，僅供追溯，包含可能較晚才取得的資訊，**不可直接作為過去策略的來源數特徵**。
- 空文字、短於 min-chars（預設 4）、無有效取得時間、無效 label、未命中 keyword 等記錄，列入報告並附原始索引。沒有命中不等於沒有新聞，需看報告原因。
- 重複內容的人工標籤若互相衝突，清空 label 並標記 conflicting_labels，需人工處理後才可用於監督式訓練。不以未來取得的標籤補填較早記錄。

news_clean.csv 可直接供 sentiment、compare 及 feature_strategy 使用。資料時間採 UTC ISO 8601，分析工具會依時區正確比較；Excel 可讀取 UTF-8 BOM CSV。本工具不會自動移除來源署名、造成人工標註、推定缺失時間、擷取股價或把今日抓取的歷史文章當成過去已取得的新聞。

首次實際驗證收集中央社 20 則及 Yahoo 股市 50 則，共 70 則，清理後保留 69 則（完全重複 1 則、拒絕 0 則）。這是一次收集快照，不是完整歷史資料，也不是單一公司的篩選資料；請先依標的篩選，並累積有可信時間的新聞及相應價格，再進行台股回測。資料位於 data/，已排除於 Git 追蹤。


## 使用 Python NLP 套件

新增 `quantpilot.nlp_sentiment`，支援 [SnowNLP](https://github.com/isnowfy/snownlp) 中文情緒與斷詞，以及 [VADER](https://github.com/cjhutto/vaderSentiment) 英文詞典／規則式情緒。原先的 Transformers 深度學習介面仍可透過 `--deep-learning` 使用。

SnowNLP 會先透過套件的 han 功能轉為簡體，再進行情緒分析與中文斷詞；原始新聞 text 保持不變。其預訓練情緒模型主要使用商品評論，不能視為財經新聞專用模型。VADER 主要針對英文社群文字，沒有中文情緒能力。兩者均需人工標註新聞評估後才能判定適用性。

### 安裝與新聞分析

macOS，在專案根目錄執行：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-nlp.txt
.venv/bin/python -m quantpilot.sentiment --input data/news_clean.csv --nlp-backend auto --output data/news_nlp_sentiment.jsonl
```

Windows PowerShell：

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-nlp.txt
.\.venv\Scripts\python.exe -m quantpilot.sentiment --input data/news_clean.csv --nlp-backend auto --output data/news_nlp_sentiment.jsonl
```

`auto` 對含漢字的新聞使用 SnowNLP，其餘使用 VADER。可指定 `snownlp` 或 `vader` 固定方法；指定方法與輸入語言不適用時會停止，而不是把中文送入 VADER 後誤當 neutral。中英混合文字採 SnowNLP，但標記 `mixed_language`，其英文片段的情緒不會額外分析，適用性仍需人工檢查。

輸出新增 `nlp_sentiment`：

- SnowNLP：positive_probability 為套件的正面機率，score 為 `2 × probability − 1`。大於 0.6 標為 positive、小於 0.4 標為 negative，其餘為 neutral。neutral 是人為設置的區間，不是模型學到的第三類；probabilities 為 null，避免誤作三類機率。tokens 為簡體中文斷詞結果。
- VADER：score 為 compound（-1 到 1）；>= 0.05 為 positive、<= -0.05 為 negative，其餘 neutral。components 保留 pos、neu、neg、compound；這些分量不是三類分類機率，probabilities 為 null。tokens 僅為英文詞抽取，情緒本身使用 VADER 的原文分析。
- 每筆結果包含 backend、normalization 與 status。未啟用 NLP 時欄位為 null。分數不是準確率，且不同方法的尺度與中性門檻不可直接互換。

### 比較及交易特徵

比較詞典、分群、Naive Bayes（若有 train）與 NLP 套件情緒：

```sh
.venv/bin/python -m quantpilot.compare --news news_eval.csv --periods periods.csv --nlp-backend auto --output nlp_comparison.json
```

交易特徵改用 NLP 套件情緒（另需安裝 requirements-strategy.txt）：

```sh
.venv/bin/python -m quantpilot.feature_strategy --news news_history.csv --periods periods.csv --test-start 2026-10-01T09:01:00+08:00 --nlp-backend auto --output nlp_feature_comparison.json
```

Windows 以 `.\.venv\Scripts\python.exe` 取代 `.venv/bin/python`。feature_strategy 的 `--nlp-backend` 與 `--deep-model` 擇一；sentiment 與 compare 可以同時輸出多種方法。交易向量仍使用前述 TF-IDF 切詞，NLP tokens 目前作為輸出與檢查資訊，不會自動改變詞彙向量。

NLP 方法不需要人工訓練檔即可推論，但這是套件已訓練模型／內建詞典的結果。若要改善台股財經效果，需要領域標註資料、獨立驗證期間及扣成本績效比較；本次新增的是工具整合，不能預先宣稱提升分類準確率或交易收益。


## 使用現有套件的事件式回測框架

新增 `quantpilot.backtest`，以 [backtesting.py](https://kernc.github.io/backtesting.py/doc/backtesting/backtesting.html) 與 pandas 執行逐根 OHLC 回測。這與前面的期間報酬比較工具互補：前者研究特徵與預測，這個引擎負責訊號對齊、現金、整股部位、成交、持有期間與交易成本。

### 安裝及合成範例

macOS：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-backtest.txt
.venv/bin/python -m quantpilot.backtest --prices examples/ohlc_demo.csv --signals examples/signals_demo.csv --hold-bars 1 --output-dir data/backtest_demo
```

Windows PowerShell：

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-backtest.txt
.\.venv\Scripts\python.exe -m quantpilot.backtest --prices examples/ohlc_demo.csv --signals examples/signals_demo.csv --hold-bars 1 --output-dir data/backtest_demo
```

examples/ohlc_demo.csv 與 signals_demo.csv 完全為合成資料，用來驗證框架；不是台股歷史行情或獲利證據。建議依上方 Python 安裝章節建立獨立環境，並執行 `.venv/bin/python -m unittest discover -s tests`（Windows 替換 Python 路徑）驗證安裝環境。

### 價格與訊號介面

價格 CSV 必須包含帶時區的 open_at、close_at 與 Open、High、Low、Close；Volume、symbol 可選：

```csv
symbol,open_at,close_at,Open,High,Low,Close,Volume
DEMO,2026-01-05T09:00:00+08:00,2026-01-05T13:30:00+08:00,100,102,99,100.5,100000
```

open_at 表示該根實際開盤時點，close_at 表示資料完整可用時點；不能只提供未標時區的日期。資料需至少四根、時間不重複／不重疊、OHLC 價格合法，且一次只含一個標的。請自行確認價格的股利、除權息及拆股處理方式一致。

訊號 CSV 需有 `available_at,score`，available_at 是實際可取得訊號的時點。score 可為情緒分數，或以小數表示的預測報酬，但必須依其語義設定門檻。請先篩選與交易標的相關的新聞，並使用去重後資料；引擎不會自動辨識公司或去除輸入訊號重複。

可直接使用現有情緒 JSONL：

```sh
.venv/bin/python -m quantpilot.backtest --prices prices.csv --signals data/news_nlp_sentiment.jsonl --method nlp_sentiment --threshold 0.2 --hold-bars 2 --output-dir data/nlp_backtest
```

也可使用 feature_strategy／compare 的比較 JSON（不是 JSONL），指定方法：

```sh
.venv/bin/python -m quantpilot.backtest --prices prices.csv --signals feature_comparison.json --method combined --threshold 0.003 --hold-bars 1 --output-dir data/feature_backtest
```

比較報告 adapter 使用每期 entry_at 當作預測最早可用時間，不會把預測提前到前一天。由於本框架於價格棒完成後才下單，實際進場可能晚於原報告的 entry_at；持有區間與研究目標可能改變，不能直接重現或等同原報告的績效。實務上最好將實際產生的樣本外預測保存為有可信 available_at 的訊號 CSV。

### 成交及風險假設

在每根 close_at 嚴格之前新取得的訊號取平均；剛好等於 close_at 的訊號延後到下一根判斷。於該根完成後送出市場單，使用**下一根 Open**成交（trade_on_close=False）。夜間新聞在下一根收盤前彙整、再於其後一根開盤成交；此版不在開盤前另行決策，屬保守且較慢的訊號流程。

第一根為引擎暖機，不交易；該根訊號與早於價格資料範圍的訊號不補用，會記錄在 signal_quality。持有期間內的新訊號仍按時間消耗，但不加碼，也不提前改變出場。每次最多一筆做多部位，沒有訊號或分數未超過 threshold 時空手。

- `--cash 1000000`：起始資金。
- `--allocation 0.9`：每筆使用可用資金的比例（0 到 1，不含邊界）；引擎以整股交易，不要求整張，適用台股零股研究假設。
- `--hold-bars 1`：在下一根開盤進場，持有一根後於再下一根開盤出場；設 2 表示持有兩根。日線可對應隔日／數日，仍依實際提供的價格棒計數。
- `--threshold 0.2`：僅在 score 大於門檻時進場；若分數是報酬預測，門檻應改成同尺度的小數，例如 0.003 僅為示範。
- `--cost-bps 10`：每次進場與出場的名目金額各扣此比例。請把完整來回手續費、交易稅與滑價的估計折算為對稱有效成本；不是精確的台股非對稱稅費模型，也不是建議的成本值。

沒有足夠後續價格棒完成持有的訊號不再進場，避免在最後一根強制用已知價格回填成交。若有持倉，正常送出市場出場單，在後續真實價格棒 Open 成交。框架不模擬漲跌停不能成交、停牌、量能容量、市場衝擊、放空、槓桿或即時下單。

### 回測輸出

- report.json：參數、訊號範圍／暖機診斷、總報酬、最大回撤、交易數、勝率、Profit Factor、持倉時間占比與期末資金；未定義／無限的數值輸出 null。
- trades.csv：逐筆整股數量、進出場時間／價格、手續費、PnL、交易報酬等引擎資料。
- equity.csv：逐根資金／回撤曲線。
- aligned_signals.csv：每根 close_at、平均訊號與新聞數，便於檢查時間對齊。

交易時間是實際 Open 的時間；equity.csv 的索引是該根 open_at，但 Equity 是該根收盤估值，解讀時請對照 aligned_signals.csv 的 close_at。持倉中以 Close 估值，最大回撤也以逐根收盤資金觀察，不是棒內最低點。Buy & Hold Return 是引擎的價格基準，不包含相同部位配置與交易成本，不能直接當成公平的可交易淨績效基準。

預設不列出年化 Sharpe，避免把未經驗證的非等間隔資料年化。調整持有期間、門檻與成本應使用獨立驗證區間，保留未參與調整的後續期間測試。這個框架驗證成交與時間機制，但不能保證輸入預測沒有訓練洩漏，也不會以合成範例宣稱策略有效。


## NLP 財務比率會話聊天機器人雛形

新增 `quantpilot.financial_chat`：終端機互動聊天，辨識公司名稱／代號、財務指標及追問，從結構化資料檢索數值。SnowNLP 提供中文斷詞；公司與指標解析採可檢查的規則式 NLU，不使用生成模型猜測數字。`--nlp simple` 可改用標準函式庫模式。

### 啟動與資料來源

先依 Python 安裝章節建立 .venv，安裝 requirements-nlp.txt。

macOS，查詢證交所正式資料：

```sh
.venv/bin/python -m pip install -r requirements-nlp.txt
.venv/bin/python -m quantpilot.financial_chat --twse --refresh
```

Windows PowerShell：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-nlp.txt
.\.venv\Scripts\python.exe -m quantpilot.financial_chat --twse --refresh
```

證交所來源為 [官方 OpenAPI](https://openapi.twse.com.tw/)，使用 `/v1/exchangeReport/BWIBBU_ALL`，提供上市股票日資料的本益比、股價淨值比、殖利率。名稱依官方 Name 欄位辨識。首次連線或 --refresh 才下載，後續可讀 `data/financial_ratios.json` 快取；回覆永遠顯示資料期間與實際取得時間。快取不代表即時資料；刷新失敗時直接報錯，不會無提示使用舊資料。

免網路合成示範（不是真實公司／數值）：

```sh
.venv/bin/python -m quantpilot.financial_chat --data examples/financial_demo.csv
```

Windows 替換虛擬環境 Python 路徑；不安裝 NLP 套件時可用 `python3 -m quantpilot.financial_chat --data examples/financial_demo.csv --nlp simple`（Windows 使用 py -3）。

### 對話範例

正式資料可以問：

```text
你：台積電本益比是多少？
你：那殖利率呢？
你：台積電和聯發科的股價淨值比
你：什麼是本益比？
你：重設
你：exit
```

合成資料改問「範例半導體本益比」、「那 ROE 呢？」。每則有數值的回答包含公司、代號、指標、單位、期間、口徑、取得時間與 HTTPS 來源。資料缺少的比率／無效值會明確顯示，不把缺失當作零，也不補出未提供的數字。

單次查詢可指定 `--question "2330 本益比"`。公司脈絡只存在當次互動程序的記憶體，不保存聊天記錄；重設會清空脈絡。未知公司不會自動套用上一家公司的資料。沒有指定公司時，只有可辨識的追問或單純指標名稱才沿用公司脈絡。

### 擴充財務指標

可匯入有來源的 CSV／JSON，支援 pe、pb、dividend_yield、roe、gross_margin、operating_margin、net_margin、eps、current_ratio、debt_ratio。官方日資料只有前三項；ROE 等需另外取得財報來源，不能由三項行情比率推算。

標準資料每列至少包含：

```csv
symbol,company,aliases,metric,value,unit,period,available_at,source_url,basis,is_demo
DEMO1,範例半導體,示範半導體|Demo Semiconductor,roe,16,%,2026-Q2,2026-08-10T08:00:00+08:00,https://example.com/synthetic-financial-data,合成季度數值,true
```

- period 為 YYYY-MM-DD 或 YYYY-Q1 至 YYYY-Q4；available_at 必須為帶時區的實際取得時間。
- aliases 可用 `|` 分隔公司別名；symbol 必須為字串以保留前導零。
- 指標單位：pe、pb、current_ratio 為「倍」；殖利率、ROE、各利潤率、debt_ratio 為「%」（例如 16 表示 16%，不是 0.16）；eps 為「元/股」，來源與 basis 需註明貨幣及基本／稀釋口徑。
- 同公司／指標／期間不可重複；不同版本或口徑請先整理。is_demo=true 的數字會明確標為合成示範。

### 原型範圍

這是財務資料檢索原型，尚無網頁介面、語音、生成式 LLM、多使用者帳號、投資建議生成或下單功能。支援資料中最新期間的查詢；不解析指定歷史／相對期間，不能把最新數字當成「去年」資料。跨公司比較會列出每筆期間與口徑，不自動斷言不同期間的公司誰較便宜。它目前只提供已有資料中的股票／指標，不包含所有 ETF、衍生工具或上櫃股票。

預訓練 NLP 僅輔助文字處理，所有數值均來自來源記錄；公司別名不完整、複雜句型或語意不明時會請使用者指定公司／指標。回覆可作為查詢入口，交易研究仍需結合價格、風險、新聞及獨立回測，不能只依單一比率決定買賣。


## 聊天機器人：公司／產業新聞與情緒

財務聊天原型現可接入 ChatNews，重用多來源 RSS、前處理及既有情緒模型。預設使用本機資料；在問題中加入「抓取」「更新」或「最新」才重新抓 RSS。只有提供 news-sources 才啟用抓取，來源設定沿用官方 RSS 與其使用規範。

macOS（先安裝 requirements-nlp.txt）：

```sh
.venv/bin/python -m quantpilot.financial_chat --twse --news-data data/news_clean.csv --news-sources examples/rss_sources.json --news-nlp-backend auto
```

Windows PowerShell：

```powershell
.\.venv\Scripts\python.exe -m quantpilot.financial_chat --twse --news-data data/news_clean.csv --news-sources examples/rss_sources.json --news-nlp-backend auto
```

對話範例：

```text
你：台積電新聞
你：那情緒如何？
你：抓取最新台積電新聞並分析情緒
你：半導體產業新聞
你：那情緒如何？
你：金融產業新聞
你：重設
```

也可先查公司比率再追問「那新聞情緒呢？」。一次查一家公司的新聞或一個產業，避免把多家公司情緒混成同一家公司結果；財務與新聞問題請分開提出。未知公司不會套用舊公司脈絡。

### 新聞及情緒設定

- `--news-data`：現有新聞 CSV／JSONL；明確指定的檔案不存在時報錯，不會無提示當成沒有新聞。
- `--news-sources`：含 name、url 的 RSS JSON。新抓資料追加至 `--news-raw`（預設 data/news_raw.jsonl），保留首次取得時間，重新清理／去重。
- `--news-limit 5`：最多展示並分析的最新匹配新聞數（1 至 20）。統計只包含展示樣本，不是全部來源或產業的情緒。
- `--news-days 7`：最近幾日的窗口。優先依發布時間篩選；缺少發布時間則以取得時間，並顯示缺失。未來發布／取得的資料不會顯示。對話不解析「最近 30 天」等自訂時間句型，請用此參數設定窗口。
- `--news-nlp-backend auto`：使用 SnowNLP／VADER。省略情緒模型選項則使用既有詞典；不安裝 NLP 套件時需另指定 `--nlp simple`。
- `--news-deep-model lxyuan/distilbert-base-multilingual-cased-sentiments-student`：改用既有 Transformer，需另裝 requirements-deep.txt；與 news-nlp-backend 擇一。

### 關聯與回覆

公司查詢使用財務資料中的名稱、代號及 aliases，並以最長公司名稱解決短名稱重疊，降低把另一家公司當成查詢公司的情況。新聞內容中的純數字需具有明確代號、括號或 .TW 語境才視為股票代號，避免把股價數字當成公司代號。別名不完整或文章未提及名稱／代號時可能漏掉新聞；僅提及公司也不代表事件直接影響該公司。

產業為可編輯的關鍵字表，預設半導體、金融、人工智慧、航運、電動車。中英關鍵字支援邊界檢查（例如 AI 不會命中 chair），但不是正式產業分類或語意檢索；相關性需人工檢查。

回覆逐則顯示標題、來源連結、發布／取得時間、情緒標籤、分數與需檢查狀態，另提供正面／中性／負面數量及平均分數。機器人不生成未來源支持的新聞摘要；分析的是 RSS 標題／摘要，不抓全文。SnowNLP 為商品評論領域的預訓練模型，實際財經新聞可能出現明顯誤判，即使分數接近 ±1 也不是準確率。

更新報告寫入 raw 同資料夾的 chat_collection_report.json。部分來源失敗會在回答中說明，成功資料與累積快取仍可查詢；整批沒有取得資料時回覆失敗，不把快取當成本次成功更新。無匹配只代表來源快照、窗口與關鍵字下沒有結果，不代表市場沒有新聞。

免網路示範：

```sh
python3 -m quantpilot.financial_chat --data examples/financial_demo.csv --news-data examples/chat_news_demo.jsonl --nlp simple --news-days 365 --question "範例半導體新聞"
```

Windows 把 python3 改為 py -3。此範例為合成資料，窗口相對執行時間；資料日期在 2026-10-06，日期過久時需調整示範資料或窗口。真實驗證曾成功查詢台積電快取新聞，以及更新中央社／Yahoo 來源後查詢半導體新聞；這是流程驗證，不是對模型準確率或市場情緒的驗證。


## 強化學習交易策略：政策制定、參數最佳化、回溯測試

`quantpilot.rl_strategy` 提供表格型 Q-learning 原型，只需 Python 標準函式庫。演算法參考 [Watkins 與 Dayan 的 Q-learning 論文](https://www.gatsby.ucl.ac.uk/~dayan/papers/wd92.html)。這是有限狀態的強化學習基準，另有下節 Double DQN 深度強化學習實作，PPO 尚未加入。

1. **政策制定**：狀態包含新聞平均情緒（±0.2 分箱）、最近一個已完成期間報酬（±0.5% 分箱）及是否有新新聞。動作為空手或做多；用 epsilon-greedy 探索與 Bellman 更新學習 Q 表，未知狀態及同分時空手。新聞取得時間必須嚴格早於進場，歷史報酬必須在進場前已完成。
2. **參數最佳化**：只在訓練集更新 Q 表，搜尋學習率 alpha、折扣 gamma、探索率 epsilon；以驗證集「扣成本總報酬 − 最大回撤絕對值」選擇參數。同分取首個組合。跨訓練／驗證或驗證／測試邊界且尚未完成的期間會排除。所選政策保留訓練結果，不用驗證集重訓。
3. **回溯測試**：凍結選定政策，在獨立測試期間執行；輸出扣成本報酬、最大回撤、交易數、勝率、期間曝險比例，並與每期做多及空手比較。測試期的已完成報酬可更新下一期觀測狀態，但不更新政策或挑選參數。

獎勵為 `log(1 + 淨報酬)`；做多淨報酬為 `exit_price / entry_price - 1 - 2 * cost_bps / 10000`。每期是一筆獨立、全資金、可分割單位的來回交易，依輸入 `exit_at` 固定出場，沒有跨期間持倉。不是逐根 K 棒的 backtesting.py 成交模擬；尚未建模整張／零股限制、滑價、成交量或稅率差異。`cost-bps` 是每邊成本，應依市場與交易方式自行設定；預設值不代表台股完整交易成本。

沿用交易特徵功能的新聞 CSV 與單一標的、不重疊持有期間 CSV。持有隔日或數日由 `entry_at`／`exit_at` 與實際可成交價格決定。以下資料為合成示範，包含非交易日，不能作為台股績效證據。

macOS：

```sh
.venv/bin/python -m quantpilot.rl_strategy \
  --news examples/feature_news_demo.csv \
  --periods examples/feature_periods_demo.csv \
  --validation-start "2026-01-23T00:00:00+08:00" \
  --test-start "2026-02-01T00:00:00+08:00" \
  --episodes 200 --seed 42 --cost-bps 10 \
  --output-dir data/rl_demo
```

Windows PowerShell：

```powershell
.\.venv\Scripts\python.exe -m quantpilot.rl_strategy `
  --news examples/feature_news_demo.csv `
  --periods examples/feature_periods_demo.csv `
  --validation-start "2026-01-23T00:00:00+08:00" `
  --test-start "2026-02-01T00:00:00+08:00" `
  --episodes 200 --seed 42 --cost-bps 10 `
  --output-dir data/rl_demo
```

可用 `--alphas "0.1,0.3" --gammas "0,0.9" --epsilons "0.1,0.3"` 指定搜尋清單。每個分割至少需要 2 個完整期間，僅供小型示範；真實研究需要更多歷史資料、多個時間窗口及多個種子驗證，避免反覆觀看測試結果調參。

輸出 `policy.json`（Q 表、狀態定義、動作、獎勵與參數）、`report.json`（分割筆數、排除筆數、所有驗證搜尋結果及測試基準比較）、`decisions.csv`（逐期動作、毛／淨報酬、資金曲線）。政策可用 `choose(policy['q_table'], state)` 查詢；CLI 目前執行完整研究流程，尚無獨立載入政策交易或自動下單介面。

已驗證固定種子重現、雙邊成本、終止狀態更新、未知狀態空手、跨分割排除及測試報酬不影響政策／參數搜尋。小量歷史資料的有限分箱不保證符合 Markov 假設，也不保證收斂或實際獲利。


## 深度強化學習案例：交易代理與已實現 PnL

`quantpilot.deep_rl` 實作 PyTorch **Double DQN**，包含經驗回放、目標網路、Huber loss、Adam 與梯度裁切。三種離散動作適合以 DQN 家族建立基準，但沒有任何模型可事先保證「目前最適合」或最佳獲利；需在相同資料、成本及時間分割下比較。Double DQN 的動作選擇／價值評估分離參考 [原始論文](https://arxiv.org/abs/1509.06461)。

| 案例元件 | 實作方式 |
| --- | --- |
| 代理 | 單一標的、單一單位、做多／空手的交易代理 |
| 動作 | `hold=0`、`buy=1`、`sell=2`；禁止裸賣、重複買進與末根開倉 |
| 狀態 | 窗口內相鄰歷史收盤價差的 `sigmoid((close[t]-close[t-1])/price_scale)`；window 個價差需 window+1 根收盤價 |
| 獎勵 | 買進及持有為 0；賣出為 `賣出價×(1−成本率) − 買進價×(1+成本率)` 的已實現貨幣 PnL |
| 環境 | 歷史 OHLC 市場模擬，使用前根收盤後的觀測，在下一根開盤成交 |
| 政策 | 兩層 ReLU MLP 預測三個動作的 Q 值，以庫存／可用資金遮罩限制動作 |
| 參數最佳化 | 只在訓練期更新網路；驗證期比較 learning-rate、gamma，依扣成本報酬減最大回撤絕對值選擇 |
| 回溯測試 | 凍結選定網路，獨立測試期間與買進持有一單位、空手比較 |

原始環境獎勵始終保留貨幣 PnL，CSV 的買進／持有 reward 均為 0；訓練時固定除以初始資金以穩定數值，不對虧損截斷，也不使用測試資料估計尺度。每個分割最後一根若有持倉，遮罩限定為**賣出**，在該根開盤平倉並記錄 `forced_exit=true`；因此終止平倉也是有 PnL 獎勵的賣出事件。每個分割重新開始資金及庫存，歷史價格可用於下一分割的窗口暖機，政策不重訓。前根收盤時間必須嚴格早於下一根開盤時間。

價差狀態忠於案例，不加入庫存或買入成本特徵；動作遮罩會使用庫存與資金，因此仍可能存在部分可觀測性。同樣價格窗口可能有不同買入成本，這是本設計限制。預設 `price-scale=1`；高價或大幅波動資料可能令 sigmoid 飽和，可事先設定尺度，不能依測試收益調整。

### 安裝與執行

價格格式沿用 `examples/ohlc_demo.csv`：單一標的、含時區的 `open_at,close_at` 與 `Open,High,Low,Close`，可加 `Volume,symbol`。以下只是 16 根合成價格棒的流程示範，並非實際台股學習效果。

macOS：

```sh
.venv/bin/python -m pip install -r requirements-rl.txt
.venv/bin/python -m quantpilot.deep_rl \
  --prices examples/ohlc_demo.csv --window 3 \
  --validation-start "2026-01-15T00:00:00+08:00" \
  --test-start "2026-01-21T00:00:00+08:00" \
  --episodes 50 --batch-size 4 --hidden 32 --seed 42 \
  --cash 10000 --cost-bps 10 --output-dir data/dqn_demo
```

Windows PowerShell：

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-rl.txt
.\.venv\Scripts\python.exe -m quantpilot.deep_rl `
  --prices examples/ohlc_demo.csv --window 3 `
  --validation-start "2026-01-15T00:00:00+08:00" `
  --test-start "2026-01-21T00:00:00+08:00" `
  --episodes 50 --batch-size 4 --hidden 32 --seed 42 `
  --cash 10000 --cost-bps 10 --output-dir data/dqn_demo
```

`--learning-rates "0.001,0.0003" --gammas "0.9,0.99"` 指定驗證搜尋；預設 CPU 訓練。macOS 的 PyTorch wheel 支援範圍依 Python／作業系統版本而異；若安裝失敗，請查閱 [PyTorch 官方安裝頁](https://pytorch.org/get-started/locally/) 選擇支援版本。每個分割至少兩根可交易價格棒，訓練前另需 window+1 根暖機價格；若沒有真正完成梯度更新，程式會拒絕宣稱訓練完成。

輸出 `policy.pt`（網路權重與設定）、`report.json`（搜尋、訓練更新數／loss、測試與基準）、`decisions.csv`（觀測／成交時間、動作、獎勵、資金與權益）、`trades.csv`（已實現損益與強制平倉標記）。可在 Python 載入自己產生的政策：

```python
import torch
from quantpilot.deep_rl import network, greedy
checkpoint = torch.load("data/dqn_demo/policy.pt", map_location="cpu", weights_only=True)
model = network(checkpoint["config"]["window"], checkpoint["parameters"]["hidden"])
model.load_state_dict(checkpoint["state_dict"])
model.eval()
# state 與 mask 可由相同設定的 TradingMarket.observation()／mask() 取得
# action = greedy(model, state, mask)
```

本案例固定交易一單位，沒有槓桿、放空、整張限制或自動下單。股價／成本應使用一致單位並妥善處理公司行動。曝險可能只占資金一小部分，報酬不能直接與全資金策略比較；雙邊 cost-bps 預設不代表完整台股成本，未建模滑價及流動性。稀疏已實現獎勵可能學到一直空手，這是可觀察結果，不應用測試集反覆挑選模型來修飾。

上述示範曾在 macOS／CPU 的 PyTorch 環境驗證梯度更新、政策匯出與重載。合成資料結果僅驗證實作流程，無法證明真實台股績效或模型優於其他演算法。
