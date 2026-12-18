# AFP Studio Windows 開發版實測

開發版驗收使用 `D:\Python_Project\PDFdocuEdit_Pro` 嘅本機 `main`。需同時保留 D 槽 AFP 引擎工作區及其獨立 `.venv-dev`。

## 操作

1. 從既有 D 槽開發入口啟動，選上方 **AFP Studio**。窄窗標籤會縮成 **AFP**。首次切換不會啟動 worker。
2. 按 **Open AFP**，可選本機檔案、已掛載嘅網絡磁碟或 UNC 路徑（如 `\\server\share\file.afp`）。如有需要，在開檔選項設定 standard／RDW、fallback code page 及外部 FormDefs。程式會在背景建立本機唯讀來源快照。
3. 左邊選頁或使用底部頁碼。游標放喺預覽上，按住 **Ctrl**，滾輪向上放大、向下縮小。中央會先顯示快取或 96 DPI 預覽，按縮放比例及螢幕 DPI 把目前頁更新至最高 300 DPI，上方會顯示實際 DPI。右擊畫布或按 **Shift+F10** 可翻頁、跳頁、縮放、搜尋或開啟本頁 **Media / CALL TRAY** 及 **Preview Findings**。有預覽發現時，上方會顯示 **Preview findings** 按鈕。
4. 按 **Ctrl+F**，手動選 **Page text** 或 **AFP index**。輸入查詢後按 **Enter**。切換搜尋來源會保留目前分頁嘅查詢。新分頁會由 Page text 開始。
5. **AFP profiles** 可新建、載入或匯入既有 AFP printer profile JSON。一般紙張／紙匣用表格編輯；進階規則保留原 schema。Save & Apply 由原有 AFP engine 驗證，成功保存於獨立 AFP library 後才套用。若保存成功但套用中斷，畫面會交代保存及套用結果。此 library 與 Designer 的 Print Media／Detection Profile Library 分開。
6. **Export CSV／Excel** 匯出完整 AFP 報表。頁面明細原有欄位次序保留，末尾追加 CALL TRAY 狀態、選擇器及來源證據。覆寫須確認，目的地須與已開啟的 AFP、FormDef、snapshot 及其 hardlink 分開。
7. Cancel 可取消排隊或執行中的工作；沒有 Pause。worker 未回應時最多等待約五秒後終止該 owned worker。關閉文件／整個程式會等待其匯出與 worker 結束。
8. **⋯ → Check again** 會用同一唯讀快照及目前 Printer Profile 重跑檢查。下方 **Preflight** 顯示 Profile、選取的外部 FormDefs、來源 SHA-256 及結果；Media 的 **FormDef** 欄顯示各頁使用的定義及來源。若原始 AFP 或 FormDef 有變，請用目前的檔案重新開啟再檢查。
9. 同一來源與相同開檔設定會返回現有分頁。來源或 FormDef 已變更，或選用不同輸入格式、字碼或 FormDef，會另開分頁。

### 文件尺寸及直接列印

- AFP 分頁下方 **Page size** 顯示目前來源頁的闊 × 高（mm）。翻頁時會更新。無法判定尺寸時顯示 **Unknown**。旁邊 **AFP file** 顯示原檔大小，移到大小或分頁標籤可查閱精確 byte 數。
- 按工具列印表機圖示、右擊選 **Direct Print AFP…**，或按 **Ctrl+P**。可選全部、目前頁、指定頁碼、印表機、紙張、縮放和份數。按 **Print** 後以 300 DPI 渲染選頁，通過完整性檢查後送到 Windows 印表機。準備及出列印工作期間可按 **Cancel print**。
- 紙匣、單雙面及份數使用 Windows 列印設定與驅動程式。需要保留 AFP FormDef 紙張切換與補白的工作，可沿用 **PDF + Canon JDF** 和設備驗收流程。驅動程式接收工作後，介面顯示 **AFP sent to printer**。實體出紙結果須在設備核對。

**Media** 的 **CALL TRAY (AFP)** 顯示來源選擇器，例如 `3 (0x03)`。**Profile Tray** 顯示現有 Printer Profile 嘅紙匣映射。兩欄可分別篩選，CALL TRAY 接受十進制或 `0x` 十六進制。**CALL TRAY details** 同時顯示本頁判讀依據同檔內紙匣定義。遇到多個適用複印子組，可按位移追查相關 `IMM`、`MCC` 同 `MMC`。頁面未能判定時，仍可查閱原始定義。Media 篩選影響畫面顯示，CSV／Excel 保留全份報表。

