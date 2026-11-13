# AFP 整合 P0 基線紀錄

日期：2026-11-14（Asia/Hong_Kong）。狀態：**本機 Windows／內部開發 P0 通過；不是整合完成、遠端 CI 成功或發布驗收**。

## 工作區及權限

- Host：`D:\Python_Project\PDFdocuEdit_Pro`，`codex/afp-studio-isolated`。
- Host base：`2c5d75147ed35ae2561dde4ac099d06e74be152c`；main 不變，沒有 merge／push。
- AFP 原始來源：`C:\Users\andy8\Downloads\AFP-Production-Studio`，main，`ba005f9a52f7f342708af28247d6b1e3311c4cc0`。
- AFP inventory：399 個 Git-tracked paths，無 tracked modifications。
- AFP 僅有 `testing_AFP/` 五個 untracked files；只取得 Git 檔案狀態，不讀取其內容。
- Host `BOCHK.pdmp` 保留，不讀取或提交。
- Git metadata 在 sandbox 內的部分讀取會出現 worktree／cwd access 錯誤；已以獲批的唯讀命令重查，沒有修改 AFP Git config。

所有 probe／evidence 在 `D:\Python_Project\PDFdocuEdit_Pro\build\probes\afp-integration\`，按專案規範忽略，不把本機路徑／客戶資料上傳。

擁有人已明確批准 D 槽統一：完成複製到 `D:\Python_Project\AFP-Production-Studio`，使用 `codex/afp-studio-isolated`。以 Git-only clone、無 hardlinks 複製來源／歷史，399 個追蹤檔 SHA-256 及 HEAD ancestry 全部吻合。D 槽 repo upstream 指向公開 AFP repository；C 槽原目錄／main／未追蹤客戶資料保持不變。未複製 build／dist／third_party／venv／本機設定或私鑰。後續只以 D 槽 AFP 工作區開發。

本機 `source-copy-manifest.json` 保存逐檔 hash、排除清單及回復說明；不自動刪除 C 槽回退來源。

## 依賴隔離

本機 host Python 3.12.14、PyQt6 6.8.1、Qt 6.8.2、PyMuPDF 1.26.6、Pillow 11.3.0、pytest 8.3.5、Ruff 0.15.10 已重新核實。

Host 環境沒有 Flask、Werkzeug、resvg-py、defusedxml、pypdf、playwright 或 pywebview，不以修改 host 環境解決 AFP baseline。D 槽 AFP 獨立 `.venv-dev` 已安裝既有 requirements 及 Windows E2E dependencies，`pip check` 通過；CPython 3.12.14、Pillow 13.0.0、resvg import 已核實，exact freeze 保存在本機 probe。

AFP 已鎖依賴中 Pillow 13.0.0、resvg-py 0.5.0、pytest 9.0.3、PyMuPDF 2.1（test reader）與 host 不同，必須使用獨立環境；engine runtime 不包含 test PDF readers。已完成下述 Python 3.12.14 Windows source-suite 驗證；frozen runtime 尚未驗證。

## 遠端 CI 重查

2026-11-14 透過 GitHub connector 再核實 AFP main SHA 未改，run 43387361580／43387354110 仍為 failure，沒有把歷史 release 說明當成成功基線。

| 問題 | 已核實證據 | 根因／下一步 |
| --- | --- | --- |
| Windows export overwrite E2E | 一次 465 passed／5 skipped／1 failed；另一 Windows run 成功 | `Failed to fetch` 不能僅由 UI 文案判定原因。獨立環境重跑並收集 requestfailed／server／job evidence |
| Linux desktop tests | 九個 tests 需要 pywebview，但 workflow 僅 Windows 安裝 | 決定測試需要的是可 mock 的 dialog contract 還是真正平台 shell；保持 security assertions，不整組刪除或任意 skip |
| Linux hard-link test | `SourceChangedError` 早於預期的 `PdfExportError` | Source signature 含 ctime；test 建立 hard-link 後，export 先做 source checkpoint，再驗 destination。這是原始碼支持的假設，尚未在 Linux 本機重現 |

Hard-link 證據：`document_model/model.py:44 source_signature` 包含 ctime；`engineering/pdf_export.py:232` 執行 checkpoint，destination validation 在其後；test_pdf_export.py:261 建立 alias 後才呼叫 export。不能刪除 ctime 保護或概括吞掉 SourceChangedError。需用最小測試確認應調整驗證先後、fixture 或錯誤契約。

## 本機測試

使用 `.venv-dev` 及既有 `scripts.regression_suite.run`，每個 Qt module 在獨立 process 執行。首次 run 為 147 passed、1 failed、2 skipped；診斷及較短 D 槽 basetemp 重跑失敗 module 後，八個 modules 的最新適用結果合計 **148 passed、2 skipped、0 failures**。這是 targeted baseline，不是全產品 regression。

| Module | 結果 |
| --- | --- |
| tests/test_source_contract.py | 9 passed |
| tests/test_commands.py | 5 passed |
| tests/composition/test_workspace_modes.py | 42 passed；約 98.86 秒 |
| tests/composition/test_workspace_handoff.py | 15 passed；約 34.22 秒 |
| tests/test_document_windows.py | 28 passed |
| tests/test_production_authorization.py | 17 passed |
| tests/test_workflow_core.py | 25 passed |
| tests/test_release_production_boundaries.py | 首次 6 passed／1 failed／2 skipped；較短 D 槽 basetemp 重跑 7 passed／2 skipped |

首次 failure 在 `test_recovery_cannot_relabel_old_output_as_changed_template`。診斷保留原 `approve_routes` 呼叫，顯示六個 jobs 全因 sandbox 的長 Temp path 下字型檔建立失敗而 Blocked；並非新增 AFP 功能觸發。只把 pytest basetemp 改到新的、已核實屬於 D 槽 build/probes 的較短路徑，同一整個 module 即通過。沒有改產品、fixture、assertions 或 acknowledgement requirements。兩個 skips 是本環境缺 symlink／junction 權限，未冒稱已測。

原始 failure、診斷 JUnit／log 及成功重跑 XML 全保留。後續 AFP／host QA 應使用受控較短 D 槽 basetemp，不能在日誌上把第一輪 failure 抹去。

沒有執行客戶檔案、Linux-native、macOS、RIP、打印機或插封機測試。沒有開啟或關閉使用者正在實測的程式；browser E2E 使用 headless Edge 及 synthetic fixtures。

## AFP 本機修補及驗證結果

AFP checkpoint：`11628ec6739edadb3a4589cad64c3d47179eca8f`，只在 D 槽測試分支；main／C 槽原來源未改。

- 以 import blocker 在 Windows 重現缺少 optional pywebview 的九項原失敗：9 failed／23 passed；對 FakeWindow tests 注入 dialog constants 後 32 passed。安全／grant／missing-dependency 斷言保留，未用 stub 取代 native E2E。
- 新增 stale signature＋unsafe hard-link output 回歸，先觀察 SourceChangedError RED；調整先拒絕輸出來源別名、其後仍檢查來源 signature，GREEN。沒有刪 ctime、吞掉 source errors 或弱化每頁／precommit checkpoint。
- PDF export／desktop／security focused：123 passed。
- 原 Windows overwrite browser testcase：十個 fresh-process headless Edge runs 全通過，仍只列「未重現」，不宣稱原因已修復。
- 完整 postpatch Studio：467 passed／5 skipped（optional Alpheus 未建置）。
- 完整 postpatch readAFP：243 passed／15 skipped／3 xfailed。Skips 包括缺少指定 corpus 及 optional fontTools；未冒稱已測，未新增字型功能依賴。
- `pip check`、變更 Python 檔的 Ruff F 檢查、`git diff --check` 通過。
- 獨立 P0 code review：未發現 Critical／Important findings；reviewer 沒有代跑或代認證測試。

修補同時更正 GPLv3／AGPLv3 說明的絕對不相容說法，沒有改 LICENSE 或分發權利。原始 baseline、RED、GREEN、重跑、full JUnit 及 reviewer 限制全部保留。

## 授權及 Corpus

AFP root LICENSE／license docs 確認 Studio GPL-3.0-or-later；readAFP MIT notices 與 pinned upstream 必須保存。現有 GPL／AGPL 相容性文案矛盾已記錄於總計劃，未修改或作法律結論。

沒有讀取商業授權合約、私鑰或本機 secret。公開分發 legal gate 尚未完成；目前只進行批准的內部開發。

首批測試使用 `afpstudio.testing.synthetic` 生成資料。Git 追蹤的 reference corpus 只先做路徑／授權清單核對，不以 Downloads/testing_AFP 客戶檔取代測試 fixture。

## P0 出口條件

1. 確定 AFP 唯一後續開發位置及可回復來源；C 槽未追蹤資料不搬動。
2. 獨立 AFP 環境及 exact requirements／Python 證據。
3. 重現、分類及修補適用 AFP failures；不弱化 source／security tests。
4. Synthetic corpus、license／distribution gates 清楚列出。
5. Host boundary baseline 完整通過。

上述本機開發條件已完成，開始 P1。因未授權 push，遠端 CI 未重跑且仍為原來的 failure；本機結果不代填遠端 CI。Linux／macOS native 與公開分發 gates 留待對應階段，不提前啟用跨 Workspace 功能。
