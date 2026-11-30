# Release Validation — 3.20.1

發布流程見 [GitHub 發布標準流程](UNIFIED_RELEASE.md)。以下結果來自同一已簽署候選。

| 項目 | 狀態 |
|---|---|
| 版本及範圍 | `v3.20.1`，Windows x64 更新專用 |
| 來源 | D 槽產品工作區 `main`。發布分支為 `codex/windows-update-v3.20.1` |
| 凍結 SHA | `2f4f23937b1b37ac168cc8aa1eb1f15d322914e2`，與公開 tag 相符 |
| 驗證方式 | 擁有人要求跳過 GitHub Actions。以同一凍結 SHA 在本機執行原生回歸、打包及驗收 |
| AFP 引擎 | `c052802bbb9214bbbd86039a6f92d76c6d4f35be`。引擎來源、依賴及隨附 AFP／readAFP 聲明與上一版相符 |
| 本機完整回歸及 Windows 候選打包 | Passed。245 個模組，3,802 項通過、5 項略過、零失敗。候選登入畫面及未登入 Worker 拒絕測試通過 |
| 正式簽章及兩個更新入口 | Passed。已匿名取得公開更新清單及簽章，以程式原有驗證器核對。兩個 ZIP 均可下載 |
| 原版 Launcher 連續升級 | Passed。正式簽署包完成 `3.0.3 → 3.20.0 → 3.20.1`，原版 Launcher 雜湊不變，設定保留 |
| 候選真實帳戶登入 | Pending。擁有人於 2026-11-30 指示「先公開」，保留待驗結果 |
| GitHub 草稿、公開發布及附件核對 | Passed。10 個附件大小同 SHA-256 全部吻合。[v3.20.1](https://github.com/andy846/PDFDocuEdit_Pro/releases/tag/v3.20.1) |
| 簽署清單 SHA-256 | `fd12edfabe6ba89b02b7c2affb48fe659214ea561ebb77bb4cd057f7fb261d71` |
| 兩份 Windows ZIP SHA-256 | `20b58617bf0ff39b1e553fdfe4bd29db561e44065df71fecaad2da3c47334f8e`，各 379,797,077 bytes |

## 耗時及證據

以下為 2026-11-30 香港時間。

| 階段 | 時間 |
|---|---|
| 本機完整回歸與 AFP Worker 建置啟動 | 11:37:21 |
| 完整回歸通過 | 11:56:34 |
| Windows 原生候選完成 | 11:58:35 |
| 正式簽署完成 | 11:58:40 |
| 原版 Launcher 升級驗收完成 | 11:59:09 |
| 公開為 GitHub 最新正式版 | 12:05:09 |
| 完成公開簽章、雜湊及下載入口核對 | 12:05:22 |

詳細本機回歸、擁有人指示及公開核對在 `build/probes/release-v3.20.1/`。升級證據在
`build/probes/321signed/result.json`。

## 下載

現有 Windows Managed Launcher 可用 **Check for Updates** 升級。手動下載可用
[帳戶版更新包](https://github.com/andy846/PDFDocuEdit_Pro/releases/download/v3.20.1/PDFDocuEdit-Pro-v3.20.1-Update-Windows-x64-Private.zip) 或
[舊版 Launcher 相容更新包](https://github.com/andy846/PDFDocuEdit_Pro/releases/download/v3.20.1/PDFDocuEdit-Pro-v3.20.1-Update-Windows-x64.zip)。本輪交付範圍為 Windows x64 更新包。