AFP profile library 預設位於 Qt 的 AppDataLocation 下 `afp-studio/profiles`；AFP session 暫存位於 CacheLocation 下 `afp-studio/sessions`。測試中使用 QSettings 隔離位置，不能以測試路徑推斷正式帳戶路徑。不要自行批量刪除 Windows Temp。

**AFP 快捷鍵**可用 `Ctrl+/` 查看。喺 AFP 工具列揀 **⋯ → Customize shortcuts…**，選動作、按新組合鍵，再撳 **OK**。如要喺儲存前繼續改其他動作，可先撳 **Assign**。**Clear** 可停用快捷鍵，**Restore default** 可還原選中動作。AFP 快捷鍵只會在 AFP Studio 啟用，可重用其他工作區嘅鍵位。全程式快捷鍵同 AFP 內已有組合鍵有重疊時，介面會提示衝突。

預設 `Home`／`End` 到首頁／尾頁，`Ctrl+G` 選取底部頁碼，輸入後按 `Enter` 跳頁。`Ctrl+Shift+M` 開啟本頁 Media／CALL TRAY，`Ctrl+Shift+I` 開啟 Preview Findings，`F5` 重新執行 Preflight。**Convert AFP to PDF** 同 **Batch AFP Report** 可在 Preferences 指定快捷鍵。

**快速搵件及查頁**可用以下操作。

- 在 **AFP index** 留空查詢再按 **Enter**，即可看群組；選 **Tags** 可瀏覽標籤，包括需要查看原始資料嘅項目。輸入群組名稱、標籤名或值可搜尋，保留前置零同重複命中。
- 撳結果或按 **Enter** 跳到命中頁。**Group first page**／**Group last page** 用於已核對範圍嘅群組。**Tag details** 可查原始位元組及來源位移。
- 未聲明字碼的 TLE 沿用開檔字碼作預覽，也可手動選擇 **CP037**／**CP500**。留意未驗證解碼、部分索引及結果上限。**Page text** 只查可抽取嘅預覽文字，結果會標示已掃頁數及覆蓋情況。掃描會自動跨過單次掃描額度，結果每批最多 200 筆，可用 **Next results** 接續查找。

### 資料夾批量統計及 Excel 報表

1. 喺 AFP Studio 撳 **Batch → Batch AFP Report…**。揀 **Source folder** 同 **Excel report**。來源只掃第一層嘅 `.afp`。**Source options** 可改輸入格式或加共用外部 FormDefs。
2. 撳 **Generate Excel report**。程式背景逐份分析，並將結果填入對話框及工作簿。關閉對話框會收起視窗，工具列 **Batch** 會顯示執行中數量。可由原入口重開，或揀 **Cancel batch report**。
3. **Files** 每檔一行。封數係已驗證、含有來源頁嘅頂層 Group 數。內層群組及未分組頁另列。**Media usage** 每檔每款紙一行。只有生效嘅 Media Type 選擇器可唯一對應紙款先列名稱。張數只按已核實嘅 1-up 規則計。空白數值表示未能核實。
4. 批次分析使用唯讀快照。發布前重查成功來源及外部 FormDefs。來源改變、取消或超出工作簿上限時，原有報表會保留。

Windows 原生 Qt 實測及 Microsoft Excel 唯讀驗證已完成。8,000 頁、2,000 頁及一個故障檔組成嘅合成批次，生成報表用 **1.39 秒**，worker 私有記憶體取樣峰值 **36.6 MiB**。兩個有效檔案分別得 2,000 同 500 個頂層 Group。五份實檔用 **2.62 秒**，worker 峰值 **24.3 MiB**，合計 **1,400 來源頁**。兩份核實到 10 同 1,088 個頂層 Group，其餘三份嘅 BNG／ENG 結尾名稱不符，封數留空。五份均缺足夠證據確認 Media Type 同實體張數。紙款分類及單雙面張數另用合成檔確認。

### 批量轉 PDF 及 Canon 工單

選 **Batch → Convert AFP to PDF…**。**PDF only** 只要來源同輸出位置。**PDF + Canon JDF** 顯示必填嘅 Canon press profile，用於核對紙款及控制器。詳見 [批量轉 PDF 操作及實機驗收](AFP_BATCH_PDF.md)。

### 文件群組、資源、紙張及 QC

