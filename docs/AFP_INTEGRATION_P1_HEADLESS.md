# AFP P1 — Headless Engine 驗證記錄

日期：2026-11-14。僅 D 槽隔離開發分支；沒有推送、合併或發布。

AFP P1 checkpoint：`3de9f92b781e894a7df78517457a4da8c0f49e1e`；AFP `main` 仍為 `ba005f9`。

## 已實作

在既有 AFP repository 增加 `afpstudio.services` facade，沿用 DocumentStore、streaming index、renderer、media preflight、statistics、CSV／Excel 和 preview-text search。原 standalone HTTP routes 改用共用 search／preflight snapshot helper；沒有第二套 parser、媒體規則或生產批准流程。

- 開檔核對 SHA-256，使用明確的 standard／RDW 選擇及來源 handle。
- 原有 field rows 共用，保留 physical byte offsets；分頁不建立整份 QWidget 清單。
- Unbracketed／implicit PTX 僅可診斷，不進入 eager 全文件 SVG 建立流程。
- PNG 經原有 SVG 安全 validator、geometry 限制及 resvg；標記 preview，不宣稱生產等價。
- Profile 變更重用 index，但完整 settings fingerprint 必須改變，即使改的是未用 media map。
- 所有 native session 的來源、FormDefs、原始來源參照在完整生命週期保留既有 source reservation；最後發布鎖內再次核對來源與取消。
- 報表沿用原子發布與 JobContext committed 語意。畫面只回傳有界摘要，完整 findings 保留在原 engine／報表。
- Mailpieces／dispatched 沒有可靠資料時保留 unknown／null。

## 驗證

獨立 D 槽 AFP `.venv-dev`：CPython 3.12.14；host 依賴未變。

| 檢查 | 結果 |
| --- | --- |
| Headless services／DocumentStore／index 針對性測試 | 54 passed |
| 完整 Studio：`python -m pytest -q tests --tb=short` | 500 passed、5 skipped |
| readAFP：`python -m pytest -q backend/vendor/readafp/tests --tb=short` | 243 passed、15 skipped、3 xfailed |
| 新 services／測試 Ruff | Passed |
| 既有修改檔案 Ruff F checks／diff check | Passed |

六項獨立審查回歸先重現失敗再通過：後開 diagnostic source、後開 original source alias、等待發布鎖時取消、等待鎖時來源改動、JobContext committed、單頁 5,000 findings 的有界回應。

完整 Studio 的五項 skips 為未建置的 optional Alpheus JAR。readAFP skips／xfails 為既有 corpus／字型／producer 差異；不是新增的通過結果。

本機完整 log／XML 位於 `build/probes/afp-integration/p1-final/`；不提交原始本機證據或環境設定。首次完整 suite 已成功，但其後補跑 readAFP 時曾為調查測試日誌延遲中止 runner；已單獨補跑 readAFP 並保留 XML。延遲來自新增 host 測試的巨型自動測試名稱及日誌，不是產品程序；已用固定短 ID 重跑。

## 未驗收與限制

沒有真實客戶 AFP、實體打印機／RIP、native Linux／macOS 或 frozen worker 驗收。P0 的間歇性 standalone browser fetch failure 未確定根因；本次 native facade 不使用 Flask／WebView transport。公開分發、授權及打包 gate 仍未開放。

P2 的 host snapshot／IPC／worker 實作另有測試，不能把 P1 engine 通過視為 P2–P4 已完成。跨 Workspace handoff、共同生產批准與後續 P5+ 不在本輪授權內。
