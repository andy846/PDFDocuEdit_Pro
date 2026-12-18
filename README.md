# PDFDocuEdit Pro V3.41.0

> Windows 日常開發／實測固定使用 `D:\Python_Project\PDFdocuEdit_Pro` 及 `.venv-dev`；啟動請用 `scripts\launch_dev.cmd`。[開發位置、環境及回退說明](docs/DEVELOPMENT_WORKSPACE.md)。

**PDF Editing & Print Production Suite** — PDF Workspace 支援 PDF 編輯，Document Designer 支援 Mail Merge、PDF 套印及可覆核的生產工作流。Windows 版加入獨立 AFP Studio。文件及客戶資料在本機處理。

## v3.41.0 — AFP Studio 狀態列

- AFP Studio 沿用 PDF Viewer 嘅底欄設計，集中顯示檔名、容量、來源頁碼、縮放、頁面尺寸同工作狀態。窄窗可停喺檔名查閱完整尺寸。
- 喺底欄 **Fit** 旁切換 **Logical Pages** 同 **Sheet Preview**。預覽上方一行保留實際 DPI、預覽警告、**CALL TRAY** 同 **Findings**。
- 工作進度跟所屬分頁顯示，長時間工作可喺進度列取消。Windows x64 Managed Launcher 可用 **Check for Updates** 升級。 [發布說明](docs/RELEASE_NOTES_3.41.0.md)

## v3.40.0 — AFP 工程工具及 Document Designer

- **AFP Studio** 新增歡迎頁，頂欄對齊 PDF Workspace，騰出更多預覽空間。
- **⋯ → AFP Organizer…** 支援重排 Page Group、抽取完整 Document、跨檔合併及核對複印範圍同紙匣。完整單面 Document 合併可選重新命名第二份 AFP 嘅衝突 Medium Map。
- **⋯ → Resource Manager…** 可查閱資源，覆核後用第二份 AFP 替換同名 Medium Map 紙匣、定位文字 Overlay／Page Segment，或符合條件嘅內嵌 TrueType 字型。輸出新 AFP、Excel 對照表及驗證記錄。 [AFP 工程操作及支援範圍](docs/AFP_NATIVE_ENGINEERING.md)
- **Document Designer → Text layout → Shrink to fit** 可為文字物件設定最小字號。Production Review 列明實際字號及仍然超出嘅項目。Record Preview、Mail Merge 同 PDF Overlay 減少重複計算。
- Windows x64 Managed Launcher 可用 **Check for Updates** 升級。 [發布說明](docs/RELEASE_NOTES_3.40.0.md)

## v3.34.0 — 選區抽取、OCR 及 Merge PDF 來源覆核

- **Extract Text Region** 同 Visual Workflow **Extract Regions** 共用逐頁分析，各選區沿用原有文字邊界同欄位規則。
- **OCR → Create searchable PDF** 加入 **Skip pages with extractable text**。預設處理所有所選頁面。OCR 逐頁清理暫存影像，完成後列出處理及略過頁數。
- **Merge PDFs → Advanced → Strict source verification** 用 SHA-256 綁定覆核嘅來源內容同頁範圍，輸出前再次核對。來源有變動時停止並保留舊輸出。
- **Compare PDFs** 改善大文件插刪頁配對，不確定嘅頁面列為 **Needs review**。**Advanced Page Organizer** 減少套用計劃時嘅重複文件備份。
- Office 轉檔先驗證新 PDF，試算表合併保留同名欄同長編號，Deep Search 會報告條碼解碼錯誤。
- Windows x64 Managed Launcher 可用 **Check for Updates** 升級。[發布說明](docs/RELEASE_NOTES_3.34.0.md)

## v3.33.0 — Batch Redaction 工作台及 Deep Search

- 開啟 PDF 後，揀 **Annotate & Edit → Batch Redaction…**。每行輸入一個區分大小寫嘅精確詞句，或用 **Draw area** 新增區域。留空頁範圍即掃描全份 PDF。
- 用 **Review** 定位候選、批准或排除。可勾選多頁再確認批量批准，有依賴頁面幾何或影響框外內容嘅項目需要個別覆核。掃描頁可用 **Add page area** 框選。
- **Save Verified PDF…** 預設儲存新 PDF。要同時交付 Excel 覆核報告，可喺 **Output** 勾選 **Include Excel Review Report**。程式會重開輸出並驗證批准範圍內嘅文字、影像及向量內容。
- **Deep Search** 大批精確文字搜尋可並行掃描 PDF，網絡磁碟支援有限 RAM 緩衝。搜尋結果保留原有命中位置、文段及排序。取消時保留已完成文件。
- Windows x64 Managed Launcher 可用 **Check for Updates** 升級。[發布說明](docs/RELEASE_NOTES_3.33.0.md)

## v3.32.0 — AFP 預覽與轉檔、Banner Sheet

- 可將 `.afp` 檔案從 Windows 檔案總管拖入 AFP Studio 開啟。
- 改善 AFP 內嵌影像、字型及浮水印疊印。未能核實字形時，可在 **Preview Findings** 查閱碼位。
- **Print PDF、Batch Print 同 Direct Print AFP** 共用上次按 **Print** 時確認嘅 Banner Sheet 選項，並採用新版黑白工單版面。
- Windows x64 Managed Launcher 可用 **Check for Updates** 升級。[發布說明](docs/RELEASE_NOTES_3.32.0.md)

## v3.31.0 — 打印 Banner Sheet

- **Print PDF、Batch Print 同 Direct Print AFP…** 可選 **Add Banner Sheet**，每份副本前印一張作業摘要，包括原始檔名、送印時間、選印頁碼、份數同打印設定。
- Banner 沿用正文嘅紙張及紙匣。雙面打印時 Banner 背面留白，正文由下一張紙正面開始。
- Windows x64 Managed Launcher 可用 **Check for Updates** 升級。[發布說明](docs/RELEASE_NOTES_3.31.0.md)

## v3.30.0 — PDF 檢查、批量遮蓋覆核及 AFP 直接列印

- **Outline** 顯示原生目錄、實際頁碼同頁面標籤。**Go to Page Label…** 支援 `iv`、`A-12` 等精確標籤。
- **Layers** 以獨立預覽查閱及暫時切換圖層。儲存及列印沿用原文件設定。
- 首次加入單份 PDF 多頁遮蓋覆核，同埋經重開驗證嘅 PDF 及 Excel 交付。
- AFP Studio 顯示目前來源頁尺寸同原檔大小。按 **Ctrl+P** 開啟 **Direct Print AFP…**，由 Windows 印表機設定控制紙匣、雙面同份數。
- Windows x64 Managed Launcher 可用 **Check for Updates** 升級。[發布說明](docs/RELEASE_NOTES_3.30.0.md)

## v3.21.0 — PyMuPDF 2.2

- Deep Search 預設精確搜尋，可選 **Fuzzy text matching**，按實際命中文字及編輯距離覆核。條碼仍用精確匹配。
- **Repair PDF → Safe Repair** 可選 MuPDF 原生修復，預設沿用 qpdf。兩種模式都會驗證衍生 PDF。
- 改善階層表單計算及旋轉頁面嘅內建 Stamp。
- 現有 Windows x64 Managed Launcher 可用 **Check for Updates** 升級。[發布說明](docs/RELEASE_NOTES_3.21.0.md)

## v3.20.1：AFP 網絡開檔與滾輪縮放

- AFP Studio 可從 Windows 網絡磁碟及 SMB 分享開檔，並在背景建立本機快照。
- 按住 **Ctrl** 滾動滑鼠滾輪可縮放 AFP 預覽。
- 本版提供 Windows x64 Launcher 更新包。[發布說明](docs/RELEASE_NOTES_3.20.1.md)

## v3.20.0：Windows AFP Studio

- 開啟 Standard／RDW AFP，支援外部 FormDef、頁／群組導覽、頁面文字及 AFP 索引搜尋。
- 預覽優先使用可核實的內嵌字形，按需要補至 300 DPI。**Preview Findings** 顯示字形替代或渲染問題。
- 查閱結構、資源、Preflight、CALL TRAY 原始值及 Printer Profile 映射。
- 批量 Excel 報表按檔案列出頁數、封數及可確認的紙張用量。**PDF only** 輸出 300 DPI 無損 PDF，**PDF + Canon JDF** 須指定 Canon Press Profile 及另作設備驗收。
- [AFP Studio 操作說明](docs/AFP_STUDIO_UAT.md) · [批量轉檔說明](docs/AFP_BATCH_PDF.md) · [v3.20.0 驗收紀錄](docs/RELEASE_VALIDATION_3.20.0.md)

v3.1.3 提供 Windows x64 Managed 更新包及舊 Launcher 相容入口。詳見 [v3.1.3 驗收紀錄](docs/RELEASE_VALIDATION_3.1.3.md)。

## v3.1.3：平滑圓角選單及匯出進度修補

- 選單、子選單、下拉框及標準 Tooltip 使用 14px 平滑圓角；主體實色，邊緣抗鋸齒，維持原有深淺色及操作方式。
- 修正首次選單的透明邊緣初始化、可編輯下拉框背景及 Qt 暫時包裝物件的狀態保存；保留視窗安全清理。
- Extract Text Region 匯出成功後進度顯示完整 N/N；失敗、取消或來源變動不會冒充完成。
- 本輪僅 Windows Managed 升級包；PyMuPDF 保持 1.26.6。macOS、實體多螢幕及生產設備驗收不冒認完成。
- 詳見 [Release notes](docs/RELEASE_NOTES_3.1.3.md) 及 [圓角驗證](docs/POPUP_SMOOTH_EDGES_VALIDATION.md)。

