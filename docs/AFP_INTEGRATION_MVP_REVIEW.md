# AFP Studio — P0–P4 內部候選交付記錄

更新：2026-11-15。此為內部開發候選，尚未完成擁有人 UAT；不能當作公開發布或實體設備驗收。

## 來源與隔離

兩個專案均在 D 槽 `codex/afp-studio-isolated`。Host 基線 main 為 `2c5d75147ed35ae2561dde4ac099d06e74be152c`，AFP 基線 main 為 `ba005f9a52f7f342708af28247d6b1e3311c4cc0`；兩個 main 均未改動。

本機 checkpoints：host 計劃／P0 `c84a357`、P2 `0373ad0`；AFP P0 `11628ec`、P1 `3de9f92`、報表 logical identity `061d74d372ef0706682b8dcc56fd22f952227ac6`。P3/P4 最終 checkpoint 以本文件提交所在的 Git HEAD 為準。公開版本仍為 v3.1.3。沒有推送、合併、PR、安裝包或 Release。

C 槽來源及客戶檔案未修改；`BOCHK.pdmp` 未讀取、搬移或提交。

## 實作

P0–P2 詳見 [基線](AFP_INTEGRATION_P0_BASELINE.md)、[headless engine](AFP_INTEGRATION_P1_HEADLESS.md)、[Windows 隔離](AFP_INTEGRATION_P2_ISOLATION.md)。只有一套 AFP parser／index／renderer／preflight／profile schema／report engine；host 不載入 AFP 的 Flask／WebView 或引擎依賴。

P3/P4 新增原生 AFP Studio 工作區，包含獨立分頁、開檔設定、standard／RDW、外部 FormDefs staging、頁碼導覽、PNG preview、Structure／Media／Resources／Preview findings、preview-text search、Preflight、未知量顯示、AFP printer profile 編輯／匯入／儲存及 CSV／Excel 報表。基本導覽是虛擬頁碼清單，未提供整份文件的縮圖瀏覽器。

主要修改：`ui/workspace_modes.py`／`workspace_mode_controller.py`／`command_bar.py` 處理第三模式及指令隔離；`auth/application.py` 接回既有 access revocation／admission；`afp/` 分開快照、protocol、worker、supervisor、原生 model／preview、profile UI、背景報表及 source guard；CI／來源契約納入新模組。沒有改 PDF engine、生產批准、專案格式或 host dependencies。

沒有 Send to PDF／Designer、共用 Undo、Workflow node 或 AFP 生產授權；P5 以後仍須另批。Frozen AFP 入口刻意停用，直到獨立 runtime／授權／打包驗收完成。

## 審查與修補

獨立整體審查提出兩項 P1、三項 P2；全部先重現再修補：

- 多個報表匯出完成前不得關閉 Session／刪除 pane；涵蓋兩種完成次序及分頁／整個程式關閉。
- 登入失效會取消 AFP 佇列及背景匯出，阻止新工作；最後發布再次檢查現有 local admission。沒有修改 Supabase API、登入規則或 production authorization。
- 取消排隊 profile 可重試，超大 request 在改變 Session 狀態前拒絕。
- CSV／Excel 保留原始檔名、路徑及 digest，與 staging path 分開。
- 資源清單顯示 displayed／total；截短時明示 Partial 並指向完整報表。

另補上共用 64 MiB decoded-image LRU，隱藏 scene 釋放 pixmap，oversize active image 不 cache；此限制不是整個 host 的 RSS 上限。

## 驗證證據

- P1 Studio 完整回歸：500 passed、5 skipped；報表身分修補後再次完整執行，結果相同。
- readAFP：243 passed、15 skipped、3 xfailed。其後未修改 parser／renderer／依賴，沒有重複此未受影響 suite。
- P2：35 passed、1 skipped，包含 100 次真實開關；另一次獨立 100 次開關亦通過。Windows Job Object 記憶體限制、owned child 清理、五秒取消與 crash 隔離已測。
- 審查修補後 AFP／登入相關合併：50 passed。
- Windows Qt 100／150／200% DPI：各 8 passed。首輪快捷鍵測試未啟用目標視窗而失敗；保留原始記錄，補足 fixture 前置條件後全數通過。這些是程式化 native-platform 測試，沒有人工確認畫面。
- Ruff、新模組來源契約及文件相對連結已通過；最後完整 host 模組及大型量測結果在收尾時補錄。

主程式完整回歸採既有 `scripts/regression_suite.py` 每模組獨立執行。中斷後只補跑缺少／失敗及受後續修補影響的模組，保留兩次 result.json 與 XML。最初 PS workflow 一次 WinError32，未改 PDF／PS engine；完整該模組重跑 5 passed。Designer 入口名稱回歸曾失敗，已恢復正常寬度的全名並保留窄窗主要控制項；原始失敗沒有刪除或改成 skip。

本機 logs／XML／量測在 `build/probes/afp-integration/`，不提交原始本機設定或測試產物。

### 最終驗證補錄

主程式最終合併證據涵蓋 **237 個模組、3,693 passed、5 skipped、0 failures／errors**。原始與續跑證據保留，Designer 入口修補後完整該模組 2 passed，最終工作區模式完整模組 42 passed。最後 runtime／worker／UI／report 重驗 21 passed（含 100 次開關），viewport host 流程另 14 passed。不是把舊失敗文件改成成功。

