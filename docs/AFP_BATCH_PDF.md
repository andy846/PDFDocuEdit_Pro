# AFP Studio 批量轉 PDF

## 匯出

1. 喺 Windows 開發版選 **AFP Studio → Batch → Convert AFP to PDF…**。選來源資料夾。需要指定輸入格式或外部 FormDefs 時，展開 **Source options**。來源資料夾只掃第一層，按檔名順序處理 `.afp`。
2. 喺 **Output format** 揀 **PDF only** 或 **PDF + Canon JDF**，再用 **Choose output folder…** 揀本機輸出資料夾。
   變更來源資料夾或外部 FormDefs 後，結果表會先顯示找到嘅 AFP 檔名同總數。開始轉換時會再核對來源。
3. **PDF only** 可直接按 **Convert AFP files**。每份 AFP 會按原始頁序輸出一份同名 300 DPI 無損 PDF，僅需來源及輸出位置。可同時轉換最多兩份 AFP，清單維持檔名順序。同名輸出會按清單順序處理。紙款、單雙面及翻邊由打印時設定，PDF 保留來源頁數。
   可繪出嘅內嵌字形會保留喺點陣 PDF。對可以按 AFP 字型名稱、字形及位置核實嘅內嵌 TrueType，轉檔會使用原字型輪廓同字距。缺少 Unicode 映射嘅頁數會顯示喺結果詳情。遇到缺字或其他可繼續檢查嘅文字問題時，轉檔會掃描餘下頁面，列出受影響頁數同頁碼範圍。受影響檔案會標為 **Blocked**，詳情會顯示首個問題嘅原因。其他無法安全繼續檢查嘅錯誤會即時停止該份檔案。
4. **PDF + Canon JDF** 需要按 **Choose press profile…** 選一份對應 varioPRINT 6000 或 i300、控制器版本同 Media Catalog 嘅 press profile JSON，再按 **Convert AFP files**。每份 AFP 輸出至同名子資料夾。**Proof pending** 套件供設備試印。

轉檔期間檔案會留喺結果表，每行顯示排隊、轉換中或最終結果。同名輸出會略過。選取檔案後，下方可睇當前階段、完整原因或輸出路徑。關閉對話框會收起視窗，工作繼續執行。用 **Batch** 重開對話框，或選 **Cancel batch conversion**。取消時保留已交付嘅完整輸出。

套件包含 300 DPI 無損 RGB PDF、`default_ticket.jdf`、`media-plan.csv`、`job.json` 同交接說明。CSV 逐頁列出來源、輸出頁、群組起頁、實體紙張正反面、CALL TRAY 同補白原因。JSON 記錄紙張用量、裝置映射同 SHA-256。

## 設定 press profile

以下為示例。用 AFP Studio **CALL TRAY details** 核對 FormDef、Medium Map 同選擇器，再填實際 Media Catalog ID 或名稱、尺寸、紙重同實機紙匣。每款紙一筆。無名 FormDef 用空字串。當 AFP 使用已解析 Media Type 選紙，填 `media_type`；只有 Media Type 而無 CALL TRAY 時省略 `call_tray`。選擇器只接受十進制整數。每個 Catalog 識別值嘅紙匣同紙張規格須一致。

```json
{
  "schema": 1,
  "family": "vp6000",
  "controller_version": "實機 PRISMAsync 版本",
  "catalog_revision": "實際 Media Catalog 版本",
  "rendering": "300dpi-lossless-rgb",
  "max_pdf_bytes": 2000000000,
  "stocks": [
    {
      "form_def": "FORM01",
      "medium_map": "LETTER",
      "call_tray": 3,
      "tray": "Tray 1",
      "catalog_id": "A4_WHITE",
      "width_mm": 210,
      "height_mm": 297,
      "weight_gsm": 80
    }
  ]
}
```

裝置系列用 `vp6000` 或 `i300`。如有較低設備限額，填較少嘅 `max_pdf_bytes`，或以 `max_ticket_bytes` 設定工單大小。首版適用於一份、每面一頁、全份單面或固定翻邊嘅雙面工作。換紙或檔尾有可確認嘅不完整雙面紙時會補空白背面。混合單雙面、未能核對嘅紙款或版面控制、渲染缺字或其他未批准嘅診斷會阻止該份匯出。純 K、專色、分色及高於 300 DPI 嘅工作要採用另行驗證嘅流程。

## 設備驗收

1. 每種裝置用獨立設定同測試記錄。依設備已批准嘅匯入程序載入同一套件嘅 PDF 同 JDF。在 PRISMAsync 查核頁段、紙款、已裝載紙匣及單雙面翻邊，再開始試印。
2. 同來源 AFP 嘅參考印樣比較細字、條碼、黑色及每次轉紙位置。i300 加驗彩色。保留控制器及 Media Catalog 版本同試印記錄。
3. 完成實機試印後，將 `job.json` 嘅 `profile_sha256`、`converter`、`mode` 同 `binding_edge` 寫入 press profile 嘅 `qualification`，再填寫試印記錄編號，以及 `stock_sheets` 中已核實嘅紙款 ID。程式將吻合嘅設定、模式、翻邊同紙款標記為 **Profile qualified**。如同一裝置驗收多種單雙面模式，使用各自嘅 profile 檔案。設定有變時用新指紋記錄對應嘅試印證據。

```json
{
  "profile_sha256": "從待試印套件的 job.json 複製",
  "converter": "afp-pdf-rgb300-v1",
  "proof_reference": "本機試印驗收記錄編號",
  "mode": "simplex",
  "binding_edge": null,
  "stock_ids": ["stock_1"]
}
```

## 大批次軟件測試

Windows 開發環境以兩款紙、一次中途換紙、一次尾頁補白嘅合成 AFP，執行整條背景轉換、PDF/JDF 核對及原子交付流程。樣本頁面 25.4 × 38.1 mm，每頁一條彩色線。量度時同一部機有其他回歸測試執行。實際 A4 圖文工作耗時、大小及記憶體視內容而定。記憶體以 100 ms 間隔量度 Windows 私用位元組。

| AFP 頁數 | PDF 頁數 | 總耗時 | PDF 大小 | 主程式峰值 | AFP worker 峰值 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 2,000 | 2,002 | 37.70 秒 | 2,028,461 bytes | 336.5 MiB | 29.6 MiB |
| 8,000 | 8,002 | 130.09 秒 | 8,162,475 bytes | 322.0 MiB | 41.9 MiB |

另以 A4 雙面合成檔驗證紙款頁段、補白、混合單雙面拒絕、取消、轉換期間來源變動及磁碟空間不足。Canon 6000 同 i300 嘅實機試印仍待進行。

Windows AFP Studio 回歸 115 項通過，1 項因缺少 symlink 權限跳過。共用紙張及 JDF 測試 30 項通過。AFP 引擎完整回歸 582 項通過，5 項因選用 adapter 未建置跳過。最後媒體及轉換修補後再跑 152 項相關引擎測試，全部通過。兩份 A4 PDF 另通過 `qpdf --check`。完整主程式回歸提前結束，未取得完整結果。
