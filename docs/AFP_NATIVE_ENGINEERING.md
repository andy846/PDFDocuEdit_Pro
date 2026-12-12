# AFP Native Engineering 實測指引

在 Windows 版 AFP Studio 開啟 AFP，然後由頂欄 **⋯** 選 **Resource Manager…** 或 **AFP Organizer…**。

## 資源檢查

Resource Manager 可按名稱、類型或狀態篩選。清單顯示內嵌定義、觀察到的引用、同名異內容、可定位的位移，以及開檔時指定的外部 FormDef。**Source** 欄標示位移所屬的 AFP 或外部 FormDef 檔案。選 **Media** 查看實際生效的 Medium Map 與 CALL TRAY。資源清單的涵蓋範圍包括已識別的字型映射、具名引用及紙張定義。需要解析其他資源作用範圍的檔案，會有未驗證狀態。

## 組織及交付

1. 在 Organizer 選 **Organize Page Groups**、**Extract Complete Documents**、**Byte-identical Copy**，或下列跨檔操作。
2. 按來源組號選取，或輸入例如 `5, 1-3`，表示第 5 組先輸出，其後依次輸出第 1 至 3 組。輸入完整 Document 編號時依來源次序排列。可用已驗證編碼的 TLE 名稱或值搜尋 Page Group。組號代表 AFP 結構位置，實際封數按客戶封界規則核對。
3. 按 **Review output** 核對順序、組數及頁數。依賴檢查會指出不能查證的 AFP 欄位或 TLE 位移。覆核通過後選 **Save AFP bundle…**，輸入一個新的本機資料夾名稱。來源在網絡磁碟時，對話框會先開啟本機的「文件」資料夾。
4. 交付資料夾包含 `Derived.afp`、`Engineering_Report.xlsx` 同 `Verification.json`。重開 `Derived.afp`，抽查首尾組、頁序、紙匣及正反面。Excel 的對照表可由輸出頁範圍追溯原頁。

## 混合紙張及雙面重組

**Organize Page Groups** 顯示各組生效的 Medium Map、CALL TRAY 和單雙面。來源須為完整、無巢狀、所有頁都屬於 Page Group 的單一 Document。第一組前須有明確的 IMM。多款紙張可在組前以標準 IMM 切換，每組沿用最近一次有效設定。重排時如原有換紙指令隨另一組移走，程式會在需要的位置重放來源的 IMM 位元組。

1-up 單雙面按每段生效設定分別計算。保留的雙面組必須由正面開始並包含完整紙張。原檔最後一張若只有正面，須維持在輸出末尾。組內換紙、切換時拆開雙面紙、無法判定的複印子組、N-up、外部 FormDef 及未驗證的資源依賴均會停止輸出。

**Copies** 顯示最後一個已核對的份數。**Copy ranges → tray** 例如 `1–2 → 1, 3–4 → 3`，即第 1 至 2 份使用 AFP 選擇器 1，第 3 至 4 份使用選擇器 3。雙面的正反面配對後只計一次。每個 Medium Map 支援一個完整 MCC，最多 32 段，從第 1 份開始連續編號，同一設定內單雙面模式須一致。跳號、重疊、正反面份數不符或紙匣衝突均會停止重組。**Source copy ranges to tray** 記錄原始設定，替換後的紙匣另見 **Output CALL TRAY**。份數不會乘入 AFP 邏輯頁數。Sheet Preview 和批量 PDF 的支援範圍維持原狀。

## 跨檔操作

先用相同後備編碼開啟兩份不同的標準 AFP，待兩份都完成載入。切回希望排在前面或需要改紙匣的分頁，開啟 **⋯ → AFP Organizer…**，從 **Second AFP** 選另一份。第二份清單只顯示已開啟的相容分頁。相同檔名可按摘要及滑鼠提示的路徑辨識。每次處理兩份來源。

