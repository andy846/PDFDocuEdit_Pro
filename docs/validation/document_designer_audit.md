# Document Designer v3.34.0 來源審查

審查基線係發布提交 `bf3c55e7bb6472b6665af68b50d221a1686d8dfe`。固定開發入口係 D 槽本機 `main` 同 `.venv-dev`。本報告記錄靜態程式碼證據、現有功能同實測優先次序。所有耗時、記憶體、磁碟同輸出等價結論由合成 A/B 報告提供。

## 執行路徑同生產邊界

| 路徑 | 主流程及分支 |
|---|---|
| Template 設計同 Record Preview | `CompositionWindow` 排程預覽，再由 `Worker` 啟動 `composition.worker` 嘅 `preview`。設計模式畫 placeholder 同顯示裁切提示。Record Preview 讀當前匯入記錄或生成流水號，套用規則、fallback 及實際頁面。單頁 render scope 保護當前模板頁。結果帶 generation，換頁、編輯、關閉或換資料後拒絕舊結果。預覽 PDF／raster 由工作區清理。 [Template UI](../../composition/designer/workspace.py) · [Worker](../../composition/worker.py) · [Renderer](../../composition/engine/renderer.py) |
| Overlay 預覽 | 指定封同列印頁。Worker 驗證來源及需要嘅 Workflow 資料，再依 Print Plan 背面、補白同頁面幾何建立及套合向量 layer。仍在編輯草稿、欠缺 Workflow 資料或關閉中時限制入口。用 generation 保護最新預覽，舊工作會取消及清理。 [Overlay UI](../../composition/designer/overlay_workspace.py) · [Overlay Renderer](../../composition/overlay/renderer.py) |
| 正式 Review | Template／Overlay 由共用 Controller 建立工作 context，背景核對來源、規則、字形、資料、紙張、條碼及輸出設定，逐封逐頁寫入 SQLite。Overlay 重查來源 SHA、頁數、邊界與幾何，Workflow 資料亦受 provider digest 約束。零記錄走獨立報告路徑。警告確認、來源變更、Review snapshot 失效、取消及 blocked 均有獨立狀態。 [Review 入口](../../composition/designer/production_review.py) · [共用 Review](../../composition/review/service.py) · [UI](../../composition/review/ui.py) |
| Template 正式生成 | Worker 收已批核 job 及 receipt，啟動 Template Generator。獨立檢查授權、載入 SQLite／虛擬流水號資料，規劃紙張、跑 Inserter／Generic preflight、收集字形及建立子集。逐記錄繪畫、分批儲存，再送共同 Packager。前後檢查來源及資產，輸出同報表一併發布。 [Generator](../../composition/production/generator.py) · [Sequence](../../composition/data/sequences.py) · [字形子集](../../composition/engine/subsets.py) · [Media Plan](../../composition/media/planner.py) |
| Overlay 正式生成 | 核對原始檔同 Workflow 值，使用受控來源副本。同一 job 可包含變長封、排除頁、補白、旋轉／CropBox。每批先構建並凍結 layer，再複製來源頁及貼合，保留頁序、連結設定以及頁序來源表。裝配及條碼 QC 完成後，核對封數、頁數、紙張、來源頁同補白，再走相同發布交易。 [Overlay Generator](../../composition/overlay/generator.py) · [Overlay Renderer](../../composition/overlay/renderer.py) · [封及頁規劃](../../composition/pdf_source/planner.py) |
| Visual Workflow 與分流 | 共用 Review 之前準備有效記錄、routing、來源指紋同目標。Mail Merge 批作業與 PDF／Overlay pipeline 都將批准 context 傳入既有生成器。分流同最終切分另有目的地及成員核對，涵蓋部分來源被排除同僅報表分支。 [Batch](../../workflow/batch.py) · [PDF pipeline](../../workflow/pdf_pipeline.py) · [分流](../../workflow/branch_engine.py) · [Review binding](../../workflow/production_review.py) |
| Packager 及最終 QC | 共用 Packager 用 SQLite 索引頁及 barcode marks，遵守檔案／頁數上限，以完整封做分件。從 chunk 裝配、建立來源頁對照、驗證 PDF 同按 printer profile 產生 PS 或 JDF。重新以最終 PDF 圖像獨立解碼，逐項比對符號及 payload。核對總數同分件範圍後才可以發布。 [Packages](../../composition/production/packages.py) · [獨立解碼](../../composition/overlay/qc.py) · [條碼對帳](../../composition/engine/inserter_production.py) · [PS](../../composition/media/postscript.py) · [JDF](../../composition/media/ticket.py) |
| 失敗、取消、重試及發布 | 受控 Worker 使用隔離請求、取消檔及私人 approval session。工作請求、事件同取消檔有生命週期。授權驗證來源、Review 內容、工作識別、目的地及可接受分件。發生錯誤或取消時保留診斷並清理未發布輸出。發布使用獨佔 claim、檔案雜湊及同一目錄內重新命名，重試核對完整產物及 binding 先沿用已提交結果。 [Worker 生命週期](../../composition/designer/process.py) · [授權](../../composition/review/authorization.py) · [Journal](../../composition/production/journal.py) |