## v3.1.2：多選區文字抽取、直向工作台及一步 Excel 匯出

- Extract Text Region 每個命名選區對應一欄，多行保留在同一儲存格；支援 Raw／Clean、格式及缺字層問題、所選頁面與分頁結果。
- 左側全高度 PDF 預覽，右側集中欄位屬性、結果及操作；選框具編號名稱、重疊選單、複製偏移及 Undo／Redo，記住視窗和面板比例。
- 正常按 Extract & Export Excel 即可完整抽取並儲存，Try 10 pages 為可選試抽；試抽結果不冒充完整資料。
- 沿用 SQLite、既有原子匯出、來源保護、取消與安全關閉；More 保留 CSV／TXT、只抽取及 Visual Workflow 交接。
- 擁有人已驗收來源 `3b710c5`；完整原生回歸、封裝及升級證據另行記錄，不代填 frozen 帳戶登入。
- 詳情見 [Release notes](docs/RELEASE_NOTES_3.1.2.md)、[操作說明](docs/EXTRACT_TEXT_REGION.md) 及 [開發驗證](docs/EXTRACT_TEXT_REGION_VALIDATION.md)。

## v3.1.1：標註移動／縮放及 Deep Search 安全退出

- 修正 Highlight、Underline、StrikeOut、Squiggly、Ink、Polygon 拖動／縮放靜默無效；更新原生點位、保留外觀及既有交易／Undo 路徑。
- 關閉程式時協作取消及等待 Deep Search 的搜尋、查詢及匯出，包括已暫停或隱藏的搜尋視窗，避免視窗消失後程序仍留在背景。
- 擁有人已在 `0e25c15` 完成這輪實測驗收；正式候選的 CI、封裝及升級證據分開記錄。
- PyMuPDF 保持 1.26.6；本版不啟用 PyMuPDF 2.0。
- 詳情見 [Release notes](docs/RELEASE_NOTES_3.1.1.md)、[標註幾何](docs/POINT_ANNOTATION_GEOMETRY.md) 及 [Deep Search 關閉](docs/DEEP_SEARCH_SHUTDOWN.md)。

## v3.1.0：安全重開、暫存清理及水印完整性

- 關閉時按真正完成的視窗退休狀態處理；Apply／Discard 之後再開 PDF 使用有效的新 Viewer，避免交給已關閉的隱藏視窗。
- 安全退休文件時釋放該文件擁有的 Undo／Redo 暫存 PDF；不掃描或刪除其他程式及歷史暫存檔。
- 文字水印逐字檢查字型、使用既有附帶 fallback，並核對序列化輸出字碼；缺字及不支援成形明確拒絕，保留原文件及水印。
- 文字／圖片透明度支援 0–100%；修改其他屬性或原位點擊滑塊不會把原有小數透明度取整。
- 詳情及限制見 [v3.1.0 Release notes](docs/RELEASE_NOTES_3.1.0.md)、[水印完整性](docs/WATERMARK_INTEGRITY.md)、[關閉重開](docs/WATERMARK_CLOSE_REOPEN.md) 及 [暫存生命週期](docs/TEMP_PDF_LIFECYCLE.md)。

## v3.0.11：旋轉註解、水印與圖片／印章編輯

- 修正 PDF 開檔失敗後的狀態復原；渲染持續失敗時提供重試／關閉，成功訊息等到實際顯示頁面才出現。原先間歇空白 Tab 的唯一自然觸發原因仍未確認。
- 修正旋轉頁面上的 Stamp、圖片／簽名、FreeText、Callout 比例、方向及縮放位置。
- 水印加入位置、尺寸、任意角度、透明度及背景預覽，儲存重開後仍可選取、移動、縮放、編輯及刪除本程式新增的水印。
- Insert Image 比例選項即時生效；圖片和 Rubber Stamp 支援小數角度。傾斜圖片沿自身方向縮放，保留原圖及印章向量內容。
- 詳情見 [v3.0.11 Release notes](docs/RELEASE_NOTES_3.0.11.md)、[編輯可靠性](docs/ANNOTATE_EDIT_RELIABILITY.md) 及 [圖片／印章控制](docs/IMAGE_STAMP_CONTROLS.md)。

## v3.0.10：可重用偵測 Profile、生產輸出與編輯改善

本版依擁有人要求準備 Windows 更新包；正式發布及驗收狀態見上述紀錄。

- Smart Mailpiece Detection 重用同一 PDF Page Index，支援多文件類型規則、分類與例外覆核；明確接受後才進入既有生產流程。
- Detection Profile Library 整合 Save／Open／Import，保留不可變修訂；新建及改名檢查同名，舊有重名項目保留並可辨認。
- Customer Production Profile 可重用偵測規則及 TemplateID 對應 Overlay；序號、雙面補白、條碼及正式批准仍沿用既有安全關口。
- PDF／PS 按完整信封分件，提供容量上限及帶有紙數、封數、D／S 的可自訂檔名。見 [輸出限制](docs/BOUNDED_PRODUCTION_OUTPUT.md)。
- PostScript 輸出使用無損資源去重；Editor 加入已驗證轉換快取、進度、取消及分段耗時。
- Production 改為緊湊控制台；修正旋轉後編輯工具選取邊界及 Designer 頁面操作。外部開啟 .pdcx／.pdflow 使用正確 Designer 路由。
- 新分類／Overlay 功能使用 overlay v9；舊格式可讀，新 v9 專案不能用舊版本開啟。實體打印機／插封機及 macOS 本輪未驗收。
- 詳情見 [Release notes](docs/RELEASE_NOTES_3.0.10.md) 及 [Profile 相容性說明](docs/SMART_MAILPIECE_PROFILES.md)。

### Command Dispatch Safety 與 Production Review Dashboard

- Command Palette 執行前重新核對目前模式、精確指令 ID 及可用狀態；舊選項、停用指令或檢查失敗不執行。
- Production Review 的 Summary 加入唯讀 dashboard：預計封數／頁數、實體紙張、補白背面、單雙面、紙種、Printer Profile、輸出位置及問題入口。
- 覆核、正式確認、生成中、PDF 發布及 reports-only 發布分開顯示；來源或設定變更仍須重新覆核。
- Planned barcode validation 與 Final output decode 分開；只展示同一工作／快照的解碼計數。Direct Content QR 等未能證明全面覆蓋的情況標示 Incomplete，不聲稱全部驗證成功。
- 字體替換保留現有掃描數字及報告入口；缺失資料顯示 Not Available，不推算實體輸出頁面。
- 窄窗使用既有 Mailpieces／Details 切換；完整計劃可展開，警告確認及批准安全關口保持不變。
- 驗收與限制見 [M0 + M4 consolidated review](docs/M0_M4_REVIEW.md)。

## v3.0.9：列印與關閉狀態修補

- Single / Batch Print 共用紙張能力驗證；不支援或回報不一致時先確認輸出紙張，保留取消及批次略過。
- Fit 使用列印啟動後的可列印範圍重新計算；修正重複邊距及批次橫直向設定保留。實際公司打印機待驗收。
- Deep Search 首次開啟恢復緊湊版面。
- PDF / Designer 共用安全關閉狀態條；平常隱藏，等待超過三秒或失敗才出現。清理前可返回工作，清理後安全重試；保留跨視窗退出邊界。
- 詳情見 [Release notes](docs/RELEASE_NOTES_3.0.9.md) 及 [驗收記錄](docs/RELEASE_VALIDATION_3.0.9.md)。僅 Windows 更新包；首次安裝及 Mac 附件沿用上一個完整版本。

## v3.0.8：Windows 更新專用發布

- Deep Search 改善執行時的 UI 回應，支援 Pause／Resume，暫停不清除已完成搜尋。
- Template Designer 集中紙張／Call Tray 及條碼內容來源設定；旋轉物件可按可見外框移至頁邊。
- Visual Workflow 沿用模板選紙設定、區分資料接受與正式生產覆核，來源改動後提示重新檢查。
- PS 生成顯示階段、已用時間及可取得頁數；未知進度不再長停 0%。實際客戶文件轉換緩慢的成因仍待核實。
- 只發布 Windows 更新包、兩組簽章及校驗附件。Mac 保留 v3.0.7；舊 Mac 更新器查看此 Windows-only latest Release 會提示缺少 Mac 更新附件，已安裝程式可照常使用。
- 本版發布與驗收狀態見 [v3.0.8 驗收記錄](docs/RELEASE_VALIDATION_3.0.8.md)。

## v3.0.7：操作回復與生產可靠性

