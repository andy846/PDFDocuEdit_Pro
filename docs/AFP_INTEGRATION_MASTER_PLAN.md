# PDFDocuEdit Pro + AFP Production Studio 整合可行性及實施總計劃

> 狀態：P0–P2 已完成本機 Windows 軟件驗證；P3/P4 獨立 AFP Studio 內部候選已接入並通過回歸，待擁有人 UAT。完整結果見 [交付記錄](AFP_INTEGRATION_MVP_REVIEW.md)。公開發布及 P5+ gate 未開放。
> 研究基準：2026-11-13；擁有人修訂：2026-11-14。
> 授權範圍：依計劃開發獨立 Windows AFP Studio 至內部 UAT；P5 及後續互動仍須另批。不推送、不合併、不發布、不提升公開版本。

**目標：**在 PDF Workspace、Document Designer 以外加入第三個獨立的 **AFP Studio** 工作區。先讓 AFP UI 及功能獨立穩定，再由擁有人逐項批准跨工作區互動。

**架構：**PDFDocuEdit Pro 保留唯一 PyQt6 外殼；AFP 使用獨立 Session、控制器、原生 Qt UI 及隔離的 headless engine worker。保留 PDF／AFP 各自原生引擎，以及 AFP Studio 的獨立測試能力。

**技術：**既有 PyQt6／PyMuPDF host；readAFP、AFP index／renderer／preflight；獨立 Python runtime、QProcess、resvg-py；不引入第二套 parser。

**需求依據：**擁有人提供的《Comprehensive Integration Feasibility & Implementation Plan》，以及 2026-11-14「先開測試分支，新增獨立 AFP Studio，穩定後逐步互動」指示。後者取代先前計劃中沿用 main、不建立分支的安排。

**實施授權補錄：**2026-11-14 擁有人回覆「那依照計劃進行」，開始 P0–P4；本機工作區仍為 D 槽測試分支。AFP 原始碼其後在 Downloads 找到，版本與上述基準一致；擁有人批准複製 Git 來源及歷史至 `D:\Python_Project\AFP-Production-Studio`。399 個追蹤檔案已核對 SHA-256，C 槽原目錄及客戶資料未動。P0 見 [基線記錄](AFP_INTEGRATION_P0_BASELINE.md)，P1 見 [headless 驗證記錄](AFP_INTEGRATION_P1_HEADLESS.md)。

## 1. 執行摘要與 Go／No-Go 建議

**有條件 Go：**按 B 方案準備基線、headless engine 及獨立 AFP Studio。Windows 內部 UAT 優先。

**目前 No-Go：**直接全面合併、公開分發、以 raster PDF 聲稱 RIP 等價、用 AFP Journal 代替正式生產批准，或在 AFP 最新 CI 尚未釐清時宣稱基線穩定。

第一階段使用模式為：

```text
PDF Workspace | Document Designer | AFP Studio
```

AFP Studio 有自己的文件分頁、工具列、導覽、檢查、Preflight、報表及背景工作。首階段沒有「送往 PDF Editor／Designer」、共用文件、共用 Undo、Workflow nodes 或跨引擎生產批准。

| 項目 | 建議／估算 |
| --- | --- |
| 架構難度 | 8／10 |
| Windows 獨立 AFP MVP | 40–62 工程人日 |
| 完整軟件整合，包含 MVP | 102–159 工程人日 |
| 預留 | 已計入約 25% 風險預留 |
| 首個開發里程碑 | P0：可信來源、CI、授權清單及 corpus |

人日以約六小時有效開發、測試及審查估算，不包括授權費用、未定義設備接口及實機驗收等候時間。分支隔離不會消除 runtime、授權或生產安全風險。

## 2. 已核實的兩個專案現況

### 2.1 來源及 Git 基準

| 專案 | 核實分支／版本 | 完整來源 SHA |
| --- | --- | --- |
| PDFDocuEdit Pro | 研究時本機及遠端 main；v3.1.3 | `2c5d75147ed35ae2561dde4ac099d06e74be152c` |
| AFP Production Studio | main；v0.3.1 tag 指向相同來源 | `ba005f9a52f7f342708af28247d6b1e3311c4cc0` |

2026-11-14 已按擁有人要求，在 `D:\Python_Project\PDFdocuEdit_Pro` 從上述 host SHA 建立並切換至 `codex/afp-studio-isolated`。本機 main 指向不變。沒有新增 worktree、clone 或推送。

原有未追蹤 `BOCHK.pdmp` 必須保留，不讀取、不提交。Git 分支隔離提交歷史，但仍共用同一工作目錄及未追蹤檔案，不能當成檔案沙箱。

本機 `.venv-dev` 為 Python 3.12.14。歷史 v3.1.3 frozen runtime 的 Python 3.12.10 是另一套已發布工具鏈，不可與本機環境混用作驗證證據。

### 2.2 PDFDocuEdit Pro

| 範圍 | 實際架構／整合含意 |
| --- | --- |
| 啟動 | `main.py` 在 Qt 前處理現有 worker entry；AFP 需新增明確入口 |
| Workspace | 現時 PDF／Designer 二元模式；新增第三種需審查標籤、路由、menu、shortcut、focus、busy、exit |
| Session | `ui/document_session.py:104` 綁定 PdfEngine／Canvas／Undo，不能直接承載 AFP |
| Handoff | `composition/handoff.py:19` 只支援既有 source link versions 1／2；不能直接塞入 AFP |
| Review | `composition/review/service.py` 有 context whitelist、fingerprint、stale／warning／error 檢查 |
| Authorization | `composition/review/authorization.py` 綁定 job、destination、workflow 及 output plan |
| Planner | EnvelopePlan／PrintPlan 為既有 PDF 封件、頁序、duplex／sheet 計算來源 |
| Workflow | v1–v6 有不同語意；v6 不是 v5 branching 的通用超集 |
| 背景工作 | 既有 QProcess pattern 可參考，但 module 分派有固定假設 |
| 發布 | 已有 unified candidate、簽署、驗收、舊 Windows 更新相容入口 |

主要現有入口為 `ui/workspace_modes.py:21` 的 WorkspaceMode、`ui/workspace_mode_controller.py` 的 WorkspaceModeController，以及 `core/viewer.py` 的開檔和指令路由。

### 2.3 AFP Production Studio