Review 嘅頁面索引、欄位、條碼預期值、來源頁同錯誤診斷都可能含實際生產資料。效能量測用合成輸入，僅記錄計數、階段時間、資源使用、工具版本及可比對雜湊。重現材料同原始測試輸出留喺本機 `build/probes/`。Review 狀態以及預覽依賴原有權限和清理規則。

## 具體發現同驗證優先次序

| 項目 | v3.34.0 程式碼證據 | 修改同驗證方向 |
|---|---|---|
| D35-01 Print Plan 重複 | `production.generator.generate` 無條件建立 `profile_plan`，Media enabled 分支再對同一 template／記錄數建立 `media_plan`。`build_print_plan` 對固定頁數模板只構建一個模式並乘封數。 [Generator](../../composition/production/generator.py) · [Planner](../../composition/media/planner.py) | 優先驗證同一 job 可共用一個完整 Plan。測試實際呼叫次數、Duplex、同款／不同款紙張與補白、附帶報表同條碼實體流水號。現有 Renderer、流水號及 BarcodeContext 架構亦使用單封實體模式，保留佢哋需要嘅頁序語意。 |
| D35-02 頁面變數及流水號 | `glyph_usage` 同 `rule_usage` 每個物件掃頁定位並呼叫 `sequence_record`。`prepare_subsets` 已經按每記錄一次建立各頁數值。Sequence 同 Barcode Profile 已快取基本紙頁模式，但 hot call 仍會重新建構含 Media／頁資訊嘅簽名。 [Renderer](../../composition/engine/renderer.py) · [Subsets](../../composition/engine/subsets.py) · [Sequences](../../composition/data/sequences.py) · [Barcode Profiles](../../composition/engine/barcode_profiles.py) | 量度相同頁面內重建資料次數。只共享同一 renderer／執行階段內嘅資料，按記錄／頁隔離可變 `BarcodeContext.sequences`。驗證重開舊專案、編輯配置、實體空白背頁、生成／匯入來源、欄位衝突及模板頁身份。 |
| D35-03 頁面規則重複解析 | `Renderer.paint_elements` 繪製時解析 `ElementPlan`，建立固定長度或 Inserter QC mark 時可再次解析。`OverlayRenderer.selections` 已完成規則、幾何及 barcode bounds 檢查，`build_layer` 傳回元素後繪製又解析。Overlay `page_values` 每頁重建條碼可見條件，Review 建 marks 亦需要各自檢查。 [Rules](../../composition/engine/rules.py) · [Renderer](../../composition/engine/renderer.py) · [Overlay Renderer](../../composition/overlay/renderer.py) · [Review](../../composition/review/service.py) | 維持同一次頁面工作內一致選取，引擎繪製同標記可共用結果。維持最後輸出獨立解碼。回歸隱藏控制條碼、替代內容、named template scope、純文字、短 I25、固定長度 payload 及規則錯誤位置。 |
| D35-04 字型及字形查詢 | `load_font` 已按路徑、檔案大小同時間快取字體。`GlyphFonts.select` 已有按字元快取，Renderer 已在輸出 PDF 內重用嵌入 xref。文字類物件重複呼叫 `runs`、長度量度、換行。子集需逐字核對 fallback、授權及嵌入覆蓋。 [Fonts](../../composition/engine/fonts.py) · [GlyphFonts](../../composition/engine/glyphs.py) · [Subsets](../../composition/engine/subsets.py) | 先以多語言及長行文字量度字體載入、字形查找和 wrap time。命中快取嘅查詢未能證明係瓶頸。保持私用字元警告、原有 face 優先、授權及嵌入字元覆蓋。 |
| D35-05 背景 PDF 同圖片 | Renderer 已載入背景 PDF 同去重圖片 bytes，各 chunk 用 MuPDF graft 同 xref 重用。跨 chunk 需要重新建立有效的資源引用。透明圖、同一路徑被替換及資源共享可能改變長文檔成本。 [Renderer](../../composition/engine/renderer.py) · [Generator 資產覆核](../../composition/production/generator.py) | 比較重用同非重用背景／圖檔、原始磁碟檔案讀取次數及影像 xref。只在證據支持時處理路徑重複，保留來源指紋、透明像素、顏色同資源存活範圍。 |
| D35-06 條碼 payload 及繪製 | Template 分開 Generic／Inserter Preflight。Fixed payload 支援 overflow 及 sequence cycle 報表，Overlay 可將 profile 生成值傳入條件選取。QC 已用 300 DPI、指定範圍及符號解碼，短 I25 建獨立 scanner。 [Profiles](../../composition/engine/barcode_profiles.py) · [Generic](../../composition/engine/generic_production.py) · [Inserter](../../composition/engine/inserter_production.py) · [Overlay QC](../../composition/overlay/qc.py) | 按符號同 payload 複雜度分開量度，固定樣本驗證 exact payload、前導零、校驗碼、上下頁序及必要控制條碼。正式解碼仍屬獨立證據。 |
| D35-07 Overlay layer 同貼合 | 同一 batch 先構建全量 layer，再貼合來源頁。`show_pdf_page` 嘅 graft map 依賴 layer 資源先凍結。來源 PDF 複製、旋轉和 CropBox 轉換分開處理。沒可見物件時已跳過建立 layer。 [Overlay Renderer](../../composition/overlay/renderer.py) · [Overlay Generator](../../composition/overlay/generator.py) | 分開量度選取、建層、複製及貼合。交錯頁的旋轉、CropBox、無物件頁、插入空白、來源中原有影像與 annotation 都須核對。保留凍結先於 graft 嘅次序。 |
| D35-08 Chunk 及分件 | Template 依完整記錄儲存 chunk，Overlay 固定封長會對齊批次。Packager 會為大小界限重試拆細，組裝後核對頁、封、紙張同輸出對照。 [Template Generator](../../composition/production/generator.py) · [Overlay Generator](../../composition/overlay/generator.py) · [Packages](../../composition/production/packages.py) | 以現有 chunk options 對比 chunk save、qpdf、QC、輸出及 RAM；區別 render chunk 同輸出 part，保留 bytes、頁數與封界限制。分流及自訂名稱對帳做回歸。 |
| D35-09 暫存 I/O | SQLite 提供分件索引，JSONL 保留 marks 同 checkpoints，chunk 同最後候選可同時存在。來源檔影子副本、最終裝配候選、PDF/PS/QC 診斷用途各異。正常流程於提交之前清理暫存，失敗將診斷另存。 [Packages](../../composition/production/packages.py) · [Journal](../../composition/production/journal.py) · [Overlay Generator](../../composition/overlay/generator.py) | 取樣峰值及讀寫量。任何調整先核對磁碟不足、原始磁碟來源改變、同名輸出、取消同斷程序可恢復。保留洩漏檢查同完整性驗證。 |
| D35-10 預覽回應 | Template 同 Overlay 都有 debounce、舊 worker 中止、generation 拒絕同清理。交互慢有可能來自 worker 啟動、解析資源、光柵化或 GUI 事件處理。 [Template UI](../../composition/designer/workspace.py) · [Overlay UI](../../composition/designer/overlay_workspace.py) · [Worker](../../composition/designer/process.py) | 量按鍵到首張完整最新畫面、worker 時間、已丟棄結果及事件迴圈延遲。覆蓋快速切記錄、縮放、關閉及切換專案。 |

