# AFP Studio Windows 開發版實測

本輪只供 D 槽 `codex/afp-studio-isolated` 分支內部驗收，公開版本仍為 v3.1.3。沒有安裝包、GitHub 推送或跨工作區交接。需同時保留 D 槽 AFP repository 及其獨立 `.venv-dev`。

## 操作

1. 從既有 D 槽開發入口啟動，選上方 **AFP Studio**。窄窗標籤會縮成 **AFP**。首次切換不會啟動 worker。
2. 按 **Open AFP**，明確選 standard／RDW 及 fallback code page；如有外部 FormDefs，可一併選取。程式會在背景建立本機快照，不修改原檔。
3. 左邊選頁或使用頁碼；中央查看預覽；右邊查看 Structure、Media、Resources、Preview findings。下方是 Summary、Preflight 及 Search。清單分頁載入，不會為每個來源頁建立元件。
4. Search 搜尋的是可抽取的 preview text；留意 scanned／total 及 Complete／Incomplete，不能當作 OCR 或生產驗證。
5. **AFP profiles** 可新建、載入或匯入既有 AFP printer profile JSON。一般紙張／紙匣用表格編輯；進階規則保留原 schema。Save & Apply 先由原有 AFP engine 驗證，再保存於獨立 AFP library。此 library 與 Designer 的 Print Media／Detection Profile Library 分開。
6. **Export CSV／Excel** 匯出原有 AFP 完整報表。畫面最多顯示部分資源 findings，完整數量及完整報表提示會保留。覆寫須確認；不能覆蓋任何已開啟 AFP、FormDef、snapshot 或其 hardlink。
7. Cancel 可取消排隊或執行中的工作；沒有 Pause。worker 未回應時最多等待約五秒後終止該 owned worker。關閉文件／整個程式會等待其匯出與 worker 結束。

AFP profile library 預設位於 Qt 的 AppDataLocation 下 `afp-studio/profiles`；AFP session 暫存位於 CacheLocation 下 `afp-studio/sessions`。測試中使用 QSettings 隔離位置，不能以測試路徑推斷正式帳戶路徑。不要自行批量刪除 Windows Temp。

## 擁有人驗收清單

- PDF 有未儲存修改、Designer 有 Undo 記錄時，反覆切換三個工作區，確認狀態保留。
- AFP 工作執行中切換 PDF／Designer，確認 AFP 不因切換而取消；Ctrl+O／W／Z／Tab 和 Command Palette 只操作當前工作區。
- 各開 standard、RDW、缺 FormDef／缺資源、implicit PTX 文件；不支援的預覽應明示，不能靜默空白或顯示 Passed。
- 四份文件並存、快速換頁、搜尋、取消、關閉；兩個報表重疊匯出時關閉文件／程式，確認沒有背景殘留。
- 新建 profile、儲存、重新載入及匯入舊 JSON；取消排隊中的 Save & Apply 後可重試。
- 用兩個不同原檔名稱匯出 CSV／Excel，確認原檔名稱／路徑及 digest 正確。未知封數／派件量應保持 Unknown。
- 在深淺色、窄窗、100／150／200% DPI、多螢幕環境確認版面、焦點與字體；本輪沒有完成原生畫面的視覺驗收。
- 私人版登入失效時，確認 AFP 佇列、背景匯出停止，重新登入前不能啟動新工作。此項程式回歸不代替真實帳戶驗收。

預覽成功、Preflight 完成及軟件報表都不等於打印機／RIP／插封機驗收。MVP 沒有 Send to PDF／Designer、共用 Undo、Workflow node 或新的生產授權功能；P5 以後須另行批准。
