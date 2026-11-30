# Release Validation — 3.20.0

發布流程見 [GitHub 發布標準流程](UNIFIED_RELEASE.md)。本文件記錄同一候選的公開發布及驗證結果。

## 來源及產物

| 項目 | 記錄 |
|---|---|
| 版本及範圍 | `v3.20.0`。Windows x64 更新專用 |
| 產品工作區 | `D:\Python_Project\PDFdocuEdit_Pro` |
| 發布分支 | `codex/windows-update-v3.20.0` |
| 整合基準 | `e94c3390719d8a3da6646681d3ab6bb8e4b241ae` |
| 凍結 SHA | `e5704dc0a2fb2a0f5829e8d0ad893486d41ee0cf`，與 `v3.20.0` tag 相符 |
| Windows AFP engine | `c052802bbb9214bbbd86039a6f92d76c6d4f35be`。[引擎來源](https://github.com/andy846/AFP-Production-Studio/commit/c052802bbb9214bbbd86039a6f92d76c6d4f35be) |
| Windows 正式候選 | Run `46300131283` 通過。[GitHub Actions](https://github.com/andy846/PDFDocuEdit_Pro/actions/runs/46300131283) |
| GitHub Release | 2026-11-30 10:10:57（香港時間）公開為最新正式版本。[v3.20.0](https://github.com/andy846/PDFDocuEdit_Pro/releases/tag/v3.20.0) |
| 簽署清單 SHA-256 | `beeb65b3369731c8733cc78780872ca5de45b7302787bec9b0263275ef55b0bf` |
| 兩個 Windows ZIP 的 SHA-256 | `675801b13d769f88aca9a951db5b6f412854b4413a1a5a17257096f87987db63`，各 382,266,984 bytes |

## 驗收

| 項目 | 狀態 | 證據及限制 |
|---|---|---|
| 本機 Windows 整合回歸 | Passed | 整合基準的 245 個模組，3,795 項通過及 5 項略過。以 `build/probes/v3.20-integration/final-regression.json` 留存 |
| 本機原版 Launcher 啟動 | Passed | 原版 Launcher 二進位檔啟動隔離的 3.20.0，進入登入畫面。獨立測試使用一次性測試簽章完成舊協定升級。這兩項為本機整合證據 |
| Windows 正式候選回歸、打包及 frozen 啟動 | Passed | 245 個模組，3,797 項通過、3 項略過、零失敗。獨立 AFP Worker 未登入拒絕測試通過 |
| macOS 候選 | 本輪範圍以外 | 保留之前雙平台 run `46292125977` 的 macOS 產物及證據 |
| Windows AFP runtime 分發審查 | 擁有人確認 | 擁有人於 2026-11-30 確認已核對。已另核對凍結引擎來源及包內 AFP 與 readAFP 授權聲明 |
| Windows 正式簽署、原版 Launcher 連續升級及設定保留 | Passed | 原版 Launcher 用正式簽署包完成 `3.0.3 → 3.1.3 → 3.20.0`。Launcher 雜湊不變，測試設定保留 |
| Windows 候選真實帳戶登入 | 擁有人確認 | 2026-11-30 確認本候選已驗收 |
| 草稿附件、公開 tag、簽章及兩個 Windows 更新入口 | Passed | 10 個公開附件 SHA-256 及大小與簽署清單相符。以 Windows Schannel 匿名讀取公開清單、簽章及 ZIP 開頭，再用程式原有 Manifest 驗證器核對 |

## 耗時及證據

下表均為 2026-11-30 香港時間。

| 階段 | 時間 | 耗時 |
|---|---|---|
| Windows 正式完整回歸 | 03:19:49–03:49:48 | 29 分 59 秒 |
| Windows 正式候選打包 | 03:49:48–03:52:00 | 2 分 12 秒 |
| CI 附件上傳 | 03:52:00–03:52:20 | 20 秒 |
| 完成受控簽署 | 03:54:28 | |
| 完成原版 Launcher 升級驗收 | 03:55:01 | |
| 完成草稿附件核對 | 08:48:26 | |
| 公開發布 | 10:10:57 | |

正式 run 建立至公開共 6 小時 52 分 38 秒，含等待擁有人驗收。原版升級結果保存在
`build/probes/320signed/result.json`。草稿、公開附件、更新入口及擁有人確認紀錄保存在
`build/probes/release-v3.20.0/`。

## 下載及限制

- 現有 Windows Managed Launcher 可使用 **Check for Updates**。手動下載可用 [帳戶版更新 ZIP](https://github.com/andy846/PDFDocuEdit_Pro/releases/download/v3.20.0/PDFDocuEdit-Pro-v3.20.0-Update-Windows-x64-Private.zip) 或 [舊版相容更新 ZIP](https://github.com/andy846/PDFDocuEdit_Pro/releases/download/v3.20.0/PDFDocuEdit-Pro-v3.20.0-Update-Windows-x64.zip)。
- Windows Installer、Managed Portable 及 macOS 產物屬本輪範圍以外。
- 本機開發 Python 在發布後核對時未能驗證 HTTPS 憑證鏈。公開下載以 Windows Schannel 核對，Manifest 以程式原有公鑰驗證。