## 已有配置同本輪缺口

| 能力 | v3.34.0 入口及行為 | 今次處理 |
|---|---|---|
| 文字溢出及適應 | Text Inspector 已提供字體大小、行距及對齊。正式輸出以文字框寬高及 fallback 字形邊界作判斷。Record Preview 會顯示錯誤。Design 允許裁切 placeholder，並引導覆核。 [Inspector](../../composition/designer/properties.py) · [Renderer](../../composition/engine/renderer.py) | 優先補每個普通文字物件可選 **Shrink to fit**，維持舊專案和新物件嘅既有預設。實測需包括中英文、字體替補、換行、長姓名與地址、原尺寸可放入及落到下限仍放不下。 |
| 條件可見及替代內容 | Rules UI 支援 All／Any、型別化條件及替代文字／圖。編譯條件同 resolver 共用於 glyph preflight、preview、render。 [Rules UI](../../composition/designer/rules_dialog.py) · [Rules](../../composition/engine/rules.py) | 改善已證實重複求值。 |
| 相對及靠邊定位 | Arrange 提供對齊及分佈，跨頁複製已有保持相同座標或保持底邊距離。混合尺寸模板仍需逐頁驗證實際位置。 [Layout tools](../../composition/designer/layout_tools.py) · [Repeat objects](../../composition/designer/repeat_objects.py) | 持續相對定位缺口記錄為後續要求。 |
| 頁面／封適用範圍 | Overlay 有封內指定頁次、來源頁、印面、補白及 TemplateID 分類 scope；條碼亦可獨立設定必須讀取位置。 [Overlay actions](../../composition/designer/overlay_actions.py) · [Scope evaluator](../../composition/pdf_source/planner.py) | 驗證現有範圍及變長封行為。 |
| 動態變數及欄位轉換 | 變數已有工作及資料命名空間、parser 編譯與 declarative transforms。Template 有記錄／頁 scope 流水號，Workflow 可在輸出前準備欄位。 [Variables](../../core/variables/resolver.py) · [Transforms](../../core/variables/transforms.py) · [Sequences](../../composition/data/sequences.py) | 只處理量測確認嘅重複運算，維持語法、來源欄位同流水號計算。 |
| Barcode Profile | Generic Builder 支援分段來源、格式、位數、overflow、payload 驗證及設備驗收狀態。已有 Inserter I25 預設和升級舊 sequence 語意嘅明確流程。 [Builder](../../composition/designer/generic_builder.py) · [Profiles](../../composition/engine/barcode_profiles.py) | 保留現有格式及獨立驗收，補執行次數同精度基準。 |
| 輸出及壓縮 | Output Policy 可設定 PDF/PS 檔案大小、每 part 封數和命名。中間 chunk 目前使用 `deflate=True, garbage=1`。現有 Policy 欄位無可選壓縮品質。 [Output Policy](../../composition/production/output_policy.py) · [Packages](../../composition/production/packages.py) | 對比現有 chunk 及 assembly 成本。壓縮配置需要獨立驗證各 output backend、文件大小及設備兼容性。 |