1. 左欄 **Pages／Document Groups** 切換來源頁清單及群組樹。展開節點才載入子項。群組可右擊跳首尾頁。**Ctrl+F → AFP index** 內嘅 **Exact TLE name／Exact TLE value** 可分別或同時使用。名稱不分大小寫，值按完整字串比對，保留前置零及重複命中。點有已核對來源頁嘅結果，會打開群組樹並選取該頁。
2. 畫布上方一行顯示預覽 DPI、可信程度、群組、Medium Map 同來源紙匣選擇器。滑鼠停喺摘要可查群組頁段同 Profile Tray。按 **CALL TRAY** 查原始位移及選擇器證據，有預覽問題時按 **Findings** 查詳情。底欄 **Ready** 只表示工作完成，預覽仍須另作生產驗收。
3. **Resources** 可查整份文件或目前頁連無頁碼嘅問題。按 Enter 或雙擊有已知宣告頁嘅項目跳到該頁。當頁 **Preview Findings** 雙擊可切去資源證據。核對 **Evidence** 同 **Source byte**，區分檔內宣告、Profile 記錄同畫面已觀察到嘅異常。
4. 喺底欄 **Fit** 旁由 **Logical Pages** 切換到 **Sheet Preview**，按來源證據展示正面／背面。首版只配對已核實單一文件、同一 Medium Map、單份紙張同預設一版一頁嘅組合。支援生效 Medium Map 內嘅零位移 PGP Format 1。其他放置證據、N-up、重複或切換 Medium Map 等會退回 **Logical Pages** 並顯示原因。奇數尾頁會標示背面沒有來源頁。頁碼仍係來源頁。
5. 右擊有內容嘅預覽，選 **Copy Preview Region**，框好後按 **Copy 300 DPI PNG** 或 **Copy coordinates**。正反面均可各自框選。座標由來源頁左上角起計。Esc、換頁或切換分頁會清除選區。300 DPI 超出現有頁面限制時會提示，資料省略嘅預覽需要確認後才複製。

### 狀態列驗收

1. 分別喺深淺色同窄窗開兩份不同大小嘅 AFP。確認底欄檔名、容量、來源頁序、縮放及尺寸跟目前分頁更新。窄窗收起尺寸時，滑鼠停喺檔名可查完整資料。
2. 搜尋期間切換分頁，確認背景進度唔會改動目前輸入嘅頁碼。切返原分頁取消長時間工作，核對進度列收起。測試列印時亦要核對取消同完成訊息。
3. 關閉最後一份 AFP 後確認歡迎頁冇文件狀態列。切返 PDF Workspace 應保留原本嘅旋轉同版面選項。

### 大檔合成測試

使用可重複生成嘅 2,000／8,000 頁合成 Standard AFP，含 1–4 頁群組同重複 TLE。以下為同版本既有文字索引查詢與新增精確篩選嘅實測。反覆查詢取九次中位數，記憶體係 Windows 取樣峰值。

| 來源頁 | 開檔 | 首次快速索引 | 一般索引查詢 | 精確 TLE | 首次定位路徑 | 重複定位中位數 | 取消 | 私有記憶體峰值 |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2,000 | 54.99 ms | 21.06 ms | 0.48 ms | 0.19 ms | 2.72 ms | 0.065 ms | 4.23 ms | 24.9 MiB |
| 8,000 | 196.34 ms | 86.86 ms | 1.83 ms | 0.67 ms | 11.44 ms | 0.08 ms | 0.26 ms | 47.9 MiB |

取消測試中止索引建立，中止後同一文件重新查詢可建立完整索引。數據係引擎查詢量度，Windows 原生換頁同渲染另外檢查。另一輪用同一份合成檔交替量度改動前後嘅快速索引建置及第一個群組查詢。2,000 頁中位數由 22.97 ms 至 23.36 ms，8,000 頁由 128.08 ms 至 114.89 ms。兩輪嘅執行範圍分別係服務入口量度同直接索引對照。

Windows 原生 Qt 以 100%、150% 及 200% 有效 DPI 開啟五份本機實檔，執行群組定位、快速換頁、當頁紙匣摘要及分頁關閉。五份檔案均走邏輯頁預覽。紙張模式分別遇到 Medium Map 喚用／放置未能核實、無法確認生效 FormDef／Medium Map、或多於一個／無法驗證嘅完整文件範圍。正反面配對、奇數背面、拖框及 PNG 輸出以合成 AFP 驗證。實體轉屏同打印設備輸出仍屬另外嘅實測項目。