現有 desktop 以 pywebview 顯示 Flask／JavaScript。`app.py:32 create_app()` 建立 DocumentStore、JobManager、ProfileStore、ComparisonStore、ProductionJournal；模組底部建立全域 app，有目錄／SQLite／session key 副作用。Headless worker 不可 import app／routes 作公開 engine API。

- `viewer/index.py`：compact arrays、mmap、standard／RDW index。
- `viewer/renderer.py`：重用 global fields、按頁 replay；部分 implicit PTX 路徑會建立全部 SVG，並非完全 lazy。
- `document_model/model.py`：來源 signature、Session、cache、preflight、輸出來源保護。
- `preflight/`：Media／FormDef／完整性及 findings；不是實際打印驗證。
- `viewer/resources.py`：資源 inventory 有 partial／unresolved coverage；attestation 不等於載入實體資源。
- `viewer/jobs.py`：thread workers、合作式取消、deadline；沒有可直接滿足 host 關閉要求的強制 join／shutdown 保證。
- `engineering/pdf_export.py`：逐頁 raster PDF，標示 `preview_not_production_validated`。
- `reports/journal.py`：本機 evidence hash chain，actor 為 declared，不是 authenticated approval。

來源：[AFP app](https://github.com/andy846/AFP-Production-Studio/blob/ba005f9a52f7f342708af28247d6b1e3311c4cc0/backend/afpstudio/app.py)、[Document model](https://github.com/andy846/AFP-Production-Studio/blob/ba005f9a52f7f342708af28247d6b1e3311c4cc0/backend/afpstudio/document_model/model.py)、[Renderer](https://github.com/andy846/AFP-Production-Studio/blob/ba005f9a52f7f342708af28247d6b1e3311c4cc0/backend/afpstudio/viewer/renderer.py)。

### 2.4 驗證證據及限制

本次研究沒有執行產品 regression、GUI、customer file 或設備驗收。以下是已讀取的既有 CI 日誌／文件，不是新測試結果。

| 證據 | 結果／限制 |
| --- | --- |
| PDF v3.1.3 歷史完整回歸 | 3,637 passed、3 個平台相關 skips |
| AFP run 43387361580 Windows | 465 passed、5 skipped、1 failed；PDF export browser 報 `Failed to fetch` |
| AFP run 43387354110 Windows | Studio 466 passed、5 skipped；readAFP 243 passed、15 skipped、3 xfailed |
| 上述兩次 Linux jobs | 各 10 failures：九個 desktop tests 缺 pywebview；一個 hard-link source protection exception contract 不符 |
| AFP dependency audit | 成功；不等於打包／授權／生產驗收 |
| AFP windows-build | 前置測試失敗，整體 build job skipped |

Windows failure 根因未確定，不能直接標為 flaky 或略過。Release 文件中的歷史 pass 數不能取代同來源 CI 的失敗。[CI run](https://github.com/andy846/AFP-Production-Studio/actions/runs/43387361580)

本次可存取 host source、AFP source／tests／docs／release metadata／CI logs；沒有逐行審查所有程式碼，沒有取得商業授權合約、真實 RIP golden 或設備資料，也沒有讀取客戶檔案或私鑰。

## 3. 能力、缺口及分階段界線

| 能力 | 現況 | 首階段處理 |
| --- | --- | --- |
| Standard／RDW index | 已實作、可重用 | Headless API、進度及取消 |
| AFP 頁面 rendering | 已實作、有 coverage 限制 | 原生 Viewer、限制、fidelity 提示 |
| Structured Field Inspector | 有模型及 Web UI | 重用資料，新增 Qt model／view |
| Resources／FormDef | 已實作 | 保留 missing／partial／unresolved |
| Media Preflight | 已實作 | AFP 自己的 dashboard |
| Printer Profiles | AFP schema 1.0 | 獨立保存，不冒充 PDF media profiles |
| 搜尋 | 有限 codepage／文字 replay coverage | 明示 coverage，不新增 OCR |
| Comparison | 已有結構／文字預覽／視覺比較 | 穩定後接入 AFP 自己的 UI |
| Engineering | IMM／等長 TLE／受限合併抽取 | 後期、草稿新檔、重新檢查 |
| AFP-to-PDF | Raster preview | 獨立 export；跨 Workspace handoff 延後 |
| Mailpiece index | 需明確 operator-attested rule | 不自動把 BNG 當成封件 |
| Production Journal | Operator-reported evidence | 不接管 host Authorization |
| Qt lifecycle | 尚未接入 AFP | 新增控制器／Session／supervisor |
| macOS AFP | 未驗證 | 後期獨立驗證 |

首階段穩定 gate：適用 CI 全通過、三 Workspace 隔離矩陣通過、關閉／取消／crash 無殘留、性能門檻通過，並完成擁有人 Windows UAT。只有 gate 通過並另獲批准，才開始 P5 及以後互動功能。

## 4. A／B／C 方案比較

| 項目 | A：外部 AFP 程式 | B：Qt＋獨立 AFP engine | C：全面合併架構 |
| --- | --- | --- | --- |
| 難度 | 3／10 | 8／10 | 10／10 |
| 工程量 | 10–18 人日，過渡接線 | MVP 40–62；完整 102–159 | 初估 160–240+ |
| UI | 兩套或嵌入 WebView | 唯一 Qt 外殼、三個獨立 Workspace | 唯一 UI、全面重構 |
| Runtime | 保留 Flask／pywebview | 隔離 AFP runtime | 大量依賴重新整併 |
| 記憶體 | 額外 WebView 成本 | 多程序成本，可限制 | 共享增加，互相影響也增加 |
| PDF 回歸風險 | 低 | 中、可逐階段控制 | 高 |
| 維護 | 兩套 UI 長期存在 | 清楚 API、獨立測試 | 初期遷移及維護成本最高 |
| 平台 | 受 WebView 平台差異影響 | Qt UI 共用、worker 各自驗證 | 全面重驗 |
| 授權 | 仍須核對 | IPC 不自動免除義務 | 緊密整體的審查範圍最大 |
| 用戶效益 | 快速過渡 | 最符合分隔後漸進互動 | 短期效益不足抵銷成本 |

採用 B，但先做 **B1：獨立 AFP Studio**，之後才是 **B2：經批准的互動**。C 不納入本輪工作。

## 5. 目標架構及隔離規則

```mermaid
flowchart TB
    Shell["唯一 PyQt6 Shell／模式切換／全域關閉"]
    Shell --> PDF["PDF Workspace：原有 Session／工具／工作"]
    Shell --> Designer["Document Designer：原有 Project／Review"]
    Shell --> AFP["AFP Studio：獨立 Session／UI／工作"]
    PDF --> PDFEngine["既有 PDF／PS 引擎"]
    Designer --> Production["既有 PDF 生產流程"]
    AFP --> Supervisor["AFP QProcess Supervisor"]
    Supervisor --> Worker["獨立 AFP Runtime／Headless Services"]
    Worker --> Native["readAFP／Index／Renderer／Preflight／Reports"]
    AFP -. "首階段停用；後續另批" .-> Future["明確的 Handoff／Workflow／Production Adapter"]
```

### 5.1 首階段允許共享

- 主視窗外殼、模式切換、主題 tokens、一般登入 admission。
- 必要的 global commands：Preferences／About／Quit 等。
- 路徑及 artifact 安全規則、平台程序工具。
- 程式整體關閉時，聚合三個 Workspace 的退出準備；各自負責自己的工作。

### 5.2 首階段必須分開

- AFP 文件 tabs、選取狀態、toolbar／menu／command registry scope、快捷鍵及 focus。
- Session／document identity、Undo／Redo、dirty state、worker jobs、cache、暫存根、settings namespace。
- AFP printer profiles、reports、source model、export eligibility。
- AFP 的錯誤、busy／cancel／progress 及 recovery，不得改動 PDF／Designer 的相應狀態。

切換 Workspace 不等於關閉或取消工作。非目前 Workspace 的快捷鍵不可執行文件操作。AFP worker crash 可恢復 AFP Session，不能清空 PDF／Designer。

共用 Qt 主程序仍是共同失效範圍；engine process isolation 不能保證 host Qt native crash 絕不影響其他 Workspace。必須以 native lifecycle regression 控制此風險。

### 5.3 Engine 維護

AFP repository 保持 engine 權威來源，host 消費帶 SHA、lock、notices 的版本化 artifact。兩套 UI 使用相同 service，不手工維護第二份 parser。未核實 AFP 既有工作區前，不自行 clone 或另起 fork。

## 6. 模組遷移與重用矩陣

下列 AFP 路徑相對其 `backend/afpstudio/`。

| 模組 | 決定 | 實施要點 |
| --- | --- | --- |
| `viewer/index.py` | 保留核心 | 補 progress／cancel checkpoint，不重寫 parser |
| `viewer/renderer.py` | 保留 replay | Capability guard、限制、headless facade |
| `viewer/cache.py` | 重用 LRU | 不冒充整體 memory bound |
| `document_model/model.py` | 拆出 orchestration | Session／Store 不依賴 Web app 建立 |
| `document_model/structure.py` | 重用 | SF／TLE／Page Group 結構 |
| `document_model/mailpieces.py` | 重用限制 | 明確 rule、coverage、operator acceptance |
| `preflight/media.py`、`engine.py` | 重用 | Snapshot association、取消、findings |
| `viewer/resources.py` | 重用 | Inventory 與實際 loaded／rendered 分開 |
| `printer_profiles/` | 獨立 | 不合併 PDF profile schema |
| `comparison.py` | 重用計算 | Qt 分頁 models、service adapter |
| `engineering/pdf_export.py` | 重用 | Raster preview、原子輸出 |
| `engineering/writer.py` | 受限重用 | Named IMM／等長 raw TLE |
| `engineering/documents.py` | 受限重用 | 完整、自足 standard AFP |
| `reports/statistics.py`、`exports.py` | 重用 | Nullable units／basis、安全匯出 |
| `reports/control_report.py`、`journal.py` | 保留 evidence | 後期新增 host adapter，不直接作批准 |
| `viewer/jobs.py` | 內部可保留 | 外層加入 owned process lifecycle |
| `parser_adapters/alpheus.py` | Optional、預設不打包 | Java／授權／工具鏈另設 gate |
| Flask routes | 改成 service adapter | 不作 headless 公開入口 |
| JavaScript／pywebview UI | 不搬入 host | AFP 原生 Qt UI 獨立重建 |

## 7. API、DTO 及 IPC 契約

### 7.1 Headless API

以下為設計，不是已新增的程式碼：

```python
open_source(snapshot, options, context) -> AfpDocumentHandle
inspect_fields(handle, cursor, limit) -> FieldPage
render_page(handle, page_index0, request, context) -> RenderArtifact
search(handle, query, options, context) -> SearchPage
preflight(handle, profile_ref, context) -> PreflightHandle
statistics(handle, preflight_ref) -> ProductionSummary
export_report(handle, request, context) -> Artifact

# 後續獨立 AFP 功能／另批互動
compare(left_handle, right_handle, options, context) -> ComparisonHandle
export_pdf_preview(handle, request, context) -> PreviewBundle
apply_engineering(handle, request, context) -> DerivedAfpArtifact
```

昂貴工作接受 progress／cancellation／deadline context；列表以 cursor 分頁，不把整份資料傳入 QWidget。

| DTO | 必需資料 |
| --- | --- |
| SourceIdentity | Source SHA、snapshot ID、size、standard／RDW |
| AfpDocumentHandle | Session ID、generation、source identity、engine build、capabilities |
| RenderArtifact | Page index、geometry、artifact hash、issues、fidelity |
| Quantity | Nullable value、unit、basis、coverage、note |
| Finding | Severity、code、page／SF offset、evidence、message |
| Artifact | 受控相對路徑、hash、media type、source association |
| JobContext | Request／job ID、cancel、deadline、progress |

### 7.2 編號／座標

- Engine page index 為 0-based；UI／report page number 為 1-based。
- SF offset 為原始檔案 0-based physical byte offset，RDW 必須保留正確含義。
- 原始 AFP units 隨資料保存，再明確換算 points／mm。
- Implicit page 沒有可靠 SF mapping 時顯示 unavailable，不推測。
- Null 不等於 0；unknown 不等於 passed。

### 7.3 IPC version 1

JSONL 控制訊息包含 protocol version、request／job／session ID、generation 及來源 identity。單訊息最多 1 MiB；圖片／大型結果使用 session root 內受控 artifacts。過期 callback 不更新 UI。

取消使用獨立控制檔／通道，不排在繁忙的普通 request 後。IPC 路徑拒絕 traversal／非預期 reparse；日誌不記錄完整客戶文字或 credentials。AFP DTO 不轉成 PdfEngine Session。

## 8. 原生 AFP Studio UI

固定 Workspace label 為 **AFP Studio**；compact label 為 **AFP**。使用 lazy 建立，沒有使用 AFP 時不啟動 AFP worker。

- 左：頁面縮圖／文件結構。
- 中：頁面預覽、Zoom、navigation。
- 右：SF／Resources／Media Inspector，可收合。
- 下：Search／Preflight／Comparison／Reports 結果。
- 上：AFP 專用 Open、頁碼、搜尋、Preflight、報表及合資格 export。
- 固定顯示 fidelity／coverage，不能以無 errors 當成已驗證。

QAbstractItemModel／view 支援大型列表，縮圖只 render 可見頁及少量前後頁。AFP shortcuts 只在 AFP mode 啟用；PDF／Designer bindings 在 AFP mode 停用，global commands 除外。

### Rendering 決定

採 **既有 readAFP SVG → 安全 validator → resvg-py → QImage／QGraphicsView**。Qt SVG 並非完整 browser SVG／CSS，不假設其 filters／文字伸縮／混色與現有 renderer 等價。[Qt 支援範圍](https://doc.qt.io/qt-6.8/svgextensions.html)

MVP 不嵌 WebView，不新增 OCR，不提供 Pause。Unbracketed PTX 只提供結構診斷，頁面 preview／PDF export 明確不支援；不走建立全部 SVG 的路徑。GIF validator gap 明確報 unsupported，不靜默放寬；無損 PNG 正規化另設測試。

MVP AFP 僅主視窗；原有 PDF detached windows 不變。程式內 Open 先支援 AFP；Windows association 留待打包驗收。首階段沒有 Send to PDF／Designer 按鈕或隱藏交接路徑。

## 9. AFP-to-PDF 及來源映射：穩定後另批

現有 export 是逐頁 raster、lossless RGB PDF，回傳 `preview_not_production_validated`；不保證 vector、可搜尋文字、AFP print semantics 或 RIP fidelity。[實作](https://github.com/andy846/AFP-Production-Studio/blob/ba005f9a52f7f342708af28247d6b1e3311c4cc0/backend/afpstudio/engineering/pdf_export.py#L212)

P5 才建立原子 Preview Bundle：

```text
preview.pdf
source-map.sqlite
manifest.json
```

Manifest schema 1 包含 AFP／PDF／mapping SHA、snapshot、engine／renderer build、codepage／DPI、settings、external FormDef／resources hashes、review identity、fidelity／warnings。

Mapping 包含 source／output page、physical SF offsets、TLE／Page Group refs、Medium Map／resources、geometry、mailpiece rule／evidence／acceptance、render issues。大型資料放 SQLite 分頁，不放完整 QWidget dataset。

```mermaid
flowchart LR
    Source["不可變 AFP Snapshot"] --> Bundle["Preview PDF＋Mapping＋Manifest"]
    Bundle --> Gate["穩定驗收＋擁有人另批"]
    Gate --> Editor["PDF Editor：明示 AFP Preview"]
    Gate --> Designer["Designer／Overlay：明確 source link"]
    Editor --> Child["新 Revision／Hash；繼承 Provenance"]
    Designer --> Review["既有 Review／Authorization"]
```

Save／Reopen、Undo／Redo、project save 保留 managed provenance；編輯建立 child revision，不改原始 mapping。缺 manifest／hash mismatch 不可繼承 AFP qualification。Template Designer 繼續遵守既有 template page limit。

外部工具若刪除所有來源標記，無法保證辨識 origin；只能視為新來源重新審查，不能沿用 AFP verified 身分。接受 omissions 不提升 fidelity。首階段不得自動開啟生成 PDF 到其他 Workspace。

## 10. Production Control／Reporting：先獨立，後接合

MVP AFP Preflight、statistics、report export 為 AFP 自身功能。AFP Journal 不影響 PDF／Designer approval。

後期流程為：Input → Preflight → Job Approval → Printing／RIP → Rejects／Reprints → Enveloping → Dispatch → Final Sign-off。

| 資料／批准 | 權威來源 |
| --- | --- |
| AFP 格式／Media／Resources findings | AFP engine |
| PDF sequence／duplex／physical sheet plan | 既有 EnvelopePlan／PrintPlan |
| 正式生產批准 | 既有 ProductionAuthorization |
| Claim／manifest／atomic publication | 既有 production publisher |
| 實際設備數量 | Operator evidence 或已驗證接口 |

新增 production-run identity：`job_uuid + source_sha256 + review_snapshot + output_plan_hash`。不能只用來源 SHA，避免同檔不同批次混用 evidence。

Expected、calculated、operator-reported actual、verified 分開；每個 quantity 必須有 pages／physical_sheets／mailpieces 單位。Reject／reprint 沿用現有 sheet 單位，分開 gross／reject／reprint／net good，variance 未解釋不得 sign-off。

Evidence 追加而非覆寫，帶 hash、來源、時間、operator／approver identity。AFP Journal hash chain 不保證防篡改，declared actor 不是 authenticated approval。[Journal](https://github.com/andy846/AFP-Production-Studio/blob/ba005f9a52f7f342708af28247d6b1e3311c4cc0/backend/afpstudio/reports/journal.py)

後期 raw AFP pass-through 只能在完整 AFP review adapter、既有 Authorization 及 byte identity 驗證下發布。Raster preview 預設不合資格。設備／MES 接口未指定，先人工 evidence／明確 CSV；軟件 barcode decode 不等於插封機驗收。

## 11. Workflow／Project Versioning：MVP 不改

首階段不改 `.pdflow`、`.pdcx` 或 handoff schema。只有跨 Workspace 互動 gate 通過及另批後，P7 才新增：

| 格式 | 新 AFP 能力版本 |
| --- | --- |
| Workflow | version 7、project_kind=afp_workflow |
| AFP-linked Template | template version 13 |
| AFP-linked Overlay | overlay version 10 |
| Source link | version 3 |

是新 AFP 專案格式版本，不是公開產品版本提升；舊專案不自動升級，新格式遇舊程式須明確拒絕。

Typed outputs：AFPSource、AFPIndexedSource、AFPPreflight、AFPComparison、AFPReport、PreviewPDFBundle。

Nodes：AFP Input、Index／Inspect、Media Preflight、Resource Validation、Preview Conversion、Comparison、Production Report、AFP／PDF Handoff。每個 output 帶 source／settings fingerprint、coverage／fidelity、artifact hashes；沿用下游 stale invalidation。

舊 v1–v6 reader／writer／node 行為不變，尤其不把 v6 當 v5 通用超集。不新增另一套 sequence／EnvelopePlan／barcode generator。

## 12. 依賴、授權、安全及打包

### 12.1 Runtime

Host 保留 PyQt6 6.8.1／Qt 6.8.2、PyMuPDF 1.26.6、Pillow 11.3.0。AFP 目前 requirements 包含 Pillow 13.0.0、resvg-py 0.5.0、defusedxml 0.7.1；現有 CI Python 3.11.9。

AFP 首輪獨立候選以 Python 3.12.14 驗證，P1 鎖定 exact build／wheels。失敗即停止該 gate，不改 host runtime 或混裝 AFP deps。AFP tests 使用的 PyMuPDF 亦不同，不能安裝到 host `.venv-dev`。

Headless worker 不帶 Flask／pywebview／Qt／PyMuPDF；private auth bootstrap 必要的輕量 dependencies 需明確納入 lock。Standalone AFP 保留其原有入口依賴。

### 12.2 授權

- AFP Studio 為 GPL-3.0-or-later，即使不帶 Alpheus 亦不變。
- readAFP MIT notices 必須保留；Alpheus optional GPL，MVP 不打包。
- PyQt6 是 GPL／commercial，Qt LGPL 不代替 PyQt 授權。
- PyMuPDF 涉及 AGPL／commercial，須核對實際權利。
- IPC 分隔不自動免除 copyleft 義務。
- AFP 文件對 GPLv3／AGPLv3 一概不相容的描述須修正；GPLv3 §13 有特定結合條款。

公開／商業分發前完成 ownership、license entitlement、notices／SBOM、corresponding source／source offer、native libraries／fonts 條款及專業法律審查。內部 UAT 不等於可任意對外分發。

參考：[GNU aggregation](https://www.gnu.org/licenses/gpl-faq.en.html#MereAggregation)、[GPLv3 §13](https://www.gnu.org/licenses/gpl-3.0.html#section13)、[PyQt](https://riverbankcomputing.com/commercial/license-faq)、[PyMuPDF](https://pymupdf.readthedocs.io/en/latest/about.html#license-and-copyright)。

### 12.3 初始資源／安全預設

- 最多四個 AFP sessions、兩個 heavy jobs；每 worker 1 GiB hard limit，aggregate 2 GiB 為新 heavy job admission 門檻。
- Worker SVG cache 64 MiB；host AFP decoded image cache 合計 64 MiB；oversize image 不 cache，不靜默降質。
- 沿用 export 5,000 px side／20 MP 等既有限制，超限明確失敗。
- Cancel 一秒內回應為目標；五秒內退出或終止 owned worker。Windows Job Object 清理 owned children，不殺其他程序。
- 本機 snapshot／hash；MVP 拒絕 UNC，後期明確選取後 local staging，不能直接 network mmap。
- 驗證 alias／hard-link／reparse／destination；保留 source protection、atomic publication。
- 暫存帶 owner/session metadata，只清理核實非使用中、本程式擁有的內容，不按 Temp 檔名或年齡批量刪除。
- Worker import 前執行 auth admission；private frozen config 缺失 fail closed。登入與 ProductionAuthorization 分開。

上述上限是待測的預設，不是已驗證性能。AFP 自己的設定／cache／暫存 namespace，不與 PS preview cache 共用。

### 12.4 打包

一個產品內含 host 與獨立 AFP worker runtime；manifest 包含 engine／dependencies／worker hashes。只簽自有程式，不重簽第三方 DLL。內部候選不改正式更新入口；macOS codesign／notarization／architecture 另驗。發布按 UNIFIED_RELEASE，仍須另行授權。

## 13. 性能要求及 Benchmark

AFP 文件歷史數據：20,000 頁小型 standard full open 約 9.149 秒／132 MiB；RDW 約 10.050 秒；20,000 頁 60×60 px export 約 38.3 秒；100 頁簡單 A4／150 DPI 約 23.38 秒。本次未重跑，不可當真實 A4／字型／IOCA 保證。[Performance](https://github.com/andy846/AFP-Production-Studio/blob/ba005f9a52f7f342708af28247d6b1e3311c4cc0/docs/PERFORMANCE.md)

Corpus 包含 1k／10k／20k 頁、standard／RDW、A4／resource-heavy／IOCA／fonts／mixed geometry、malformed／truncated、FormDef 缺失、PTX／GIF unsupported、四文件及 100 次 open／close。

同硬件／fixture 至少五次，報 median／P95；分開 copy、hash、index、media、preflight、first display、cold／warm navigation、export 150／200／300 DPI、cleanup；記錄 CPU／wall time、RSS／commit、cache、UI heartbeat、cancel／exit、hash／warnings。

| 初始門檻 | 目標，非已達成結果 |
| --- | --- |
| AFP integration overhead | 同環境 headless baseline 的 20%＋0.5 秒以內 |
| PDF-only startup／open | Median 回歸不超過 5%＋100 ms |
| UI heartbeat | P95 ≤100 ms；無單次 >250 ms |
| Cached navigation | P95 ≤250 ms |
| Owned worker exit | Cancel／close 後五秒內 |
| 重複開關 | 無持續增加的 Session／handles／cache／children |
| 大檔超限 | 明確失敗，不截斷後宣稱成功 |

新增 Workspace 但不使用 AFP 時，不能解析 AFP source、載入其 native runtime 或啟動 worker。任何實測不足須列 Not Tested。

## 14. 分階段實施路線圖

所有階段先寫契約／失敗測試，再最小實作、適用回歸、審查、保存 JUnit／logs／time／hash。只在獲批准實作後建立邏輯完整的本機 checkpoints，不 push。以下工作尚未執行。

### P0：可信基線／權利／Corpus（5–8 人日）

- 目標／前置：確認兩 repo 工作區、來源／deps／build；由目前測試分支開始。
- 工作／檔案：AFP verify.yml、失敗 browser／desktop／PDF export tests、source protection exception；修正文檔矛盾，建立 license／fixture inventory。
- 不包括：AFP UI 或跨 Workspace 互動。
- 驗收／測試：重現並解決 Windows failure；Linux failures 依平台與產品契約處理，不刪測試／放寬保護；同來源適用 CI 通過。
- 風險／回退：缺權利或未解 baseline 保留；AFP feature 關閉。
- DoD：來源、工作區、CI、rights gate、synthetic corpus 可追溯。

### P1：Headless Engine（6–9 人日；依賴 P0）

- 工作／檔案：新增 AFP services／contracts／errors；routes 成 adapter；保留 index／renderer／preflight／reports。
- 任務：無 app import 副作用、固定 DTO／capabilities、取消 checkpoints、獨立 Python／deps lock。
- 不包括：重寫 parser、host UI／handoff。
- 驗收／測試：headless import、standard／RDW parity、cancel、standalone routes 回歸、Python 3.12.14／native wheel compatibility。
- 風險／回退：舊 standalone 仍可用；facade 可撤回。
- DoD：不用 Flask app 即可 open／inspect／render／preflight／report。

### P2：AFP Session／Snapshot／IPC／Supervisor（6–10 人日；依賴 P1）

- 工作／檔案：新增 host afp contracts、session、snapshot、supervisor、artifacts、worker entry。
- 任務：source／generation validation、auth admission、limits、cancel／crash／close、owned children cleanup。
- 不包括：統一 Task Center、共享 PDF Session。
- 驗收／測試：late callback、非法 path／job、crash、Cancel→Close→Exit、host crash、100 次 cleanup。
- 風險／回退：停 AFP entry，保留 PDF workers。
- DoD：AFP worker 失敗不拖死其他 Workspace，無背景殘留。

### P3：第三個獨立 AFP Studio（8–12 人日；依賴 P2）

- 工作／檔案：workspace modes／controller；新增 AFP workspace／models／renderer adapter。
- 任務：第三按鈕、lazy startup、AFP tabs／menu／toolbar／shortcuts／focus、Viewer／Inspector／search／fidelity。
- 不包括：Send to PDF／Designer、共用 Undo／Review／Workflow、AFP detached windows。
- 驗收／測試：三模式隔離矩陣、四文件、鍵盤、深淺色、100／150／200% DPI、原生渲染對照；切換不取消工作、不誤派指令。
- 風險／回退：feature off 還原兩模式，不改 PDF／Designer session。
- DoD：原生 AFP UI 可獨立使用；unsupported 明示，不出靜默空白。

### P4：AFP Preflight／Profiles／Reports（7–10 人日；依賴 P3）

- 工作／檔案：AFP dashboard／profile UI、既有 media／resource／reports service。
- 任務：missing／zero、units／coverage、獨立 profiles、CSV／Excel、atomic export／cancel。
- 不包括：host 生產批准／跨工作區輸出；實際設備數據不自動製造。
- 驗收／測試：FormDef present／missing、resources unresolved、simplex／duplex、未知封數、export full flow、PDF／Designer regression。
- 風險／回退：可停 dashboard，保留 Viewer。
- DoD：Windows 獨立 MVP；適用 CI／隔離／性能通過及擁有人 UAT。

### 穩定及互動 Gate

P4 完成不自動授權 P5–P9。擁有人先驗收獨立 AFP Studio，再決定接入哪一項互動；不可因 API 已準備好而提前啟用。

### P5：Preview Mapping／Editor／Designer Handoff（7–11 人日；另批，依賴 P4）

- 工作／檔案：AFP preview bundle／mapping、host handoff／provenance。
- 任務：原子三件 bundle、source／PDF hashes、page／SF／media mapping、managed child revisions、明確交接。
- 不包括：生產等價或自動 OCR／vector conversion。
- 驗收／測試：mapping exactness、tamper、cancel、partial bundle、Save／Reopen／Undo／Redo、template page limit。
- 風險／回退：關閉 handoff，保留 artifacts／原來源。
- DoD：Preview 不會在任何交接／保存後被靜默升格。

### P6：Comparison／受限 Engineering（9–14 人日；另批，依賴 P4／artifact contracts）

- 範圍：AFP-to-AFP 結構／media／文字預覽／raster diff；named IMM、等長 raw TLE、完整自足 standard AFP merge／extract。
- 不包括：AFP-PDF 語意等價、RDW merge、任意 byte editor、資源替換、reflow。
- 任務／檔案：comparison／writer／documents service及原生 AFP工具；衍生新檔重新 index／preflight，P8 前僅內部草稿。
- 驗收／測試：ambiguous alignment、partial coverage、錯 patch、資源不自足拒絕、source alias／atomic failure。
- 風險／回退：可單獨停寫入工具，保留 comparison。
- DoD：每個操作明確 eligibility，不能把同 renderer diff 當 RIP qualification。

### P7：AFP Workflow／Project Versions（10–16 人日；另批，依賴 P5／部分 P6）

- 工作／檔案：workflow model／registry／serializer／AFP nodes；source link／new AFP project formats。
- 任務：typed outputs、v7、assets／hash、stale invalidation、cancel；舊格式不自動升級。
- 不包括：另一套 planner／sequence／barcode。
- 驗收／測試：v1–v6 golden files、新格式 round-trip、unknown version、tamper、authorization。
- 風險／回退：停新 registry，不降版覆寫新專案。
- DoD：舊專案不變，新 AFP nodes 不繞過原保護。

### P8：Production Control Adapter（13–21 人日；另批，依賴 P5／P7）

- 工作／檔案：AFP review provider、run identity／evidence adapter、既有 publisher。
- 任務：保留 Authorization、warning acknowledgement、expected／actual／verified、unit reconciliation、raw AFP pass-through。
- 不包括：未規格化設備 API；preview 未 qualification 仍不能升格。
- 驗收／測試：同源多批次、stale／missing evidence、variance、wrong units、output hashes、原子發布／重啟。
- 風險／回退：只停 AFP provider，PDF production 不受影響。
- DoD：Journal／舊 job／preview 無法代替正式批准。

### P9：macOS／Frozen Packaging／最終驗收（10–16 人日；另批，依賴所需階段及法律 gate）

- 工作／檔案：spec／worker manifests／admission、平台 native tools、QA／release plan。
- 任務：macOS architecture／native rendering／cleanup／codesign、private auth、Windows update compatibility。
- 不包括：自動公開發布。
- 驗收／測試：full regression、native UI／frozen smoke、安全、升級／回退、實體設備 UAT。
- 風險／回退：AFP 可停用；不覆蓋公開附件或替換舊正式 runtime。
- DoD：平台證據分開，Not Tested 如實標示，發布另批。

## 15. 檔案／模組級 WBS

### 15.1 AFP repository：先核對既有本機路徑

| 工作 | 修改 | 新增 |
| --- | --- | --- |
| Headless services | app.py、api/routes.py、api/pdf.py | backend/afpstudio/services/{contracts,errors,documents,rendering,preflight,reports}.py |
| Limits／cancel | viewer/index.py、renderer.py、jobs.py | Service context／capability adapter |
| Preview bundle | engineering/pdf_export.py | services/preview_bundle.py |
| Comparison／engineering | comparison.py、engineering/writer.py、documents.py | 對應 service facade |
| 基線／tests | tests/、.github/workflows/verify.yml | Headless／cancel／contract tests |

### 15.2 Host 新增，全部仍為計劃

| 路徑 | 責任 |
| --- | --- |
| `D:\Python_Project\PDFdocuEdit_Pro\afp\contracts.py` | DTO／protocol version |
| `D:\Python_Project\PDFdocuEdit_Pro\afp\session.py` | AFP identity／generation／state |
| `D:\Python_Project\PDFdocuEdit_Pro\afp\snapshot.py` | Immutable source／resource snapshots |
| `D:\Python_Project\PDFdocuEdit_Pro\afp\supervisor.py` | Process／cancel／close／crash |
| `D:\Python_Project\PDFdocuEdit_Pro\afp\worker_entry.py` | Private worker admission |
| `D:\Python_Project\PDFdocuEdit_Pro\afp\artifacts.py` | Paths／hashes／ownership |
| `D:\Python_Project\PDFdocuEdit_Pro\afp\rendering.py` | Qt image／cache adapter |
| `D:\Python_Project\PDFdocuEdit_Pro\ui\afp_workspace.py` | 獨立原生 AFP Studio |
| `D:\Python_Project\PDFdocuEdit_Pro\ui\afp_models.py` | 分頁 table／tree models |
| `D:\Python_Project\PDFdocuEdit_Pro\afp\handoff.py` | 後期、另批 provenance／mapping |
| `D:\Python_Project\PDFdocuEdit_Pro\afp\review.py` | 後期、另批 production provider |
| `D:\Python_Project\PDFdocuEdit_Pro\workflow\afp_nodes.py` | 後期、另批 typed nodes |

### 15.3 既有接線

- `D:\Python_Project\PDFdocuEdit_Pro\main.py`：AFP routing／entry。
- `D:\Python_Project\PDFdocuEdit_Pro\ui\workspace_modes.py`：第三模式與完整／compact labels，不保留二元 else。
- `D:\Python_Project\PDFdocuEdit_Pro\ui\workspace_mode_controller.py`：三模式 actions／focus／busy／shutdown。
- `D:\Python_Project\PDFdocuEdit_Pro\pyproject.toml`：host package discovery，AFP deps 不混入。
- `D:\Python_Project\PDFdocuEdit_Pro\PDFDocuEdit Pro.spec`：worker／resources／notices。
- `D:\Python_Project\PDFdocuEdit_Pro\scripts\build_release_candidate.py`：新 worker admission smoke。
- `D:\Python_Project\PDFdocuEdit_Pro\scripts\ci_plan.py`：新增適用 UI／cross tests。
- 後期才修改 `D:\Python_Project\PDFdocuEdit_Pro\composition\handoff.py`、`D:\Python_Project\PDFdocuEdit_Pro\composition\review\service.py` 及 `D:\Python_Project\PDFdocuEdit_Pro\workflow\model.py`／`registry.py`／`serializer.py`。

### 15.4 測試路徑

在 `D:\Python_Project\PDFdocuEdit_Pro\tests\afp\` 規劃 contracts、snapshot、worker_lifecycle、workspace_isolation、workspace_ui、rendering_compatibility、preflight_reporting、preview_mapping、workflow_compatibility、production_boundaries、frozen_worker 測試。UI 模組每個新 process 執行，不能依賴殘留 QApplication state。

## 16. 工程量、依賴及關鍵路徑

| 階段 | 基礎人日 |
| --- | ---: |
| P0 | 5–8 |
| P1 | 6–9 |
| P2 | 6–10 |
| P3 | 8–12 |
| P4 | 7–10 |
| 獨立 MVP 小計 | 32–49 |
| P5 | 7–11 |
| P6 | 9–14 |
| P7 | 10–16 |
| P8 | 13–21 |
| P9 | 10–16 |
| 完整基礎總計 | 81–127 |
| MVP＋25% | 40–62 |
| 完整＋25% | 102–159 |

```mermaid
flowchart LR
    P0 --> P1 --> P2 --> P3 --> P4
    P4 --> UAT["獨立 AFP Studio UAT／隔離驗收"]
    UAT --> Owner["擁有人批准互動項目"]
    Owner --> P5 --> P7 --> P8 --> P9
    Owner --> P6 --> P8
    P6 --> P7
```

API／worker lifecycle／來源 mapping／Authorization 為關鍵路徑。P6 可在契約穩定後獨立推進，但增加工程師不會把總日程直接除二。隔離 testing 包含於 MVP 估算；後續選擇的交互功能按批准範圍重估。未包括 parser rewrite、OCR／vector converter、bounded PTX renderer、未規格化設備 API、法律費用及實機等候。

## 17. 風險登記

| 風險 | 嚴重度 | 控制／停止條件 |
| --- | --- | --- |
| AFP／RIP 外觀不等價 | Critical | Fidelity 不升格；golden／設備未驗證不宣稱 production |
| Preview／Journal 繞過批准 | Critical | 既有 Authorization 唯一批准來源；負面測試 |
| Source／mapping 錯配 | Critical | SHA／snapshot／generation／artifact 全鏈綁定 |
| GPL／AGPL／PyQt 分發權利不清 | Critical | 公開前 legal gate |
| 三 Workspace 指令／資料混用 | High | Scope registry、獨立 Session／Undo／settings、隔離矩陣 |
| Worker 卡死／殘留 | High | Cancel＋deadline＋owned process cleanup |
| Shared Qt native crash | High | 不誇大隔離；native lifecycle regression |
| AFP 最新 CI 不穩 | High | P0 重現；不任意 skip |
| Python／Pillow／native conflicts | High | 獨立 runtime／lock／frozen smoke |
| Implicit 全頁 rendering | High | MVP 明確不支援 |
| Malformed／SVG 資源耗盡 | High | Limits／validator／bounded image |
| 舊專案破壞 | High | 新版本只新 AFP 專案；golden compatibility |
| 同源多批次 evidence 混用 | High | Run UUID，不只 source SHA |
| Resource attestation 誤報完整 | High | Inventory／loaded／rendered 分開 |
| Network source 變動 | High | MVP 拒絕，後期 local staging |
| 客戶文字進 logs／reports | High | Sanitized logs，全文 export 明確選項 |
| 平台驗收混用 | Medium | Windows／macOS 分開證據 |

## 18. 測試／Regression／Production UAT

### 18.1 Unit／Integration

- DTO／protocol versions、wrong ID／generation、nullable quantities／units、RDW offsets。
- Alias／hard-link／reparse／destination、atomic artifacts、formula escaping。
- Headless 與 standalone parity、snapshot stale、resource coverage、cancel／timeout／crash。
- Mapping exactness、bundle hashes、engineering reparse、job evidence 身分。

### 18.2 三 Workspace 隔離矩陣

- PDF／Designer 有 dirty document 時進入 AFP，狀態／Undo 不變。
- AFP indexing／export 期間切換 PDF／Designer，可正常操作，不因 mode 切換取消 AFP。
- Ctrl+O／W／Z／Y／Tab 及 Command Palette 只操作目前 Workspace；stale selection 不跨派。
- AFP close／crash 不刪 PDF tabs／Designer projects，不改既有 Review authorization。
- AFP profile／settings／source／cache 不出現在 PDF／Designer namespace。
- Quit 聚合各 Workspace 的工作與未保存狀態；取消退出不留下半關閉 Session。
- 不存在 Send to PDF／Designer、隱藏 handoff 或自動輸出開啟路徑。
- AFP 未使用時無 worker／native deps startup overhead。

### 18.3 Native UI／E2E

Open、navigation、search、Inspector、Preflight、reports；Cancel→Close→Exit→Restart；四文件、100 次開關；light／dark、100／150／200% DPI、多螢幕／窄窗、focus／keyboard。Offscreen 不代替 native。Browser／resvg 對照只證明兼容，不是獨立 RIP golden。

### 18.4 既有產品回歸

Workspace／handoff／document windows、PDF／PS open／cache、Annotation／Watermark／Extract、Designer／Media／Duplex／Barcode、Workflow core／branch／PDF operations、Production Review／Authorization、auth／source contract／unified release、Qt popup lifecycle。

未來實作驗證命令，現在未執行：

```powershell
& '.\.venv-dev\Scripts\python.exe' -m scripts.regression_suite `
  --group all --output build/probes/afp-integration/host-regression
& '.\.venv-dev\Scripts\python.exe' -m ruff check afp ui workflow composition tests/afp
```

AFP 在其核實 source root／獨立環境執行：

```text
python -m pytest tests -q --junitxml=studio-tests.xml
python -m pytest backend/vendor/readafp/tests -q --junitxml=readafp-tests.xml
```

macOS 另跑既有 `scripts.macos_test_plan` 及 AFP native／frozen smoke。保存 source／env／command／counts／skips／failures／time，不以歷史綠燈代填。

### 18.5 真實 UAT

先獨立 Viewer／Inspector／Media／reports UAT，再另批互動。後期使用已批准 customer AFP 與可信 RIP output，核對每頁／資源／封件邊界、expected pages／sheets／mailpieces、actual rejects／reprints／net good、barcode position／payload／Group／Sheet／EOG、dispatch evidence。Printer／RIP／Inserter 必須實機驗收。

報告分開標示 Implemented、Unit、Integration、Synthetic、Customer File、Printer／RIP、Inserter；未測列 Not Tested，不互相代填。

## 19. 回退及遷移

- 本次建立 `codex/afp-studio-isolated`；main 不前移。原產品未授權 merge／push。
- 不另建 worktree；切換分支前核對 dirty／untracked，不 reset／clean／stash 使用者檔案。
- AFP feature 可關閉；舊 PDF／Designer 不依賴 AFP worker 存活。
- 每階段完整 verified checkpoint，失敗只撤回相關能力，不 reset 整個工作區。
- 不覆蓋 AFP／PDF／舊專案；新 schema 不降版覆寫。
- 保留 mapping／manifest／diagnostics；只清理核實未使用的 owned partials。
- AFP standalone 保留 parity 參照；不手改兩套 parser。
- 不清理其他 worktree／venv／build／release；不覆蓋公開附件。

## 20. 已決事項、預設與外部 Gate

### 已由擁有人決定

| 項目 | 決定 |
| --- | --- |
| 架構 | B：原生 Qt＋獨立 AFP worker |
| 首階段 | 獨立 AFP Studio，與 PDF／Designer 完全分開其資料及功能 |
| Git | 新建測試分支 codex/afp-studio-isolated，不動 main |
| 平台／用途 | Windows 內部 UAT |
| 互動 | 獨立版穩定後逐項批准，不自動進入後續階段 |

### 本計劃預設

MVP 無 Pause／OCR／WebView／PTX 預覽／GIF workaround／UNC／Alpheus／跨 Workspace handoff；AFP profile、Session、Undo、settings、jobs、cache 獨立；actuals 先人工 evidence；preview 不升格；不造另一套 planner／barcode／Task Center。

### 外部資料

| 資料 | Gate | 缺失時 |
| --- | --- | --- |
| AFP 既有可寫工作區 | P0／P1 | 不自行 clone／fork engine |
| Rights／commercial entitlements | 公開前 | 停止公開，維持批准的內部範圍 |
| AFP／FormDef／resources corpus | P0／P4 | 只宣稱 synthetic coverage |
| 獨立 AFP Studio 擁有人 UAT | P4 後 | 不開始互動 |
| RIP golden／devices | P5／P8／P9 | 不宣稱 production equivalence |
| 設備 API 規格 | 另立接口工作 | 人工 evidence，不猜 API |
| macOS 硬件／帳戶 | P9 | AFP macOS Not Tested |

以上為 gate，不容實作者自行降低保護取得正面狀態。

## 21. 最終建議及下一個里程碑

先完成第三個獨立 **AFP Studio**，讓 PDF Workspace／Document Designer 的日常行為維持原樣。只共享必要 Shell／theme／global lifecycle；不預先接通跨 Workspace 資料或生產流程。

首個開發委派應為 **P0：來源／工作區／CI／權利／corpus**。完成後才是 headless engine、supervisor、獨立 Qt UI 及 Preflight／reports。P4 UAT 通過後再選擇 handoff／comparison／Workflow／Production Control，不自動全做。

五大風險：render／RIP 語意、source mapping、production authorization、worker／Qt lifecycle、依賴與授權。獨立 Workspace 減少早期耦合，但不能代替這些驗證。

本文件只記錄設計、既有證據及分支安排；尚未實作 AFP UI、修復 AFP CI、安裝依賴、修改 schema、執行整合回歸或產生發布候選。