## 驗收優先事項

1. 先為 D35-01 同 D35-03 錄實際呼叫次數及輸出等價，再跑 1,000／10,000／50,000 規模代表矩陣。大規模每批保持相同材料、固定設定、工具版本、獨立工作目錄及完整 Review 至 Publication。
2. 比較頁序、來源頁、封數、紙張、補白、分件、字形位置、初始條碼資料及已裝配資料嘅獨立解碼。壓縮及 chunk 測試粒度獨立於同樣格式下嘅內容等價。PS 比較實際轉譯同選紙指令。JDF 比對頁段、紙款同所屬 PDF。
3. 現有生產測試位置包括 [Template 生產](../../tests/composition/test_production.py)、[Overlay](../../tests/composition/test_pdf_overlay_engine.py)、[正式 Review](../../tests/composition/test_production_review.py)、[分件](../../tests/composition/test_output_packages.py)、[條碼](../../tests/composition/test_generic_production.py)、[紙張](../../tests/composition/test_media_duplex_sheets.py)、[PDF/PS](../../tests/composition/test_postscript.py) 同 [預覽](../../tests/composition/test_preview_raster.py)。合成文件及 Windows UI 驗收可核對軟件行為，耗材紙匣、實體打印同插封機由 Owner 獨立驗收。