### 回歸結果

- PDFDocuEdit Pro 用 `scripts/regression_suite.py` 按模組分段運行 Windows Core 同 UI。Core 150 個模組，2,310 項通過、5 項跳過。UI 92 個模組，1,432 項通過。跳過項目涉及 symlink 權限及 macOS 原生功能。
- 獨立 AFP 引擎用 `.venv-dev/Scripts/python.exe -m pytest -q`，573 項通過、5 項因選用嘅 Alpheus adapter 未建置而跳過。
- Windows 原生 Qt 定向驗證涵蓋 Standard／RDW 索引、當頁資源、背面快取淘汰後重繪、毫米座標、300 DPI PNG、尺寸上限及來源 SHA-256。無主控台啟動測試以 `scripts/ci_plan.py run focused` 重跑通過；測試子程序移除只適用於有 stderr 嘅 faulthandler 環境旗標。
- 主程式 Ruff、改動引擎檔案 Ruff、來源契約及兩個 Git 工作區差異檢查通過。Windows 分段記錄及本機效能探針位於 `build/probes/afp-operator-check/`。

匯出完結會清理該次中轉副本。AFP Studio 啟動時會在背景檢查自己的暫存目錄，只回收至少 60 秒前建立、確認擁有程序已退出的快照。無法核對擁有權的目錄會保留。

## 擁有人驗收清單

- PDF 有未儲存修改、Designer 有 Undo 記錄時，反覆切換三個工作區，確認狀態保留。
- AFP 工作執行中切換 PDF／Designer，確認 AFP 不因切換而取消；Ctrl+O／W／Z／Tab 和 Command Palette 只操作當前工作區。
- 各開 standard、RDW、缺 FormDef／缺資源、implicit PTX 文件；不支援的預覽應明示，不能靜默空白或顯示 Passed。
- 四份文件並存、快速換頁、搜尋、取消、關閉；兩個報表重疊匯出時關閉文件／程式，確認沒有背景殘留。
- 放大同一頁，核對顯示 DPI 提升而位置及縮放保持穩定。用右鍵及 `Shift+F10` 開選單，核對跳頁、搜尋及兩個 Inspector 入口。
- 用有明確 `IMM`、使用預設 FormDef、同有多個複印子組的 AFP 比較 CALL TRAY 欄及來源證據。另核對套用 Printer Profile 前後，來源選擇器同物理紙匣映射各自顯示。
- 用有 TLE、只有群組及沒有索引的 AFP 實測搜尋來源切換。核對有前置零的單號、重複命中、群組首尾頁、原始標籤及快速重查。分頁切換時核對各自查詢及結果。
- 新建 profile、儲存、重新載入及匯入舊 JSON；取消排隊中的 Save & Apply 後可重試。
- 用兩個不同原檔名稱匯出 CSV／Excel，確認原檔名稱／路徑及 digest 正確。未知封數／派件量應保持 Unknown。
- 在深淺色、窄窗及多螢幕環境確認版面、焦點與字體。五份實檔已在 Windows 原生 Qt、200% DPI 比較同頁預覽，跨實體螢幕移動及主觀畫質仍需擁有人驗收。
- 私人版登入失效時，確認 AFP 佇列、背景匯出停止，重新登入前不能啟動新工作。此項程式回歸不代替真實帳戶驗收。

預覽成功、Preflight 完成及軟件報表都不等於打印機／RIP／插封機驗收。MVP 沒有 Send to PDF／Designer、共用 Undo、Workflow node 或新的生產授權功能；P5 以後須另行批准。

## 原生預覽量度

以本機開發版、單份文件在畫面上、200% DPI 測 5 份實檔。先開首頁，設為 280% 並等 300 DPI，再快速跳到尾頁及返回首頁。首圖耗時包括取樣檔快照、索引及畫面顯示。補圖耗時包括等待排程、渲染及更新畫面。

| 項目 | 量度 |
| --- | --- |
| 首圖 96 DPI | 2.13–3.66 秒 |
| 補圖至 300 DPI | 1.51–7.05 秒 |
| 返回首頁，命中 300 DPI 快取 | 25.2–38.4 毫秒 |
| 快取／主程式／AFP worker 私用記憶體峰值 | 41.1／365.4／135.8 MiB |

其中兩份樣本從 816×1123 提升至 2550×3510 像素。五份同頁畫面均有像素差異，並驗證補圖前後維持 280% 縮放及關閉後清走 AFP 工作階段。以上係本次測試量度，耗時會隨頁面內容及同機工作量變化。

