# V2 Phase 3 桌機六圖連動實驗

自 Phase 4 起，請在[本機圖表中心](http://127.0.0.1:8765/#dashboard)按「開啟研究工作區」，詳見[目前操作手冊](V2-WORKSPACE.md)。以下保留 Phase 3 的功能及量測紀錄。至少需要一份本機股票或 ETF 快照。這個入口不會抓取網路行情或修改研究報告。

## 用同一個交易日核對六張圖

1. 選本機標的。預設使用最新研究快照，顯示最近一年還原日線。比較基準可用快照的大盤指數，或同市場另一份股票／ETF 的還原收盤價。第六圖顯示基準本身，不計算超額報酬。
2. 預設六圖在 A 組。可把基準改為獨立、把 RSI 改到 B 組。拖曳超過 5 像素並放開即可框選。也能指定群組後選期間或輸入起迄日期，迄日包含在內。日期對齊區間內首尾有效日，沒有交易日會提示。1 日與 5 日依有效行情筆數，其他期間依交易所當地日曆回推。「載入全期」最多約五年。
3. 游標或鍵盤焦點移到圖表，左右鍵逐日查值，Home、End 移到首尾，＋、− 縮放，Esc 取消框選或清除游標。單日資料可用日期欄或「1 日」查看。十字線對齊同日，同組缺值顯示 N/A，離開清除。復原及重做保留最近 50 步群組和範圍變更，游標不入歷史。
4. 切換引擎沿用目前區間與群組。「重讀快照」清快取後重讀此版本。切換標的、基準或重讀會重建六圖。按「返回單圖」會卸載引擎實例、取消查詢，回到原有 19 張圖的導覽。

## 資料與限制

- `POST /api/v2/market/query` 新增選用布林欄位 `linked`，僅接受 `basis=adjusted` 搭配 `linked=true`。未要求連動時沿用原回應。沿用版本、日曆、來源、半開範圍與游標，按有效日線附加 `linked.macd`（MACD 柱）、`rsi`、`mood` 和 `benchmark`。技術指標先用完整合格歷史暖機，再依日期分頁。
- 日 K、成交量、MACD 柱、RSI 14、7 日情緒及基準以主標的有效日對齊。缺完整 OHLC 的區間可退回收盤線。情緒來自研究快照的滾動七日樣本，無有效樣本留空。休市或缺漏不補價，基準只取同日。來源與觀測日數見畫面，軸距代表有效資料筆數。這是歷史探索工具，未驗證公告的盤中可得時點，不適合直接做無前視偏誤的訊號測試。
- 每次切換等待 100 ms 合併快速輸入。相同環境、快照、標的、口徑、時區、日期與欄位共用在途工作，另選基準時獨立按其版本取數。最後一個訂閱者離開才取消。核對世代、版本與標的，已載入資料縮放不發請求。每個查詢器以序列化長度估算 8 MiB 的結果快取，離開實驗即釋放。
- 桌機原生 JavaScript，無 npm 或 CDN 執行依賴。兩套引擎按需載入，單圖仍使用原生 SVG。保留使用者可切回的單圖路徑。實驗區以 Lightweight Charts 為預設，ECharts 保留為比較選項，後續可獨立更換。

## 驗收重播

```powershell
python -m unittest tests.test_linked_charts tests.test_v2_platform
python -m tools.release_check linked
python -m tools.release_check release
```

`linked` 沿用隔離瀏覽器與本機 HTTP 服務。先查實際的測試快照，再注入固定的六組各 1,260 點合成序列，將它們轉為 OHLC、成交量、指標、刻意缺一天的情緒與基準。只在測試頁攔截行情。固定輸入 SHA-256 為 `9aa07fadb699c8fe208a349283ae438a17d10e77584bdeb5ef1edb274774487a`。與舊版 60 點 SVG 重播的可視密度及工作量不同。

| 驗收 | 預期與實測 |
| --- | --- |
| SHELL-014 | 1280 和 640 CSS 像素（等效 200% 放大）亮暗兩色，Tab 可見焦點，控制項中心未被遮住。狀態文字對比至少 4.5、焦點框至少 3。鍵盤可換標的、查值、返回單圖。 |
| DASH-001 | 2023-03-01 到 04-30 框選後五圖同步，獨立基準保持原狀。復原、重做、重設一年一致，初載一次、縮放零次查詢。 |
| DASH-002 | 03-01 有值，03-02 情緒 N/A。每幀合併重複輸入，核對引擎實際橫座標，離開後清除。另以單元測試檢查兩組、獨立、重入與歷史上限。 |
| DASH-005 | 故意讓 2330、0050 晚於 AAPL 回應，只留下 AAPL。載入、空資料及失敗時不留舊圖。驗證同鍵共用、最後取消、失敗可重試。 |

### 效能紀錄

2026-12-29，Edge 159.0.4402.78 無頭模式，1280 × 900，停用 GPU。Python 3.14.9，Node v24.24.0，介面建置 `82aa23c2a311554a`。時間單位均為毫秒。

| 引擎 | 啟動 | 掛載 P50 | 游標 P95 | 框選 P95 | 長任務次數 | 最長任務 | 最大幀距 |
| --- | --- | ---: | ---: | ---: | --- | ---: | ---: |
| ECharts | 冷 | 271.2 | 34.5 | 49.9 | 4 / 4 / 4 | 150.0 | 166.7 |
| ECharts | 熱 | 192.1 | 34.3 | 37.2 | 3 / 3 / 3 | 105.0 | 100.1 |
| Lightweight Charts | 冷 | 217.9 | 34.6 | 52.6 | 3 / 1 / 2 | 53.0 | 66.7 |
| Lightweight Charts | 熱 | 189.2 | 34.6 | 38.6 | 0 / 0 / 0 | 0.0 | 50.1 |

兩套均達到本輪游標 P95 低於 50 ms、框選 P95 低於 100 ms、無超過 200 ms 的單一長任務。ECharts 本輪框選稍快，Lightweight Charts 冷啟動較快且長任務較短，因此後者作為本實驗的日線預設。

每套三輪。冷啟動在清快取並進入單圖後開始，熱啟動在同頁返回再開。兩者都含 100 ms 合併等待、合成回應解析、六圖掛載及兩幀等待。每列啟動 3 次、游標 45 次、框選 9 次。長任務按輪列出次數，最長任務與最大幀距為三輪最大值。環境負載會改變結果，此批資料無法代表所有裝置或行情密度。原始 JSON 與截圖在本機 `quant_output/acceptance/`。

## 隨附來源與聲明

- [Apache ECharts 5.6.0](https://www.npmjs.com/package/echarts/v/5.6.0) 使用原始 dist 檔，附 [LICENSE](../quantpilot/research/vendor/echarts/LICENSE.txt)、[NOTICE](../quantpilot/research/vendor/echarts/NOTICE.txt) 及 [D3 聲明](../quantpilot/research/vendor/echarts/LICENSE-d3.txt)。
- [TradingView Lightweight Charts™ 5.0.9](https://www.npmjs.com/package/lightweight-charts/v/5.0.9) 使用獨立瀏覽器版，附 [LICENSE](../quantpilot/research/vendor/lightweight-charts/LICENSE.txt) 和 [NOTICE](../quantpilot/research/vendor/lightweight-charts/NOTICE.txt)。Copyright (с) 2025 TradingView, Inc. [TradingView](https://www.tradingview.com/) 連結需手動點擊。
- 兩套均隨附 Apache-2.0 授權文字。更新前核對 npm 套件的 SHA-512 與對應版本聲明，更新單元測試的 JS SHA-256，重跑離線驗收。頁面依本機服務啟動時的檔案計算 SRI。