- 重開已有 PDF 直接聚焦原分頁／視窗，清理開檔狀態而不遮蓋其他任務；保留未保存內容與 Undo。
- 操作失敗後保留 reader／文件生命週期；有限等待、Qt callback 防護及明確關閉進度，保留可操作的自訂關閉按鈕。
- 切換分頁、Split View 或獨立視窗時，狀態列頁面尺寸同步。
- 支援對適用的特別色掃描圖片作真正像素遮蔽，轉為 process colour 前會提示；保留交易回復及安全保存。
- Windows／Mac 共用原生 qpdf，讓 Font Preflight / Safe Embed Fonts 獨立驗證及打包一致。
- PS 生成前先檢查 Ghostscript；零筆資料的報告工作不需要 PS 元件。失敗摘要保留 PS／JDF 的實際選擇，不聲稱未發布成果已完成。
- 原生 Mac 發布計劃加入本輪錯誤回復與重複開檔測試。更新路由、公鑰及專案格式保持一致。

詳細內容與限制見 [v3.0.7 Release notes](docs/RELEASE_NOTES_3.0.7.md)。上一版 [v3.0.6](https://github.com/andy846/PDFDocuEdit_Pro/releases/tag/v3.0.6) 及其附件保留。

## v3.0.8：Template Designer 設定分工

- Design 集中 **Paper / Tray…**、Simplex／Duplex；僅有 Inserter I25 才顯示 **Inserter… → Apply barcode to required fronts…**。
- Production 顯示唯讀紙種、Printer Profile、有效選紙指令及條碼數量摘要；修改返回 Design，正式覆核／批准保持原有安全關口。
- Barcode／QR 明確選擇 Direct Content 或 Barcode Logic；首次設定保留 `{{Seq}}` 等欄位，預覽數字不會被存成固定值。取消、草稿及 Undo 保留既有內容。
- 旋轉物件的 X／Y 以實際外框左上角顯示；條碼轉 90° 後仍可拖動、微移或對齊至頁邊。已有模板位置保持不變，W／H 仍為旋轉前尺寸。
- Blocked 覆核直接顯示原因及 Issues，區分已檢查與預計數量。以上介面修補包含於 v3.0.8 Windows 更新包。

## 開發更新：Visual Workflow 設定、核對與生產

- 新 Media Assignment 節點預設沿用模板／Overlay 的選紙設定；只有明確選擇 **Workflow override** 才覆寫。舊節點沒有來源旗標時維持原有覆寫行為。
- 模板頁數與實體輸出頁數分開顯示；雙面但未啟用選紙時亦計入補白背面，Split Output 保留既有實體頁數契約。
- **Accept data & jobs** 接受資料、映射和工作清單；正式生成仍需独立 **Production Review** 及本次工作階段的批准。
- 返回 Workflow 以背景檔案檢查提示來源過期；開啟模板的未保存修改亦撤回待生產工作的接受狀態。已完成成果保留，最終生產仍使用內容雜湊驗證。
- Issues 返回實際的設定來源；從 Workflow 開啟模板可 **Return to Workflow**。生產輸出資料夾獨立記住，不沿用 profile／圖片瀏覽位置。
- 詳細責任、相容性和驗收見 [Workflow 設定與覆核說明](docs/WORKFLOW_SETTINGS_REVIEW.md)。此更新包含於 v3.0.8 Windows 更新包。

## 開發修補：Windows 開啟 Designer 專案

- Windows 外部開啟 `.pdcx／.pdflow` 會使用既有 Designer 分頁，成功後自動切換版面；Template、Overlay 及 Workflow 依專案類型開啟。重開同一檔案會聚焦現有分頁。安裝程式補上可選檔案關聯，不覆蓋原有 Windows 預設。[行為與部署限制](docs/PROJECT_FILE_OPENING.md)。

## 開發更新：PostScript 生產進度

- Production 頁頂部固定顯示目前階段、已用時間、頁數進度及 Cancel job；Template Designer 與 PDF Overlay 共用，不受選單提示或結果區捲動遮蓋。
- PDF → PS 轉換、選紙指令、PS 回讀驗證分開顯示。Ghostscript 有回報頁碼才顯示數值進度；未有頁碼時顯示活動指示及定時心跳，不把未知進度顯示成 0%。
- 長時間沒有新頁碼會提示「等待頁數回報」，只表示程序尚未退出，不保證實際有前進或提供完成時間估算。取消仍等待安全清理。
- 生產報告記錄 PS 轉換與驗證耗時；沒有降低解析度、跳過驗證、改動選紙指令或繞過原子發布。此修正包含於 v3.0.8 Windows 更新包，升級重開後生效。

- 開發修補：PS 轉換前使用臨時副本無損去重，並限制選紙階段的取消檔讀取頻率；保留解析度及完整驗證。[原因、速度與畫質驗證](docs/POSTSCRIPT_OUTPUT_PERFORMANCE.md)。新工作重開程式後生效。

## v3.0.6：文件完整性與生產安全

- 回復／Undo 的記憶體文件仍可 Save／Save As；重複插頁及比例複製共用交易，失敗完整回復。
- 正式生成必須通過本次工作階段的 Production Review；舊 approved 標記不代表批准。重啟、來源／設定改動及重試未完成項目須重新覆核。
- 拒絕不安全的 job ID 和輸出目錄跳轉，發布前再次核對目的地。
- 每個生產工作保留 journal 及全產物校驗紀錄。已完成成果驗證後略過；失敗或中斷不自動換 retry 目錄、不覆寫原成果。
- Visual Workflow → Production → **Recover previous run…** 核對原 batch 資料夾，保留完成成果，未完成項目重新 Check & Review。
- PDF 分頁右鍵可選另一份已開文件做 Split View，或移至獨立視窗；編輯／Undo 狀態保留。Overlay 可分開選擇 Template／Target 紙張尺寸。
- 主工具列恢復展開／收窄品牌樣式；六類入口、Compare 和 PDF Production Tools 使用不同彩色圖示，左側色彩與頂部一致。
- 自訂 headless 生產呼叫須傳入有效 `ProductionAuthorization`；範例及限制見 [P0 維護說明](docs/P0_RELIABILITY.md)。專案格式與更新公鑰不變。

## 啟動體驗更新

- 啟動先在背景讀取保存登入：有效批准由 Splash 直接進入主視窗，不再閃出登入畫面；需要登入時先關閉 Splash 再顯示登入。
- 首次登入成功後，登入畫面顯示 Opening workspace，再交接主視窗；不重開 Splash。有效批准仍支援離線使用，網絡覆核在背景執行。
- Windows／macOS 共用畫面交接流程；Managed 更新在登入或主視窗真正顯示後確認啟動成功。

## v3.0.4 登入與雙平台更新

- 首次登入需連線核對已批准帳戶；離線批准分別保存於 Windows Credential Manager／macOS Keychain。帳戶入口位於 Settings／More commands，不佔用主工具列；啟動 Splash 自動顯示版本。
- 現有 v3.0.3 Windows Managed 版可透過原有更新入口升級到登入版。舊 Launcher 保留 schema-1 格式，新版程式額外驗證已簽署的登入版／帳戶項目；後續更新亦保留相容附件。
- 新 Windows 登入版及 Mac Managed 登入版使用各平台專用簽章更新。Mac 第一次使用請安裝 Managed DMG；舊 standalone 版本須先手動更換為 Managed 版。
- 更新仍由使用者確認：檢查、下載驗證、保存，再更新並重啟。取消保存不重啟；等待登入不觸發回退；真正啟動失敗可恢復上個版本及設定。
- 兩平台由同一 commit 打包。先補齊同一 Draft Release 的安裝包、更新包、manifest、簽章及校驗碼，核對完成再公開；CI 不持有更新私鑰。

## GitHub 發布操作

每次發布必須跟隨 [GitHub 發布標準流程](docs/UNIFIED_RELEASE.md)：凍結來源 →
雙平台驗收／打包 → 候選核對 → 受控簽署 → GitHub 草稿 → 實機驗收 → 公開及下載／更新入口核對。
同一候選不重複本機完整回歸，失敗從該階段續做；公開附件不覆蓋。
各版本以 [驗收記錄模板](docs/RELEASE_VALIDATION_TEMPLATE.md) 保存結果、來源及耗時。
流程文件不代表已啟動或完成新版本發布。

已有 Mac v3.0.3 登入测试版的升級步骤及验收清单见 [Mac 候選版實測](docs/MAC_UPDATE_ACCEPTANCE.zh-HK.md)。

## macOS 對齊開發

Apple Silicon 對齊及登入工作已整合；目前發布狀態以 GitHub Releases 為準，macOS 仍為 Apple Silicon 登入測試版。
專用 Mac CI 建置原生 qpdf、libzbar、Ghostscript 及離線 veraPDF／JRE，再檢查
Designer、Workflow、Production Review、Barcode 與 PDF／PS 生產功能。
Mac 分支新增 Managed DMG、自動更新及私人帳戶登入：與 Windows 共用登入批准、離線使用、撤銷覆核及簽章更新／回退核心。
私人版使用 macOS Keychain，更新按平台及私人／公開渠道隔離。原生 Mac 安裝包驗收仍需通過 CI；OCR、Intel 及正式 Developer ID 簽署／公證另待後續。
下載 Mac CI artifact 不代表已完成實機或打印機驗收。詳見 [macOS 開發與部署紀錄](docs/MACOS_PARITY.md)。

## 最新開發更新：PDF Workspace 工具導航

- 左側重整為 **Search & Inspect、Pages & Documents、Annotate & Edit、Convert、Production & Data、Security** 六類；保留所有原有工具及命令。
- **Favourites → Edit** 可加入、移除及排序最多八個常用工具，重啟後保留。預設為 Search document、Deep search、Merge PDFs、Extract pages、PDF Production Tools。
- 收窄後顯示常用圖示及分類入口；點分類開啟完整名稱清單，搜尋圖示可直接搜尋全部工具。清單及短視窗圖示列可捲動，按 Esc 關閉清單。
- 搜尋支援名稱、用途、分類、舊分類別名及已自訂快捷鍵；方向鍵選擇、Enter 執行。無法使用的工具保留原因提示，長名稱提供完整 tooltip。
- 移除重複品牌與固定工具數量 footer，保留畫布空間。視窗因文件詳情暫時收窄工具列後，放大會恢復原展開選擇；使用者自行收窄則保持收窄。

已納入 v3.0.5，不改 PDF 或 Designer 專案格式。詳見 [工具導航操作說明](docs/PDF_TOOL_NAVIGATION.md)。

## 最新開發更新：PDF Production Tools

PDF Workspace 左側 **Production & Data → PDF Production Tools** 統一開啟字體檢查、平面化及修復工具分頁。這些變更已納入 v3.0.5，發布限制及未驗收項目見 GitHub Release。

- **Overview**：主動按 Analyze，背景檢查 PDF 結構、標註／表單及字體；各類問題分開顯示，不把未檢查項目當作正常。分析不批准或生成文件。
- **Fonts**：查看字體及涉及頁面，雙擊返回原來源頁。Safe Embed 收起原裝字體、授權及可信參考 PDF 設定；仍只修復已驗證的 TrueType／WinAnsi 個案，不默默替換字體。批次先分析，再進入個別 PDF 設定。
- **Flatten**：選標註／AcroForm及頁面範圍。Rasterise 屬進階設定，預設關閉；必須確認文字及向量流失。
- **Repair / Normalise**：預設 Safe Repair；Production Normalise 的刪除、平面化與 CropBox 修改由使用者明確選取。Maximum Compatibility 需另行確認光柵化損失。
- **Results**：保留分析及處理歷史、逐檔結果、實際輸出及報告。可開啟成品／報告資料夾，匯出 JSON／CSV；舊結果標明來源或設定已過期。
- **一次一類處理**：Generate new copy 只作用於目前處理分區。來源、輸出資料夾及進度共用；成果通過原有驗證才原子發布，原檔及 PDF Undo 不被替換。
- **Editor 交接**：目前文件使用包含未保存修改的快照。同一來源重開工具會聚焦原分頁；修改／關閉來源後須 Refresh source 或重新選檔。切回 PDF／Designer 不取消工作、不丟設定；關閉執行中分頁需確認取消，等安全清理完成才釋放暫存。
- **操作**：工具分頁的 Ctrl+O 選來源，Ctrl+W 關閉工具，Ctrl+Tab／Ctrl+Shift+Tab 切換 PDF Workspace 分頁；保存／Undo 不作用於背景 PDF。舊 Flatten、Repair、Font Preflight 命令仍可直達對應分區，Workflow 原設定視窗保留。

不改 `.pdcx`／`.pdflow` 或條碼格式；v3.0.5 已完成雙平台原生回歸、打包與公開更新資料核對；人工實測缺項如實保留。詳見 [操作與整合說明](docs/PDF_PRODUCTION_TOOLS.md)。

## 最新開發更新：生產覆核

另有独立的 **Windows／macOS private account 測試分支**：首次登入須在線取得帳戶批准，
其後使用 Windows Credential Manager 保存的批准可離線啟動；背景核對不傳送 PDF 或客戶資料。
v3.0.4 新安裝及 Windows Managed 更新目標均為登入版；v3.0.3 舊安裝保持原有行為直到使用者選擇升級。
帳戶配置、停權／登出行為及驗收限制見 [Private account 開發及驗收](docs/PRIVATE_AUTH.md)。
私人測試版登入畫面沿用程式圖示及深淺色主題；帳戶入口位於 More commands／Settings
選單，顯示登入帳戶，提供核對及登出操作，不佔用主工具列。

GitHub 最新公開版本為 **3.0.5**；驗收結果及尚欠的人工實測項目見 Release 與驗收紀錄。

- **Template Designer／PDF Overlay**：按 Generate PDF 或 **Review Production…**，先選輸出資料夾並進入 **Production Review**。背景檢查完整資料後，才可 **Confirm production**；覆核及預覽不生成正式 PDF／PS／JDF。
- **Visual Workflow**：保留原有資料／分封及逐工作批准；Run Ready Jobs／Run approved branches 會再進入共用生產覆核，逐一選擇工作核對。
- **Summary**：輸入、保留及排除數量、輸出頁數、實體紙張、補白背面、Simplex／Duplex、紙種需求、PDF／PS／JDF backend、輸出名稱及分檔計畫。
- **Mailpieces／Paper sheets**：每頁 50 筆，可搜尋、跳至封號或輸出頁；選一張紙即可查看正反面。Workflow 篩選／排序後仍保留來源記錄及 PDF 頁面定位。
- **Barcode values／Issues**：顯示實際 payload、I25 各段及 Generic segments、位置與尺寸。錯誤定位到封／記錄、頁面、欄位或物件，可返回既有設定；字體自動替代提供檢查 CSV。
- **安全確認**：錯誤、取消、未完成或已過期的覆核不能確認；警告須勾選已覆核。修改設定或來源後須 Check again，生成前再核對來源雜湊及工作設定。預覽與正式生產沿用同一 Job ID、時間及輸出命名。
- **版面**：窄視窗切換 Mailpieces／Details；Barcode values 獨立成頁，保留紙面預覽空間。切回設計後仍可返回 Production Review。

詳見 [生產覆核操作、架構及驗收](docs/PRODUCTION_REVIEW.md)。畫面及預覽不代表打印機／入信機已通過實機驗證；成品條碼解碼及 reconciliation 仍由正式生成流程執行。本輪只做相關測試，完整回歸與 Windows 打包留待統一驗收。

## V3.0.2 功能基礎

- **Conditional Mail Merge**：按清單處理多個資料檔，條件分流到不同模板；整批流水號、例外覆核、逐分支批准及來源記錄對照。
- **Template Designer**：跨頁同位置／同頁底距離複製欄位及 Paste in place；修正文字框太小時畫布空白問題。
- **PDF 間尺**：精準端點、上方／左側紙面尺、可拖拉參考線、精確位置設定及磁吸。
- **雙面選紙**：允許多頁模板重用紙種，按實體正反面檢查選紙設定。
- **Inserter I25 — 18 digits**：Group／Sheet 預設由 `00` 起、實體紙序、EOG／校驗碼自動計算、六個插頁條件及成品解碼 CSV。

詳見 [v3.0.2 發佈說明](docs/RELEASE_NOTES_3.0.2.md) 及 [驗收記錄](docs/RELEASE_VALIDATION_3.0.2.md)。

## V3.0.3 更新：PDF 生產整理與共用變數

本版新增 PDF 生產整理工具、共用變數及以下修正。詳見 [v3.0.3 發佈說明](docs/RELEASE_NOTES_3.0.3.md) 與 [驗收記錄](docs/RELEASE_VALIDATION_3.0.3.md)。

- **Splash 自動版本號**：啟動畫面由 `core.resources.APP_VERSION` 繪製版本文字；日後更新程式版本毋須再修改 `Splash.png`。支援 Windows 顯示縮放及圖片載入失敗時的備用畫面。
- **Generic Barcode 表格編輯**：雙擊 Name、Length 或 Source 可直接修改；位置及預覽自動更新。選取一段後按 **Edit selected segment…** 可跳至詳細設定，指定資料欄位、固定值及流水號。
- **每頁流水號雙面修正（H5）**：Duplex 開啟而 Print Media 關閉時，仍按實際輸出 PDF 頁數計算，包含補白背面；補白頁佔號但不印流水號。三頁模板從 1 開始時，前兩筆為 `1、2、3、空白` 及 `5、6、7、空白`。預覽、正式生成及 Job log 使用相同計算；每筆流水號及 I25 實體紙序語義不變。受此問題影響的舊成品需重新生成，既有輸出檔不會自動修正。
- **Add Image／Signature Image 位置與尺寸**：新加入的圖片會自動選取並轉回 Browse，可拖動位置、拖四角縮放，右側 Manage 可輸入 X／Y／Width／Height（mm）。預設保留比例，Shift 可自由縮放；支援刪除及 Undo／Redo，保存 PDF 後重開仍可編輯。Apply 固定於設定面板底部，鍵盤移到設定欄會自動捲動至完整顯示；點頁面空白處取消選取。未修改的尺寸保留原始精度，避免顯示四捨五入造成超出頁面。圖片保持一般 PDF 頁面內容；Signature Image 是簽名圖片，不是數碼簽署。舊版插入或外部 PDF 的未標記圖片不會自動變成可編輯物件。
- **Keyboard Shortcuts Review**：Windows 各工作區 Redo 支援 `Ctrl+Y`／`Ctrl+Shift+Z`；Designer 專案分頁可用 `Ctrl+Tab`／`Ctrl+Shift+Tab` 切換。文字欄位保留編輯快捷鍵，Save 及命令面板仍可使用；修正自訂全域鍵、連續按鍵前綴及跨模式衝突，主工具列提示與 Help → Keyboard Shortcuts 同步顯示實際綁定。詳見 [快捷鍵檢查及使用說明](docs/KEYBOARD_SHORTCUT_REVIEW.md)。

- **Tools → Flatten PDF**：亦可從 PDF Workspace 左側 **Production & Data → PDF Production Tools → Flatten** 開啟。先 Analyse，再按選定頁面把可見標註／AcroForm 外觀轉為頁面內容；保留搜尋文字、頁面尺寸與方向。只能產生新副本，現有編輯內容與 Undo 不會被取代。
- **Tools → PDF Repair / Production Normalise**：亦可從左側 **Production & Data → PDF Production Tools → Repair / Normalise** 開啟；未開文件時可選擇來源 PDF。Safe Repair 重寫結構；Normalise 可明確選擇移除 JavaScript、附件、metadata、平面化及裁切異常 CropBox。Maximum Compatibility／Rasterise 是獨立、需確認的影像重建選項。
- 兩工具共用背景處理、取消、驗證、新工作資料夾及 CSV／JSON 紀錄；可選現有 Production Preflight 前後比較。**Choose PDFs for batch processing…** 逐檔處理，保留成功結果及失敗紀錄。
- **Visual Workflow** 新增 Flatten PDF、Repair / Normalise PDF 節點，放在 Input／Merge 之後、Extract 之前。Check to this step 的 PDF 只留在暫存工作區；正式輸出仍須 Review。需覆核的修復結果請先在 PDF Workspace 檢查。
- **共用輸出命名**：Template Designer、Mail Merge batch、PDF Workflow 及新工具可用 `{{input.stem}}_{{job.id}}.pdf`、`{{system.date}}`、`{{workflow.sequence|pad:6}}` 等。預覽會指出無效／缺失值；Windows 檔名清理只影響輸出名，不改來源資料。
- 新 PDF Workflow 使用格式 **v6**，因舊版不認識 PDF 整理節點；v1–v5 繼續讀取，v5 條件分支流程不變。舊流程升級會保存新副本；含新節點的 v6 檔案不能由 v3.0.2 舊安裝版開啟。模板／Overlay／Barcode 格式不變。

**範圍**：不保證修復所有 PDF；XFA、缺失或不支援的外觀會阻止相應操作。Hidden／Invisible／NoView 物件會保留並在分析及報告列明，可能仍具互動性。非光柵化透明度平面化未提供；透明度／Actions 未能全面檢查時會標示 Not checked。數碼簽署副本須確認失去原簽署有效性；加密來源不得靜默解密輸出。Rasterise 不會自動 OCR，會失去原有搜尋文字、向量及互動內容。

Designer 文字仍沿用 `{{Field_Name}}` 保存語法，已共用解析／取值服務；新增 namespace／transform 首先用於輸出命名，尚未擴展至模板文字、Barcode、資料夾或自訂報告欄位。
詳見 [開發實作與驗收範圍](docs/PDF_PRODUCTION_TOOLS_DEVELOPMENT.md)。

今日功能、程式完整性及版面鞏固的修正與針對性測試，見 [2026-10-08 開發鞏固紀錄](docs/DEVELOPMENT_CONSOLIDATION_2026-10-08.md)。

搜尋連續提交時會先取消並等待舊任務完成，只執行最後一次要求；舊進度與結果不再更新介面。PDF 套印載入較小專案、切換分封及 Undo／Redo 時，先調整封號及頁碼範圍；無效計劃顯示錯誤並停止預覽及生成。

昨日 PDF 生產工具、變數、條碼及間尺更新的進一步覆核，見 [2026-10-07 更新鞏固紀錄](docs/DEVELOPMENT_CONSOLIDATION_2026-10-07.md)。Flatten／Repair 批次支援共同頁碼範圍、逐檔錯誤及完成數量摘要；純警告確認保留分析，修改處理設定或密碼仍需重新分析。輸出命名預覽會說明非法字元清理，內部工作 PDF 與成品分開存放。

## V3.0.0 功能基礎及目前操作指南

| 工作區 | 能力 |
| --- | --- |
| PDF Workspace | 保留閱覽、編輯、標註、Organizer、Preflight、OCR、搜尋、列印及間尺；Merge PDFs 使用獨立分頁，可調整來源、選頁與預覽。 |
| Template Designer（Document Designer 模式內） | 多頁 PDF 背景或空白模板、CSV/TXT/Excel 資料、Merge Fields、流水號、Code 128／QR／I25、條件規則、批次文字與幾何設定、間尺與磁吸對齊。 |
| PDF 套印 | 固定或覆核後的可變頁數分封；加入序號、文字及入信 Barcode，保留來源頁對照及 QC 紀錄。 |
| Visual Workflow | 可視節點設定 Visual Extraction Region、資料映射／處理、不同信件模板、預覽覆核、生成、選紙及分檔；批次工作各自記錄狀態與結果。 |
| 生產輸出 | PDF、PDF + Canon offline JDF 或 **PDF + PostScript**；以 Stock 指定各頁用紙，Printer Profile 保存各環境的 MediaType／MediaPosition 對應。 |

### 快速開始

1. 在主工具列切換 **PDF Workspace｜Document Designer**。切換保留當次工作、未保存修改與背景任務。
   **Document Designer** 是模式名稱；內含 **Template Designer**（模板設計）、**PDF Overlay**（現有 PDF 套印）及 **Visual Workflow**（生產流程）。
2. 已加工的 PDF 可用 **Send to Designer** 建立一般多頁 Mail Merge 專案或 PDF Overlay 專案。
   多頁 Mail Merge 的共用頁腳：選取一組欄位，用 **Edit／右鍵 → Repeat on template pages…** 一次複製到指定頁，保留座標、尺寸及設定；可選相同頁底距離。**Ctrl+Shift+V（Paste in place）** 跨頁貼上保留原位。副本獨立，整次複製可一次 Undo；放不落目標頁時會提示並阻止。
3. 一般模板：匯入資料 → 放置 Fields／Sequences／Barcode → 逐筆預覽 → 保存 `.pdcx` → Generate Production PDF。
4. 已完成 PDF：Auto Detect Mailpieces → 查看規律與例外 → 接受邊界 → 加入套印物件 → 生成及核對。
5. 選紙輸出：一般 Designer 的 **Page → Print Media / Stocks…**；Overlay 的 **Production → Print Media / Stocks…**；Workflow 則配置 **Media Assignment** 節點。

### 入信機 I25：18 位 preset

在 Template Designer／PDF Overlay 選取條碼物件，於右側 **Barcode → Preset** 選
**Inserter I25 — 18 digits**，再按 **Configure…**。Visual Workflow 重用所選模板或套印專案嘅 preset。

- **Sequence**：Group＝信封流水號，第一封 `00`、第二封 `01`，同封所有紙張一致，`99 → 00`。Sheet＝整個生產 job 的實體紙張流水號，第一張 `00`、逐張遞增，跨封不重設，`99 → 00`；雙面正反面共用紙序。完整封號及整批紙號另存於報告。
- **Inserts**：六個插頁各可選不插入、固定插入或宣告式條件；兩組編碼各以 1／2／4 相加。VS1／VS2 出信 BIN 分流保持 Off。
- **Customer info**：預設九個零，或選擇恰好九位 ASCII 數字欄位；保留前導零，不截短或補數字。
- **Printing / Placement**：Production 頁及生成前覆核畫面可直接選 Simplex／Duplex，並顯示輸出頁數、實體紙張及所需條碼數；已有 Media 時沿用其設定。兩頁 Duplex 模板只需第一頁正面條碼；Simplex 的每頁均為獨立紙張，需要各自正面條碼。每張紙正面一個控制條碼，雙面奇數頁補空白背面且不印條碼。模板可一次套用至所需正面頁、同一座標，列出目標與更新數量並支援一次 Undo。
- **Preview**：分段顯示 18 位數字與條碼圖。第 7 位自動 EOG、第 8 位固定零、第 18 位按前 17 位乘 `31313131313131313` 的 modulo-10 補數自動計算；不額外加校驗碼。
- 生產前逐封檢查資料、尺寸與正面條碼數量，超過 99 張紙或資料錯誤會阻止生成。生產後解碼成品並輸出 `barcodes.csv`，包含完整封號、封內紙號（Sheet）、整批實體紙號（Job sheet）、輸出頁、由 00 起嘅整批循環條碼紙序（Sheet sequence）、插頁碼、EOG、校驗碼及核對結果。

依校驗公式，首封第一張非結尾、無插頁、客戶資訊全零為 `000000000000000000`；第二張結尾為 `000100100000000006`。
每個獨立 Production Job 重新由 `00` 開始，包含 Workflow 各獨立 job。舊 I25 專案生成前會提示 **Update I25 sequences**；確認才將 Group start 改為 `00`、Sheet 改成跨封計數，並重設機器驗證為 pending。可用一次 Undo 還原，Generic profile 不受影響。Production 的 **Apply barcode to required fronts…** 可預覽後同位置套用至所需正面。設定仍需配合實際入信機尺寸、方向與讀取位置驗證。

### Generic Barcode：自訂長度及資料來源（開發更新）

Template Designer／PDF Overlay 選取 Barcode → **Configure… → Generic — custom barcode layout**。
Visual Workflow 使用同一模板／套印設定，並在檢查及正式生成時核對。

1. 設定 **Total length**，加入及排序各個 Segment。每段自行定義長度；表格顯示起止位置、來源及編碼預覽，長度總和必須等於 Total。
2. **Source** 可選固定文字、匯入／映射資料欄（CSV/TXT/Excel）、系統值，或 Running sequence。系統的 EnvelopeSeq 與資料中同名欄位分開；PDF 擷取值由 Workflow 的資料欄傳入。
3. **Numeric** 只接受非負 ASCII 數字，按設定長度補零；已有零 padding 會先正規化，例如 `000001` 配兩位輸出 `01`。**Text** 完整保留內容及前導零，必須恰好符合長度，不裁切、不補字、不移除空白。I25 最終仍要求偶數位 ASCII 數字；Code 128 要求可列印 ASCII，Unicode 可用 QR。
4. **Running sequence** 可選模板已有的流水號，或建立僅用於條碼的流水號，設定 Start（預設 0）、Increment（預設 1）及每筆／封、整份輸出頁或每封實體紙序範圍。双面正反面共用紙序。
5. 長度溢位預設停止；只有 Numeric 流水號可明確選 **Cycle**，例如兩位 `98 → 99 → 00`。資料欄永不循環或截短。`barcode-cycles.csv` 記錄每次循環的完整原值、編碼值、封號、輸出頁、物件與來源列；以工作紀錄／Workflow 來源對照追查原始資料。

預覽只核對目前與可用樣本；未載入資料時可先保存結構有效的設定，但不能代替生產驗證。生成前在背景檢查全量可見條碼的值、格式和尺寸；完成後解碼最終 PDF，`barcodes.csv` 記錄 payload、頁面及核對結果，數量或內容不符不發布 PDF。可取消，失敗保留診斷報告。

舊 Generic profile 保留原有 payload；按 **Convert to fixed-length layout…** 才轉換。不明長度及 Total 必須自行確認，不會猜測或自動變更舊結果。新固定 layout 使用 profile v3；模板保存為 v12、套印 v8，保留舊檔讀取；18 位 Inserter preset 的編碼不變。此開發更新未變更公開版本號或發布安裝包。

詳細架構與針對性驗收見 [Generic Barcode Layout 說明](docs/GENERIC_BARCODE_LAYOUT.md)。

### V3.0.1 更新：Visual Workflow 節點核對

選取節點後，用右側 **Settings｜Input｜Output｜Issues** 核對設定與資料。
**Check to this step** 處理完整輸入並保存暫存結果；Mail Merge 須明確選擇一個 batch job。
Input／Output 每頁 50 筆，Enter 搜尋、來源身分及修改前後對照；**Inspect field…** 可查看其他欄位與長內容。
Compose／Output 的試跑只檢查及提供單筆預覽，不發布生產檔案或批准工作。

任務進行中可選取節點、平移、縮放及查看已完成結果。窄窗可用底部 **Split view／Steps／Canvas／Details** 切換面板。
來源或上游設定改變後須重新檢查。正式生產仍由既有 Review／Run 流程執行。
詳見 [實作說明](docs/VISUAL_WORKFLOW_INSPECTION.md) 及 [v3.0.1 發佈說明](docs/RELEASE_NOTES_3.0.1.md)。本次亦更新程式內 **Help → README**，補齊 Designer、Workflow、分封及選紙操作入口。

### V3.0.2：Conditional Mail Merge

在 Document Designer 的 **Create Visual Workflow → Conditional Mail Merge**，或首頁 **For each file → Route by template** 開啟。

- **For each Data File**：加入多個 CSV/TXT/Excel 檔案，或擷取資料夾的一次性清單；按清單次序使用相同資料整理流程。
- **Batch Sequence**：跨整批資料編號。排序／篩選先於編號；例外記錄保留號碼，正常記錄不重新補號。模板用 `{{WorkflowSeq}}` 引用預設序號欄位。
- **Route by Condition**：以 All／Any 條件分到不同信件模板；只接受唯一匹配。無匹配且沒有明確 fallback、重複匹配或無效資料，進入 Exceptions。
- 每個資料檔 × 模板分支有獨立核對、批准、PDF／選紙輸出及結果。Collect Results 整合紀錄與報告，不合併 PDF。
- **Check to step** 與 **Check & Preview** 不發布生產檔案；Input／Output／Issues 每頁 50 筆，保留來源記錄及序號。先覆核並批准，再 **Run approved**。
- 部分生產須確認已覆核例外／被阻擋項目。生成記錄對照 CSV、例外 CSV、批次摘要及 JSON；已完成且未改動的有效輸出在重新檢查時保留。

這是有界的資料檔迭代及單層條件分支，不支援自由回接、巢狀迴圈或 PDF 分封分支。原有 v1–v4 工作流保持可讀；新功能使用 v5 `.pdflow`。詳細操作及驗證見 [分支工作流說明](docs/VISUAL_WORKFLOW_BRANCHING.md)。

### PostScript 與 Printer Profile

在 **Printer profile** 選擇 `PDF + PostScript (no separate job ticket)`，配置每個 Stock 的 **MediaType／Colour** 或 **MediaPosition**，保存環境 profile。先用 **Export paper-selection test PS…** 列印少量測試紙，再正式生成。

**Profile library…** 可按設備篩選本機設定、預覽完整選紙規則或單獨 printer 對應表，並在背景匯入 JSON／資料夾。取消載入保留目前草稿；設備 profile 仍需實機選紙驗證。詳見 [使用指引](docs/POSTSCRIPT_USER_GUIDE.md#profile-library)。

PS 生產覆核會先檢查 Ghostscript；缺少元件時不能批准生成，可在 Settings 指定執行檔。失敗摘要區分「要求的輸出」與「已發布成果」，不會把 PS 誤顯示成 JDF。

PS 模式保留核對 PDF，另產生 PS、逐頁選紙 CSV、機器可讀報告及 Job log；分檔後每個套件有自己的 PS。程式會解譯 PS 核對頁數及尺寸，失敗／取消不發布半成品。

實際紙匣編號、紙張屬性及 DFE 佇列覆蓋行為需要實機確認；通用 profile 不包含未驗證的機型 preset。PS 透明效果可能平面化，提供 300／600／1200 dpi 設定。詳見 [PS / Profile 操作指南](docs/POSTSCRIPT_USER_GUIDE.md)。

### 生產核對與邊界

- 生成在背景執行，提供取消、輸入／處理／成功／失敗筆數、頁數、輸出檔案及 reconciliation。
- Windows 字體供模板選用；缺字可逐字修復或自動使用可用字體，保留主要字體並記錄替代頁數／字元。
- 自動分封依文字層、位置、頁碼及識別資料；證據不足時要求覆核，不宣稱能替任何 PDF 自動證明信件完整。
- 入信機的 barcode value／讀取位置，以及打印機選紙仍須按實際設備規格配置。軟件驗證不代表實機已驗收。

詳見 [v3.0.0 發佈說明](docs/RELEASE_NOTES_3.0.0.md) 及 [正式驗收記錄](docs/RELEASE_VALIDATION_3.0.0.md)。以下 V2 章節保留作歷史更新記錄。

## 開發中：Deep Search 暫停及介面回應

- 搜尋期間可按 **Pause**，保留目前搜尋及結果；**Resume** 接續處理，不重新掃描。
- 暫停於安全檢查點生效；正在執行的文字抽取／條碼解碼須先完成。Cancel 保留已完成文件的結果。
- 結果儲存、計數、排序及預覽查詢移到背景；Matches 按可見範圍載入，進度通知合併。
- 關閉搜尋視窗等待背景工作安全結束才清理暫存。暫停不提供重啟後續跑；未提升公開版本或發布。

## V2.5.16 Deep Search 與間尺增強

- Deep Search 逐次記錄關鍵字命中，可依檔案、關鍵字及來源篩選，並開啟 PDF 對應頁面。
- 重新設計可列印的 HTML 搜尋報告；CSV 每次命中各佔一列，匯出可選全部或目前篩選結果。
- 間尺支援逐頁比例校準、編輯已儲存量度線端點，並在重新校準後更新相關標籤。

詳見 [v2.5.16 版本說明](docs/RELEASE_NOTES_2.5.16.md)。

## V2.5.15 PDF 間尺

- 在已開啟的 PDF 頁面點選兩點，量度文件定義的紙面直線距離。預設以 mm 顯示，也可切換 cm；縮放和旋轉不改變結果。
- 同頁可保留多條暫時量度線，逐條刪除或清除；可把選中的線與數值儲存為 PDF 標註。
- 量度線端點使用垂直於量度線的短刻線，保留較大的拖動範圍；可按住拖拉、放手完成，或點選兩點。端點拖動保留捉取偏移，按住 Shift 保持畫面上的水平／垂直。開啟量度工具時自動顯示上方及左側紙面輔助尺，跟隨縮放、捲動及 mm／cm 單位，並標示游標位置與參照頁。退出工具後隱藏，輔助尺不會寫入 PDF。
- 輔助尺以目前顯示方向的頁面左上角為零，顯示紙面尺寸；校準後的實際距離另在量度線上顯示。
- 可由上方尺拖出水平參考線、左側尺拖出垂直參考線；Alt＋拖拉移動已有參考線，拉到頁面外刪除，Esc 取消。右擊參考線可設定精確位置或刪除；點左上角頁碼／單位區，或右擊輔助尺，可顯示／隱藏參考線、清除本頁及開關磁吸。
- 量度起點、終點及端點拖動可磁吸至參考線與頁邊，吸附距離固定為 8 個畫面像素；Alt 暫停磁吸，Shift 保持水平／垂直。參考線跟隨縮放及旋轉，只保留於本次文件工作區；重新載入文件會清除，不會寫入 PDF，亦不影響 PDF 的 Undo／Redo。
- 量度採用 PDF 紙面尺寸，不推算圖則或地圖的比例尺長度。

詳見 [v2.5.15 版本說明](docs/RELEASE_NOTES_2.5.15.md)。

## V2.5.14 Viewer and form improvements

- Fill AcroForm fields directly on the PDF page with a right-side field list, staged preview, Apply and one-step Undo.
- Keep form drafts when changing tools or tabs, with prompts on save and close.
- Improve viewer layout, search result page actions, and page extraction/deletion workflows.
- Provide a managed Inno Setup installer for first deployment alongside signed update and Managed Portable packages.

See [release notes](docs/RELEASE_NOTES_2.5.14.md).

## V2.5.10 啟動與大型文件效能

- Welcome 重新設計；最近檔案使用快取，網路路徑在背景檢查。
- 開檔背景處理、虛擬化頁面與縮圖、按需載入全文分析。
- 修正長文件拖動縮圖捲軸後的頁碼位置偏差與空白預覽。
- 超過 1,000 頁的 Advanced Page Organizer 使用虛擬列表、背景準備、進度與安全取消。
- 加入 PERF 效能紀錄及大型文件回歸測試。

詳見 [版本說明](docs/RELEASE_NOTES_2.5.10.md) 與 [效能報告](docs/STARTUP_AND_OPEN_PERFORMANCE.md)。

## V2.5.9 閱覽與縮圖修正

- 移除文件分頁列上方額外白線。
- 大量頁面的縮圖介面按需建立，快速捲動優先載入可見頁並自動補齊。
- Continuous / Facing 持續捲動時定時刷新，不再等停止捲動。
- Facing 從第 1、2 頁開始並排；單數末頁獨立顯示。

## V2.5.8 表單、比較與快捷鍵

- **Annotate & Edit → Fill PDF form**：填寫既有 AcroForm、預覽常見公式計算、套用後一次 Undo；支援圖片及手寫簽名外觀。
- **Search & Inspect → Compare PDFs**：並排查看文字／視覺差異、插刪頁、手動配對，以及背景運算與取消。
- **Preferences → Keyboard shortcuts**：自訂命令按鍵及作用範圍，檢查重複與多段快捷鍵前綴衝突。

簽名外觀不構成數位簽章；XFA 及未支援的腳本不會執行。詳見 [操作與實作說明](docs/IMPLEMENTATION_STAGES.md)。

## V2.5.7 navigation fixes

Page thumbnails, viewer navigation and page counts stay synchronized; fitting PDF pages are centered. See [fix details](docs/PAGE_NAVIGATION_FIX.md).

## V2.5.6 Advanced Page Organizer

智慧選頁、Reverse、Interleave、空白頁、批次裁切及 Extract／Split，整合暫存預覽與 Undo／Redo。修正旋轉內容、縮圖比例、空白頁崩潰及匯入圖層顯示問題。

詳見 [版本說明](docs/RELEASE_NOTES_2.5.6.md) 及 [Organizer 操作指南](docs/ADVANCED_ORGANIZER.md)。

## Portable updates

Windows managed portable builds now support **Help → Check for Updates**:
signed GitHub ZIP downloads, a fixed launcher, isolated versions, and automatic
startup rollback. First deployment can use the Inno Setup installer or extract
the Managed Portable ZIP; both launch through Launcher.exe.
See [更新與發佈指南](docs/PORTABLE_UPDATES.md).

Download the [V3.0.3 release](https://github.com/andy846/PDFDocuEdit_Pro/releases/tag/v3.0.3). New users can install the Setup EXE or extract the Managed Portable ZIP. Both use Launcher.exe for managed updates.
Existing legacy Setup installations need a one-time transition to the managed installer or portable package.

## V2.5.4 stability update

- Atomic rollback for page plans and page insertion; insertion preserves caller order and duplicates.
- Shared OCR language normalization and veraPDF discovery, including `VeraPDF/` and `verapdf/`.
- Runtime/build contract: Python 3.12.x. OCR is not bundled in the macOS build.
- Single and batch printing now prepare/rasterize pages in cancellable workers, with live progress. One page image is in flight at a time; printer interaction stays on the GUI thread. Cancel stops at the next safe checkpoint.
- Safe association unregister, settings null fallback, and public `PDFViewer.apply_theme()`.
- CI runs affected tests and basic smoke checks on ordinary branch pushes. PRs and merges run the Windows automated suite; UI interaction and Linux/macOS core jobs run when relevant files change, and version tags run every test group. Pillow is pinned to 11.3.0.

The Windows x64 release target is V3.0.3. Setup and Managed Portable downloads include SHA-256 files.

See the historical [repair report](docs/archive/reviews/PROJECT_REVIEW_REPORT.md) and [release notes](docs/RELEASE_NOTES_2.5.4.md) for coverage and remaining limitations. Project files and local archive conventions are documented in [Project Folder 整理與封存](docs/PROJECT_HOUSEKEEPING.md).

## Background printing follow-up (2026-09-07)

The next development step is complete on this source tree: background preparation/rendering, cooperative Cancel, one job per batch file, and automatic UI/resource restoration. Application editing controls are suspended while printing. Closing the batch dialog requests cancellation and hides it safely. The initial snapshot of an unsaved live document and native printer calls can still briefly block; pages already accepted by the driver may not be retractable.

See [background printing report](docs/BACKGROUND_PRINTING_REPORT.md). The background-printing report records its development checkpoint; the current release also includes the subsequent transaction and history improvements.

## 主要功能

### PDF 閱覽與導覽

- 單頁、連續頁、雙頁與封面雙頁版面
- 可延遲載入的頁面縮圖、快速跳頁、縮放及頁面尺寸（mm）顯示
- 水平或垂直 Split View，可同步頁碼與縮放比例
- Browse、Hand、Select Text 及 Magnifier 四種 Canvas 模式，可直接從主工具列切換
- 書籤、目錄、文件資訊及快捷鍵指南

### Document Inspector、Preflight 與 Smart Detection

- 每個文件 session 提供非模態 Analysis Panel，結果可跳頁、複製頁碼、匯出 CSV/XLSX、擷取或送往 Organizer
- Inspector 檢查 metadata、page boxes、字型、圖片 occurrence/effective DPI 及 colorspace
- General Office、Digital Print、Production Print 三組可編輯 preflight profile
- Exact/Near Blank、文字、圖片、vector、annotation、form、barcode 及 QR code detection
- 分析以 revision 標記；文件修改後舊結果會變成 stale，不能直接套用頁面操作
- PDF/A-1～4 與 PDF/UA-1/2 由離線 veraPDF Greenfield 驗證；PDF/UA 結果只代表 machine-verifiable checks
- PDF/X 僅提供 readiness checks，不宣稱正式 compliance

### 頁面整理

- 清晰的多頁 selection、鍵盤操作、插入線及 `N pages selected` 狀態
- Insert、Replace、Duplicate、Extract、Delete、Rotate、Restore 及重新排序
- 外部 PDF 插入／取代支援頁碼範圍與記憶體內密碼；Apply 為單一 Undo transaction
- 規則式頁碼範圍處理及縮圖式頁面管理
- 合併 PDF、疊加文件、壓縮與批次處理

### 標註與內容工具

- Typewriter、Text Box、Callout 可編輯 FreeText annotation
- Line、Arrow、Ellipse、Polygon、螢光、Underline、Strikeout、Squiggly、Ink、Rectangle、Note、Stamp
- Rubber Stamp 支援 14 款內建印章，以及可命名、重複使用及移除的自訂 PNG/JPG 或文字印章
- 每個工具可保存 stroke/fill/opacity/width/font defaults、Recent Colors 及命名 palette
- 區域文字擷取、條碼掃描、文件分析及診斷
- 深度搜尋及 Find/Open 文件搜尋

### 列印

- 單一及批次列印
- 頁面範圍、紙張、方向、彩色、雙面、份數、縮放、置中及偏移設定
- Draft 150、Standard 300、High 600 DPI 及 72–600 DPI 自訂列印質素
- 自動記住上一次列印設定
- **開發版列印改善**：PDF 在獨立渲染程序每份開啟一次；逐頁傳回影像，不再每頁重新解析整份 PDF。列印期間可捲動、縮放及切換 PDF 分頁，修改與重複送印暫時鎖定。
- **Batch Print → Printer Preferences…**：確認後同步通用設定，並沿用同一個 QPrinter 執行整批獨立送印工作。Paper 的 **Printer settings** 使用本次確認的紙張尺寸及邊界；之後修改介面設定會優先套用，取消 Preferences 不改動原設定。
- 自訂 printer layout 及驅動專用設定只保留於本次對話框／批次；更換打印機或重開程式需重新確認。選紙、Tray 及 finishing 仍以實際 Windows 驅動支援和實機驗收為準。
- 取消停止後續頁面；已交给 spooler 的頁面未必能撤回。詳見 [列印改善驗證紀錄](docs/PRINTING_M5_M6.md)。

### 轉換與資料工具

- PDF、Office、文字、圖片及 PostScript 工作流程（視系統可用元件而定）
- Merge CSV / Excel 支援 `.csv`、`.xlsx` 及 Legacy Excel `.xls`
- 合併工作表固定命名為 `sheet1`，並保留數字型別、移除空白資料列

### 安全與私隱

- PDF 密碼及權限設定
- 本機桌面處理；文件不會因一般編輯流程自動上傳至雲端

## 支援格式

- 文件：PDF、PS、EPS、TXT
- 試算表：CSV、XLS、XLSX
- Office 轉換能力取決於 Microsoft Office 或 LibreOffice
- PostScript 轉換使用隨程式提供或系統安裝的 Ghostscript

## 下載

Windows 版本可於 [Releases](https://github.com/andy846/PDFDocuEdit_Pro/releases) 下載：

- 安裝版：[Inno Setup V3.0.3](https://github.com/andy846/PDFDocuEdit_Pro/releases/download/v3.0.3/PDFDocuEdit-Pro-v3.0.3-Setup-Windows-x64.exe)，新安裝會使用 Launcher.exe，支援日後程式內更新。
- 免安裝版：[Managed Portable V3.0.3](https://github.com/andy846/PDFDocuEdit_Pro/releases/download/v3.0.3/PDFDocuEdit-Pro-v3.0.3-Managed-Portable-Windows-x64.zip)，解壓後執行 Launcher.exe。
- 後續更新：在程式內按 Help → Check for Updates；Update ZIP 是更新附件，不是首次部署包。各下載均有同名 .sha256 校驗檔。

### Windows release build

在 Windows x64 安裝 Python 3.12、Inno Setup 6 並設定更新簽署私鑰後，可執行
`scripts\build_windows.bat`。確認同一提交的 GitHub CI 已通過後執行；流程會驗證 source，並建立 PyInstaller
程式、簽署更新 ZIP、Managed Portable ZIP、Inno Setup 安裝檔及各自的 SHA-256 checksum。

V3 預設包含 Document Designer；先以 Python 3.12 執行 `scripts/prepare_composition_assets.py`，準備 manifest 驗證的字體及 qpdf。開發時可用 `PDFDOCUEDIT_ENABLE_COMPOSITION=0` 暫時關閉；正式發佈不可關閉此功能。

正式簽署 build 可設定以下環境變數：

- `PDFDOCUEDIT_SIGNTOOL`：Windows SDK `signtool.exe` 完整路徑
- `PDFDOCUEDIT_CERT_SHA1`：Authenticode certificate thumbprint
- `PDFDOCUEDIT_TIMESTAMP_URL`：RFC 3161 timestamp URL（可省略）

設定後會簽署主程式、Launcher、Setup 及 Uninstaller。Installer 會將 PDFDocuEdit Pro
註冊為 PDF、PS、EPS 的可選開啟程式，但不會未經使用者同意改寫 Windows
現有預設程式。


### PDF/A 與 PDF/UA 驗證（Windows / macOS）

Release build 固定 veraPDF Greenfield 1.30.2，並按平台封裝私人 Eclipse
Temurin JRE 21。驗證全程離線，clean machine 不需要 system Java。
`build_assets/verapdf/BUNDLE_INFO.json` 記錄來源 URL、版本、SHA-256、大小及
授權。正式建置可先執行 `python scripts/prepare_verapdf.py`，下載、驗證並
建立平台對應的 `VeraPDF/` bundle；script 會拒絕覆蓋既有 bundle。
`scripts/build.py` 會再檢查 launcher、JRE、manifest，並執行離線
`--version` smoke test；缺少或版本不符會中止 release build。

PDF/UA 報告只包含機器可驗證規則；沒有 XMP conformance claim 顯示
`Not declared`，不會自動當作 PDF/A-1b。PDF/X readiness 不等於 certification。

### OCR (Windows x64)

Conversion 面板提供 bundled Tesseract 5.5.3 英文／繁中 OCR，可抽取 UTF-8
文字或建立 searchable PDF，且不會取代原始檔。Release build 必須包含完整
`Tesseract/` runtime、`eng`、`chi_tra` 語言資料及 PDF config；缺少任一
必要資產時建置會直接失敗。

開發、測試及封裝可使用專案內的 `scripts/build.py` 建置腳本。

### Redaction save follow-up

Applied redactions now require a full garbage-collected save, including encrypted outputs and repeated saves. See the [redaction save report](docs/REDACTION_SAVE_REPORT.md) for reproduction and validation.

Development fix: pixel redaction supports affected Separation/DeviceN scan images through page-local, native-resolution process-colour copies. The confirmation explains spot-colour and edge-rendering changes before applying. Unmarked pages/shared source images stay intact; Undo/Redo and sanitized atomic saves remain in use. This source update is not yet included in a published installer.

### V2.6 architecture preparation

Page, annotation, watermark and applied-redaction actions now use a shared transaction boundary. Undo/redo preserves the live document and history when preparation or restoration fails. Mutation/history coordination lives in `ui/mutation_controller.py`; migrated PDF and annotation outputs share `core/io_atomic.py`.

Windows Python 3.12.14 validation: **389 passed across 35 modules**, plus Ruff and source verification. See the [architecture report](docs/V2.6_ARCHITECTURE_REPORT.md) for detailed scope and remaining packaging/platform checks. These are historical V2.5.4 validation results.

## 版權

Copyright © 2026 Andy Leung. All rights reserved. PDFDocuEdit Pro is proprietary software. Unauthorized copying, modification, distribution, or commercial use of this software or its source code is prohibited.


## 開發更新：PDF Workspace 字體檢查及安全嵌入

- 左側 **Production & Data → PDF Production Tools → Fonts** 及 **Tools → Font Preflight / Safe Embed Fonts…** 提供唯讀檢查、相關頁面定位、原裝字體選擇及 JSON／CSV 報告。
- 只對已核對的 Simple TrueType／WinAnsi 個案修復副本；須有授權原裝字體及含相同字體二進位的可信參考 PDF。沒有原裝字體或可信參考時會列出原因，不能靠同名字體自動換字。
- 全部相關頁面通過結構、字體雜湊及 300 dpi 逐頁視覺核對後，才發布新 PDF 及審計資料夾；不覆蓋來源、不改現有 Editor／Designer 字體處理。
- 批次檢查逐檔隔離；可進入個別檔案覆核。簽署、加密、未完整分析及未支援字體格式保持 scan-only／blocked。
- 本功能仍為開發更新，未新增 GitHub Release。詳細限制及測試方法見 [Font Preflight 說明](docs/FONT_PREFLIGHT_SAFE_EMBED.md)。


### PDF tabs, editable Split View and separate windows

* Right-click a PDF tab → **Split with…** → choose another open PDF. Both sides
  are editable. Click a pane or its document header to choose the document for
  tools, search, Save, Print and Undo/Redo. Each PDF keeps its own editing history.
* Both original tabs remain available. Use the **Swap documents** button to swap sides and the **layout** button for
  side-by-side/stacked layout, or **×** / **Close Split View** to restore normal tabs.
  Page and zoom synchronization are optional; new pairs start independently.
* **Move to New Window** / **Move to Window…** transfer the live PDF, including
  unsaved changes, undo history, page and zoom. They do not reopen a disk copy.
  Drag within the tab strip to reorder; drag outside the window to detach, or
  drop onto another PDF window's tab strip. Escape cancels the drag.
* Separate windows contain PDF Workspace editing tools. Document Designer remains
  in the main window. Busy printing/import/tool tasks must finish before moving a
  document. Tool/project tabs are not detachable.
* Closing a separate window affects its own documents. Quit, main-window close,
  sign-out and update restart review documents across all windows before cleanup.
  Cancelled confirmation keeps the documents open; account lock also locks separate
  windows. External PDF opens use the last active PDF window, focusing an existing
  document when the same absolute path is already open.
* These changes do not change PDF/project formats or the public version number.


### Production reliability and recovery

Production generation requires current, explicitly confirmed review evidence. Repeated page insertion is transactional, and rollback/Undo documents remain saveable. Branch output names are validated and contained within the selected production folder.

Completed production packages include checksum/completion evidence. **Visual Workflow → Production → Recover previous run…** verifies earlier batches and retains completed output; remaining work must be checked and reviewed again. Failed attempts are not silently republished into retry folders. See [P0 reliability and headless approval](docs/P0_RELIABILITY.md).

### qpdf runtime parity

Native macOS/Linux preparation and packaging use the same pinned qpdf source and strict runtime integrity checks. See [qpdf preparation and acceptance](docs/QPDF_RUNTIME_PARITY.md).

Symantec WS.Reputation.1 quarantine review: [verified qpdf identity and support procedure](docs/QPDF_SYMANTEC_REVIEW.md). Antivirus vendor clearance remains unconfirmed.

### Bounded production output

Production settings now share **Output limits & file naming…** for PDF / PS limits, whole-envelope parts and print-summary filenames with physical sheets, envelopes and D/S. See [operator and maintenance notes](docs/BOUNDED_PRODUCTION_OUTPUT.md).