五份實檔合共 1,400 頁都有可判讀的 CALL TRAY 選擇器。1,138 頁樣本的 Media、CSV 及 Excel 逐頁均顯示預設 Medium Map 的選擇器 `1`，來源定義另列有 `3`。測試前後的原檔 SHA-256 相同。以上只核對來源 AFP 嘅紙匣選擇器，設備紙匣映射須實機確認。

## 索引搜尋量度

Windows 本機引擎測試使用合成 AFP，每頁有一個群組同一個 TLE。計時由來源開啟後開始，兩個檔案各用一個新程序。工作集係量度時的全程序峰值。

| 來源頁數 | 首次建立索引及查詢 | 重用索引查詢 | 程序峰值工作集 |
| ---: | ---: | ---: | ---: |
| 1,000 | 44.0 毫秒 | 2.2 毫秒 | 33.7 MiB |
| 10,000 | 244.7 毫秒 | 15.7 毫秒 | 68.3 MiB |

兩個樣本的索引查詢均為零次畫面渲染。建立索引期間，測試旗標從發出到引擎回報取消分別為 0.09 及 0.63 毫秒，重試可重新建立索引。以上係引擎量度，畫面操作及實檔內容會影響端到端耗時。
## 工作區整理及問題覆核

以 D 槽兩個 `codex/afp-studio-isolated` 工作區當時嘅工作樹驗證。PDFDocuEdit Pro 基準 HEAD 為 `2ba5906`，AFP 引擎為 `d87712d`。兩邊都有既有本機改動。

| 程式位置 | 重現及影響 | 修補及驗證 |
| --- | --- | --- |
| [BatchReport](../afp/batch_job.py) | 確認覆寫 Excel 後，在報表寫入階段由另一個程序更新目的檔。舊流程會覆蓋更新。 | 記錄確認時嘅檔案簽名，在讀取前及交付前覆核。目的檔改變時保留新檔。 |
| [BatchJob](../afp/batch_job.py) | 取消有 20,000 個待處理輸入嘅工作。逐檔插入取消列會佔用介面執行緒。 | 保留已有結果同當前已開始檔案嘅取消列。未開始檔案直接計入摘要。 |
| [Media 篩選](../afp/media.py) | 有一頁同時顯示 Profile 紙匣及互相衝突嘅 AFP 選擇器。只按 Preflight 未決篩選會錯過該頁。 | 新增獨立嘅 **Undetermined or conflicting CALL TRAY** 篩選。**Unresolved preflight** 保留原有含義。 |
| [Media 當前頁](../afp/media_ui.py) | Media 查詢進行中跳到另一頁再取消。當前頁提示原本一直顯示正在載入。 | 清除載入狀態並重新顯示目前已知證據，查詢區說明取消或錯誤。 |

Windows 原生深淺色在有效 100%、150% 同 200% DPI 均測試。1280×800 邏輯工作區可見至少六行批量結果，960×640 時搜尋及 **Batch** 入口仍可達。批量工作執行中可收起對話框，透過 **Batch** 重開或取消指定工作。啟用 JDF 時先核對現有 Canon press profile 同輸出模式，實機打印驗收獨立記錄。

Windows AFP Studio、工單及工作區切換回歸 204 項通過，1 項因 symlink 權限跳過。獨立覆核修補後，67 項相關測試通過。原生鍵盤及批量操作 4 項通過。AFP 引擎搜尋、索引、Media 及 PDF 回歸 179 項通過。Ruff 及兩個工作區差異檢查通過。

### 頁面文字搜尋量度

三組量度均以現有 AFP 服務在合成檔搜尋只出現喺尾頁嘅文字。每組三次，全部掃至尾頁並命中。記憶體為每次搜尋完成後量度的程序私用記憶體，表內列三次最大讀數。三組嘅搜尋服務及渲染器原始碼 SHA-256 相同。以下讀數顯示同一引擎路徑嘅量度差異。

| 來源頁數 | 基準中位時間／私用記憶體 | 整理後中位時間／私用記憶體 | 複測中位時間／私用記憶體 |
| ---: | ---: | ---: | ---: |
| 2,000 | 0.428 秒／25.7 MiB | 0.434 秒／25.9 MiB | 0.444 秒／25.7 MiB |
| 8,000 | 1.971 秒／37.4 MiB | 2.755 秒／39.3 MiB | 2.611 秒／37.7 MiB |
