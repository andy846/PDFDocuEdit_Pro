# AFP P2 — Windows 隔離程序記錄

日期：2026-11-14。D 槽測試分支；主程式 UI 尚未接線。不是 frozen／發布驗收。

## 已驗證的界線

- `afp/contracts.py`：version 1 JSONL、1 MiB frame limit、session／request／generation／source identity、受限操作集合。
- `afp/snapshot.py`：背景複製與 SHA-256、本機／reparse 檢查、來源及 FormDef 變動檢查、帶 owner metadata 的 session root；只刪除核實屬自己的目錄。
- `afp/artifacts.py`：相對路徑、大小、SHA-256 及 source association；拒絕 traversal、ADS、UNC、symlink／junction。
- `afp/worker_entry.py`：engine import 前 admission；frozen 缺少私人 auth config fail closed。source 開發模式沿用既有本機 auth policy。沒有 Flask／WebView／Qt／PDF engine import。
- `afp/resources.py`：Windows Job Object 每 worker 1 GiB hard memory limit，owned children 隨 job handle 關閉；不終止其他程序。
- `afp/supervisor.py`：最多四文件／兩個執行中的任務、2 GiB admission 門檻、QThreadPool 準備、QProcess 狀態與過期回應防護、獨立取消檔、五秒終止未回應 worker、非同步關閉。
- `afp/publication.py`：所有 AFP 原檔／FormDef／snapshot 共用 parent source guard；跨 worker 也不能覆蓋來源或 hardlink。最後核對與原子 rename 使用相同鎖。

## 測試結果

`python -m pytest -q tests/test_afp_contracts.py tests/test_afp_publication.py tests/test_afp_worker.py tests/test_afp_supervisor.py tests/test_afp_resources.py --tb=short`

初次組合：34 passed、1 skipped。其後新增 100 次開關測試，先重現 Qt Session 累積；修正延後釋放後：1 passed，100 次真實開檔／關閉共 109.58 秒，沒有 Session／session root 殘留。最終組合：35 passed、1 skipped，122.07 秒，包含再次執行 100 次開關。

真實 Windows subprocess 驗證包括：PNG／CSV artifact、來源一致性、開檔期間關閉、worker crash 隔離、五秒取消未回應 worker、64 MiB 測試 job 拒絕 128 MiB allocation、終止 owned child 而無關 child 繼續運行。只使用合成 AFP。

1 skipped：目前帳戶沒有建立 Windows symlink 權限；實作有 reparse 檢查，但不能把該 skip 當作 junction 實測。

本機原始 log 在 `build/probes/afp-integration/`。未執行 native Linux／macOS、host crash 實測、真實大型客戶 AFP、完整性能矩陣、frozen runtime 或實體設備驗收。Memory admission 是啟動門檻，不是所有 worker 的共同 hard cap。

## 下一步

接入獨立 AFP Studio、原生 viewer／inspector、profile／preflight／report UI，並測三工作區 shortcuts／menus／focus／shutdown。P2 測試不能代替 P3–P4 或 owner UAT。公開打包與 P5+ 仍未授權。