大型量測先揭露 A4 的 resvg fitting 會把 794×1122 取成 794×1123；新增測試先失敗，再以明確 viewport 保留原始 viewBox／比例修正。AFP 完整 suite 最終 **503 passed、5 skipped**，checkpoint `fe30c983547bb5eb847b7d85b5f78f6ec11328e7`。

另發現 Windows venv python.exe 是啟動器，會令 processId／memory 指向 stub。已直接啟動同一個 CPython 3.12.14 base interpreter，以 `-S` 加上 **AFP 專用 site-packages**，不載入 host site-packages。如此 Job Object 在 engine import 前綁定實際引擎，且記憶體計量不漏掉子程序。記憶體測試先重現僅約 0.8 MiB 的錯誤 stub 值，修正後完整 runtime 回歸通過；先前該組量測無效，沒有拿來計作改善。

修正後在沒有同時執行完整回歸的環境，對每個 case 的 direct API 與 IPC 各跑五次，共 **60 次**。資料是簡單合成 A4，以下為「快照準備至首個 PNG 產物就緒」中位數，並非螢幕完成繪製或真實客戶工作速度：

| 頁數 | standard API／IPC（秒） | RDW API／IPC（秒） |
| --- | --- | --- |
| 1,000 | 0.093／0.398 | 0.096／0.359 |
| 10,000 | 0.344／0.612 | 0.370／0.625 |
| 20,000 | 0.615／0.893 | 0.641／0.897 |

最終 20,000 頁 IPC P95 nearest-rank 為 standard 1.032 秒／RDW 0.944 秒；所有 case 的 warm render 最大 37.8 ms，Qt heartbeat interval 最大 24.2 ms；實際 worker private-memory **取樣值**最高 56.25 MiB（不是 peak RSS）。詳細 raw measurements／summary 在 `benchmarks-final/`。未量測完整 PDFViewer 的 startup 前後差異、真實資源密集文件、實際高峰記憶體及全部 150／200／300 DPI export 門檻；不能以這些簡單 fixtures 宣稱所有性能目標達成。

## 決策與限制

- 本機完整 Windows 證據取代無推送授權下不能重跑的遠端 CI gate，只適用內部開發；不宣稱 GitHub CI 已通過。
- 歷史 standalone browser fetch failure 未確定根因；新的 native transport 不使用該路徑。
- 沿用 DocumentStore reservation 與 publication lock；不新建生產真實來源。若並發假設不成立仍可能有外部檔案競爭，因此保留 alias／hardlink／late-source／取消 barrier 測試。
- source 開發模式沿用既有 local admission；frozen 缺 auth config fail closed。Runtime 打包仍未驗收。
- 2 GiB 是新工作 admission 門檻，不是所有 worker 的共同 hard cap；每 worker 1 GiB hard limit。Active oversize preview 可以超過 64 MiB。
- 巨型 pytest parameter 使用短 ID，以免 Windows 環境變數過長；不縮減測試資料。誤解析的本輪暫存只在核對範圍、無連結／追蹤檔案及逐檔 SHA256 後歸位至 probes，沒有批量刪除 Windows Temp。
- 原生畫面工具的 setup 故障，未取得可審查的 native 截圖；不以 offscreen 或 DPI 測試冒充人工視覺驗收。
- 真實客戶 AFP、printer／RIP／inserter、native macOS／Linux、multi-monitor、host crash、部分 reparse 權限及完整性能門檻仍未驗收。擁有人可能發現平台／設備／複雜資源問題，故不開放公開發布 gate。
- Reviewer 對上述外部／後續 gate 未作判定；對新增 source-publication race 未找到其他具體問題。這不是對所有外部改檔情境的保證。

下一步依 [UAT 操作清單](AFP_STUDIO_UAT.md) 做真實 Windows 人工驗收。P0–P2 已完成本機軟件驗證；P3/P4 基本工作台功能、回歸及上述合成量測已完成，整體驗收仍待擁有人 UAT；縮圖瀏覽器及上述未測 gate 不在已完成聲明內。


## 2026-11-15 UAT 問題跟進

擁有人回報開檔後 Preview／Media 沒有內容。已用真實 pythonw parent → QProcess worker → render／preflight 重現測試，該合成檔測試正常，因此沒有採納「無 console 入口必然失效」的初步假設。

另已確認並修補診斷缺陷：render／artifact display 錯誤會被自動 statistics 完成後的 Ready 蓋過，舊圖亦可能留下。新增測試先重現再修補；失敗現會清除舊預覽、保留安全錯誤分類及提示。Media 增加檢查狀態、目前顯示列數／來源總頁數及 profile 狀態。未記錄完整文件文字或原始 exception message。

## 2026-11-22 分頁誤判修補

擁有人提供的截圖顯示已有頁碼，卻進入只檢查結構的模式。舊規則把頁框外的資源文字當作鬆散的文件正文。修補沿用 readAFP 的 overlay／page-segment 範圍判斷，正式頁繼續按頁渲染。確實需要隱式分頁的文件會在 Preview、Media 及狀態列解釋目前只支援結構檢查。

用截圖中選取的原檔唯讀驗證，26 頁均可生成 PNG 預覽，Media 回傳 26 列，未選 printer profile 時保留 `MISSING_PRINTER_PROFILE` 和 `unresolved`。驗證只輸出頁數、狀態和診斷代碼。Windows AFP 引擎回歸 506 項通過、5 項略過，工作區及 worker 相關回歸 29 項通過。