| 操作 | 適用範圍 | 覆核重點 |
| --- | --- | --- |
| Merge AFP Files · Append All Groups | 兩份來源在首個 IMM 前的文件標頭及資源定義逐位元組一致。合共最多 50,000 組 | 保留首檔標頭及結尾，接入第二份的初始 IMM 和全部組。第一份末尾不能有未完成的雙面紙 |
| Merge AFP Files · Complete Documents (Simplex) | 自足、單份複印、單面、Medium Map 名稱無衝突，合共最多 500 個 Document | 原樣串接完整 Document，可用於沒有 Page Group 的檔案 |
| Merge Documents · Rename Conflicting Medium Maps (Simplex) | 同上，允許 1 至 12 個 Medium Map 名稱衝突 | 只為第二份來源的撞名項目分配未用過的名稱，例如 `Z0000001`。核對畫面列出的新舊名稱及設備 Profile，普通合併仍會阻止撞名 |
| Replace Overlay · Positioned Text | 單一直接定義的同名文字 Overlay | 核對資源摘要及主檔引用頁數 |
| Replace Page Segment · Positioned Text | 單一直接定義的同名文字 Page Segment | 核對文字位置及實際打印字型 |
| Replace TrueType · Check Glyph Metrics | 單一同名內嵌靜態 TrueType，兩份 AFP 的物件標頭及字面名稱相同 | 核對有變動的字形、所有使用字元的字寬及左側邊距 |
| Replace Medium Map · CALL TRAY | 兩份分組來源都有同名、實際生效且可核對的內嵌 Medium Map | 點選主檔組別或輸入準確名稱。覆核新舊 E1 紙匣值及影響頁數。僅容許 E1 值有差別，其他定義位元組須一致 |

也可以從 **Resource Manager** 選取內嵌定義，按 **Replace selected resource…**。替換使用第二份的完整同名定義，保留主檔所有頁。CALL TRAY 是 AFP 原始選擇器，實際設備紙匣需要另核對 Printer Profile。

### 替換及改名限制

- 跨檔改名只改寫第二份的 BMM、EMM 及 IMM 八位元組名稱欄。只接受直接命名、可比對的標準欄位。原始檔、正文和其他資源名稱保持原樣。請按 Verification 的 `medium_map_aliases` 更新或核對外部設定。
- 文字 Overlay 或 Page Segment 需要符合分組重組條件。Begin Document 後緊接一個具名資源，內含可核對的定位文字，頁內以名稱和六個位置位元組直接引用。兩份定義的行數、定位和字型控制須相同。暫不處理圖像、巢狀引用、外部依賴或多個定義。預覽可能使用替代字型。
- TrueType 替換只支援單一 Document，含一個直接內嵌字型物件，之後為無群組的純文字頁。每頁有一個明確的 Unicode 映射及一段水平定位的 UTF-16BE 文字，使用本地字型編號 1。上限 10,000 頁及 2,048 個不同字元。沒有處理 CID、缺字補字、字體授權或任意替代字型。請確認有權使用來源字型及核對字形含義，字寬一致仍有可能出現外框超界。
- 建議先在非生產副本試做。用相同名稱、不同文字的兩份 AFP 比對一個引用頁及一個無引用頁，再試用含重複定義或字寬不一致的檔案確認被阻止。改名和替換分開覆核。

按 **Review output** 後才可儲存。更換分頁來源或改選 Medium Map 需要重新覆核。關閉相關分頁會取消工作。儲存前會核對兩份原檔，並將兩份來源的 SHA-256 寫入驗證紀錄。Excel 的 Mapping 分頁按輸出次序列出來源摘要、原頁及輸出頁範圍。組別報告另列原始 IMM 位移、紙匣前後值及單雙面。

## 交付驗收

重組及跨檔輸出核對來源位元組區段及每頁媒體設定，視覺比對抽取最多 12 個均勻分佈的頁面。跨檔合併另外檢查銜接處前後兩頁，紙匣與文字資源替換加查第一及最後引用頁。字型替換逐字核對字形映射及度量，再抽查包含第一個輪廓改變的頁面。文字資源與字型的可見變動樣本記在 changed_sample_pages。實際抽樣頁碼記錄在 Verification.json。驗證紀錄保留 uat_pending。投入補印前，以指定 Canon PRISMA／VP 6330 設定核對原檔和衍生檔的紙款、紙匣、頁序、正反面、封界、字型及圖像，另行記錄設備驗收。

## 合成效能驗證

50,000 組、每組一頁的單面合成 AFP 約 6.4 MB。最後一次本機量度中，開檔及預檢約 4.1 秒，Organizer 建立索引及查閱末組約 1.7 秒，抽取兩組及回讀驗證約 1.8 秒。程序的最高工作集約 221 MiB。這組數據量度索引及小批抽取，含大量圖像和共用資源的文件需另行量度。
