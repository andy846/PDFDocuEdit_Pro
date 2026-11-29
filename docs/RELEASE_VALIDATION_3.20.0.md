# Release Validation — 3.20.0

發布流程見 [GitHub 發布標準流程](UNIFIED_RELEASE.md)。本文件記錄準備狀態，發布後以同一候選的證據補錄結果。

## 來源及產物

| 項目 | 記錄 |
|---|---|
| 版本及範圍 | `v3.20.0`。Windows x64 及 macOS arm64 |
| 產品工作區 | `D:\Python_Project\PDFdocuEdit_Pro` |
| 發布分支 | `codex/unified-release-v3.20.0` |
| 整合基準 | `e94c3390719d8a3da6646681d3ab6bb8e4b241ae`。凍結 SHA 以候選索引及 GitHub run 登記為準 |
| Windows AFP engine | `c052802bbb9214bbbd86039a6f92d76c6d4f35be` |
| 候選 run、索引及判定 | Pending |
| 受控簽署、公開時間及附件校驗 | Pending |

## 驗收

| 項目 | 狀態 | 證據及限制 |
|---|---|---|
| 本機 Windows 整合回歸 | Passed | 整合基準的 245 個模組，3,795 項通過及 5 項略過。以 `build/probes/v3.20-integration/final-regression.json` 留存 |
| 本機原版 Launcher 啟動 | Passed | 原版 Launcher 二進位檔啟動隔離的 3.20.0，進入登入畫面。獨立測試使用一次性測試簽章完成舊協定升級。這兩項為本機整合證據 |
| Windows 正式候選回歸、打包及 frozen 啟動 | Pending | 待候選 run，包含 Windows AFP worker 未登入拒絕驗證 |
| macOS 正式候選回歸、打包及 frozen 啟動 | Pending | 待 Apple Silicon 候選 run |
| Windows AFP runtime 分發審查 | Pending | 待確認分發權利、對應原始碼及隨附聲明。見 [AFP 整合計劃](AFP_INTEGRATION_MASTER_PLAN.md#122-授權) |
| Windows 正式簽署、原版 Launcher 連續升級及設定保留 | Pending | 待正式候選簽章及隔離實測 |
| Windows 候選真實帳戶登入 | Pending | 待本候選實測 |
| macOS 候選真實帳戶登入、離線重開及跨版本更新 | Pending | 待本候選 Apple Silicon 實機驗收 |
| 草稿附件、公開 tag、簽章及三個更新入口 | Pending | 待簽署及發布 |

## 續做及交付

來源準備從 2026-11-30 開始。每個候選及發布階段的完整 SHA、run、起訖時間、耗時和附件核對另行記錄。

- Windows Managed Installer、Managed Portable 及兩個兼容更新入口：Pending。
- macOS Managed DMG 及 Apple Silicon 私人更新入口：Pending。Developer ID／公證實際狀態待候選核對。
