"""In-app feature overview and quick-start guide."""

from __future__ import annotations

from PyQt6.QtWidgets import QDialogButtonBox, QTextEdit, QVBoxLayout

from core.resources import APP_VERSION

from .base import ToolDialog

README_CONTENT = """# PDFDocuEdit Pro

PDF Editing & Print Production Suite — v__APP_VERSION__

**Program Developer:** Andy Leung (andy846@gmail.com)

---

## Overview

PDFDocuEdit Pro combines PDF editing and print-production tools in one main
window. PDF Workspace handles document editing. Document Designer handles
reusable templates, variable data, PDF overlays and Visual Workflow. AFP Studio
is a separate Windows workspace for AFP inspection and conversion. Documents
and customer data are processed locally. The current production distribution
supports Windows x64, with an account-enabled Apple Silicon Mac testing build (not Apple notarized).

## New in v3.41.0 — AFP Studio status bar

- The bottom bar follows PDF Workspace and shows the file name, file size, source page number, zoom, page dimensions and work status. In a narrow window, hover over the file name for the page dimensions.
- Use the page view menu beside **Fit** to switch between **Logical Pages** and **Sheet Preview**.
- The line above the preview shows the actual render DPI and any preview warnings. Open **CALL TRAY** for the source tray details, or **Findings** to inspect a preview warning.
- Progress follows the selected AFP tab. Use **Cancel** on the progress bar to stop a long-running task. **Ready** means the current work is complete. For print production, validate the output separately.

## New in v3.40.0 — AFP Engineering and Document Designer

* AFP Studio opens with a welcome page. Its title bar follows PDF Workspace
  and leaves more space for the page preview.
* Open **AFP Studio → ⋯ → AFP Organizer…** to arrange Page Groups, extract
  complete Documents, review copy ranges and trays, or join two AFP files.
  For supported simplex Documents, choose **Rename Conflicting Medium Maps**
  to keep both sources' media definitions when names collide.
* Open both sources and select a definition in **Resource Manager**. Use
  **Replace selected resource…** to review supported CALL TRAY changes, text
  Overlays, Page Segments or embedded TrueType faces. **Review output**
  checks the plan before **Save AFP bundle…** writes a derived AFP, an Excel
  mapping report and verification results.
* In **Document Designer**, enable **Text layout → Shrink to fit** for a text
  object and set its minimum font size. Production Review lists the fitted
  size and identifies text that still overflows. Record Preview, Mail Merge
  and PDF Overlay reuse calculations within each render or generation job.

## New in v3.34.0 — Faster extraction and verified PDF sources

* **Extract Text Region** and Visual Workflow **Extract Regions** share page
  analysis for multiple regions while keeping each region's text boundaries
  and field rules.
* In **OCR → Create searchable PDF**, select **Skip pages with extractable
  text** to keep the existing text layer on those pages. Leave it off to
  process every selected page, including pages with both text and scans. The
  result lists processed and skipped pages. OCR clears each page's temporary
  image as it goes.
* In **Merge PDFs → Advanced**, enable **Strict source verification**. Display
  each verified **Source** preview, select its pages and use **Confirm source /
  page selection**. **Generate** checks the reviewed fingerprints again. A
  mismatch stops the merge and keeps any existing output. Strict lists saved
  as `.pdmerge` require v3.34.0 or later and must be confirmed again after opening.
* **Compare PDFs** uses matching content to align large changed sections.
  Select **Needs review** rows and use **Pair** to compare pages whose
  correspondence is uncertain. **Advanced Page Organizer** uses fewer full
  document copies during Apply.
* Office conversion verifies each new PDF before saving it to the chosen
  destination. Spreadsheet merge keeps duplicate columns and long CSV
  identifiers. **Deep Search** reports unavailable barcode decoding and
  identifies file errors in the exported search report.

## New in v3.33.0 — Batch Redaction and Deep Search

* Open a PDF and choose **Annotate & Edit → Batch Redaction…**. Enter one
  case-sensitive exact search term per line, draw regions, or use both.
  Leave Pages blank to scan the whole document.
* In **Review**, approve or exclude candidates with the source page visible.
  Check multiple pages to review them as a batch. Use **Add page area** on
  pages without extractable text.
* **Save Verified PDF…** saves a new PDF. Select **Include Excel Review Report**
  in **Output** to deliver the PDF and report together. Delivery reopens the PDF
  to verify the approved areas. Structures that cannot be verified stop delivery.
* **Deep Search** scans multiple PDFs in parallel for large exact-text jobs.
  Windows network folders can use an in-memory read buffer. Results preserve
  match positions, context and sorting. Cancel keeps completed files.

## New in v3.32.0 — AFP rendering and print banners

- Drop AFP files from Windows File Explorer into AFP Studio to open them.
- AFP preview and PDF conversion support more embedded images and fonts and
  preserve page-overlay order. Preview Findings identifies unmapped characters.
- Print PDF, Batch Print and Direct Print AFP share the banner choice saved
  when you press Print. The updated banner shows the filename and job details
  in a monochrome layout, with stacked labels on narrow stock.

## New in v3.31.0 — Print Banner Sheet

* In **Print PDF**, **Batch Print** or **Direct Print AFP…**, select **Add Banner
  Sheet** to print a job summary before each copy. The summary includes the
  original filename, submission time, selected source pages and print settings.
* The banner uses the body paper and tray. With duplex printing, its back stays
  blank and the first body page begins on the front of the next sheet.

## New in v3.30.0 — PDF inspection, batch redaction and AFP printing

* **View → Show Outline Panel** shows embedded destinations, physical page
  numbers and PDF page labels. **Go to Page Label…** accepts labels such as
  `iv` or `A-12` and asks which physical page to open if a label repeats.
* **View → Show Layers Panel** previews layer visibility independently.
  Print and Save use the original document settings.
* Added multi-page redaction review with reopened PDF verification and an
  Excel review report.
* AFP Studio shows the current page dimensions in **Page size** and the source
  file size in **AFP file**. **Direct Print AFP…** (**Ctrl+P**) renders selected
  pages at 300 DPI for a Windows printer. Paper, tray, duplex and copy settings
  come from the print options and printer driver.

## New in v3.21.0 — PyMuPDF 2.2

* **Deep Search → Fuzzy text matching** allows one edit per text match. Results
  show the matched text and edit distance. Exact text remains the default.
  Barcodes always use exact matching.
* **Repair PDF → Safe Repair → Use MuPDF native repair** checks an isolated
  working copy with MuPDF before validating the derived PDF. Safe Repair
  defaults to the existing qpdf rewrite.
* Fill existing AcroForms with hierarchical calculation fields. Supported
  formulas use the built-in evaluator. Review any unsupported-script findings.
* Built-in stamps keep their intended orientation on rotated pages.

## New in v3.20.1: AFP network files and wheel zoom

* Open AFP files from mapped Windows network drives or SMB shares. AFP Studio
  prepares a local snapshot in the background.
* Hold **Ctrl** and use the mouse wheel over the AFP preview to zoom.

## New in v3.20.0: AFP Studio on Windows

* Open an AFP in **AFP Studio**. Select Standard or RDW input and add any
  external FormDef the job requires in the open settings.
* Inspect pages, groups, structured fields, resources and **Media / CALL TRAY**.
  The AFP tray selector and the Printer Profile mapping are shown separately.
* Preview uses verified embedded glyph outlines when available and refines
  up to 300 DPI as needed. Check **Preview Findings** for omissions or
  approximations. Use **Ctrl+F** for page text or AFP index search.
* **Batch → Batch AFP Report…** exports an Excel summary by file, including
  page and group counts and paper usage where it can be determined.
* **Batch → Convert AFP to PDF…** exports standalone 300 DPI lossless PDFs.
  **PDF + Canon JDF** requires a Canon Press Profile and separate device proof.
  Font or text blockers list affected pages for review.
* Use **Customize shortcuts…** to change AFP shortcuts. AFP file access and
  background jobs stay within AFP Studio.

## New in v3.1.3: Smooth popup edges and completed export progress

* Menus, submenus, dropdowns and standard tooltips use 14px antialiased corners,
  retaining solid bodies, existing themes, keyboard controls and safe cleanup.
* Editable dropdowns retain their background. Hidden popup setup and Qt-owned
  state keep first display and tooltip reuse consistent; magnifiers are excluded.
* Successful Extract Text Region exports finish at N/N after atomic publication.
  Cancelled, rejected or failed writes do not report successful completion.
* Windows Managed updates only; PyMuPDF remains 1.26.6. No new installer,
  portable archive or macOS build is included in this release.

## New in v3.1.2: Portrait extraction workbench and one-action Excel export

* Named visual regions produce one column each; multiline values remain in one
  cell. Inspect Raw/Clean, selected source pages and field issues.
* A full-height PDF sits left; fields, properties and paginated results sit right.
  Named badges, overlap selection, Undo/Redo and remembered splitters help editing.
* Extract & Export Excel performs a complete selected-page extraction, or reuses
  current complete results. Try 10 pages is optional and never authorizes export.
* More retains Extract only, CSV/TXT exports and Visual Workflow handoff. Existing
  snapshot, source protection, atomic export and safe worker cleanup remain.
* Windows Managed updates only; PyMuPDF remains 1.26.6. No extraction Profile.

## New in v3.1.1: Native annotation editing and safe Deep Search shutdown

* Highlight, Underline, StrikeOut, Squiggly, Ink and Polygon moves/resizes update
  native points and preserve appearance ownership, transactions and Undo/Redo.
* Application shutdown cooperatively cancels and waits for paused/hidden Deep
  Search, result-query and report-export jobs before releasing their resources.
* Windows Managed updates only. PyMuPDF remains pinned to 1.26.6.

## New in v3.1.0: Safe reopening, temporary cleanup and watermark integrity

* Windows Managed updates only; Installer, Portable and macOS are not rebuilt.
* Closing after Apply / Discard observes actual window retirement. Later open
  requests use a fresh live Viewer instead of a hidden, retired document window.
* Retired document sessions release their owned Undo/Redo temporary PDFs after
  safe checks; unrelated or historical temporary files are not swept.
* Text watermarks check exact glyph coverage, try bundled fonts and verify the
  serialized text before changing pages. Unsupported shaping, missing glyphs or
  incorrect encoding are rejected explicitly, preserving the original document.
* Text/image opacity supports 0–100%. Editing other properties preserves the
  original fractional opacity until the opacity control is actually adjusted.
* Existing detection profiles, production review and signed update routes remain
  available. Production and physical equipment acceptance remain job-specific.

## New in v3.0.11: Annotation reliability and image / stamp controls

* Windows Managed updates only; Installer, Portable and macOS are not rebuilt.
* Opening failures restore the previous document state. Rendering failures retry
  within a limit and show Retry / Close if recovery is unsuccessful.
* Rotated-page stamps, images, signatures and FreeText use consistent geometry.
* New text/image watermarks support position presets, millimetre offsets, scale,
  fractional angles, opacity, preview and later editing after saving/reopening.
* Image Keep proportions controls placement and resizing. Images and Rubber
  Stamps support fractional angles from -360 to 360 degrees; angled image resize
  handles follow the object without changing its orientation or shearing it.
* Original image data, vector stamp appearances and Undo/Redo are preserved.

## New in v3.0.10: Reusable detection, bounded output and Editor improvements

* Windows Managed update packages only; Installer, Portable and macOS are not rebuilt.
* Smart Mailpiece Detection reuses one page index across document-type rules.
  Review exceptions and explicitly accept boundaries for each new PDF.
* Detection Profile Library integrates saved/imported rules and immutable revisions.
  New names are checked for collisions; historical duplicates remain identifiable.
* Customer presets associate detection with TemplateID-specific overlay layouts.
  Existing sequences, duplex padding, barcode checks and production approval apply.
* PDF/PS parts keep complete envelopes and can include sheet/envelope counts and
  D/S printing mode in configurable ordered filenames. Output limits remain enforced.
* PS output deduplicates resources losslessly. Editor conversion supports validated
  reuse, progress, cancellation and separate conversion/open timing.
* Production uses a compact console. Rotated editing bounds, Designer page actions
  and Windows project-file routing have been corrected.
* Older projects remain readable. New classified/type-aware overlay v9 projects
  require this reader. Physical printer/inserter proof remains separate.

### Safe commands and Production Review dashboard

* Command Palette rechecks the exact command against the current workspace and
  its current availability before execution. Disabled or stale selections cannot
  run; failed availability checks provide feedback and diagnostics.
* Production Review → Summary shows compact planned counts, sheets, blank backs,
  printing/media settings, destination and Issues links. Full plan details remain
  expandable; confirmation controls stay outside the scrollable summary.
* Checked, confirmed, generating, published PDF and published reports-only states
  are distinct. Changes still require a fresh check and explicit confirmation.
* Planned barcode checks and final PDF decoding are shown separately. Final
  counters belong to the same job and checked snapshot; partial or unknown
  coverage is never labeled as fully verified. Direct Content QR coverage may
  remain Incomplete even when supported audit targets were decoded.
* Font substitutions use existing scan counts and report links. Missing metrics
  remain Not Available; record/template references are not physical output pages.
* Dashboard presentation does not change production authorization or barcode algorithms.

## New in v3.0.9: Print paper safety and visible shutdown

* Windows Managed update only; no new Installer, Portable or Mac artifact.
* Single and Batch Print validate requested paper and ask before using a fallback.
  Fit uses the live printable area after the driver starts; margins are not added
  twice. Native batch orientation choices are retained. Hardware proof is pending.
* Deep Search restores its compact layout on first opening.
* A shared safe-shutdown strip is hidden normally and appears after a three-second
  wait or an error in either mode, including empty Designer. Return is available
  only before cleanup; retries coordinate all participating PDF windows.

## New in v3.0.8: Windows Managed update

* This release contains Windows x64 update packages only, including the signed
  account and legacy-compatible routes. Installers, Portable and macOS builds
  remain at v3.0.7; they were not rebuilt for this Windows update.
* Deep Search runs responsively with cooperative Pause / Resume.
* Designer centralises Paper / Tray and barcode content-source settings.
  Rotated objects use their visible bounding box for X / Y and page-edge movement.
* Production shows live PS phases, elapsed time, page reports and cancellation.
  Unknown converter progress is indeterminate. This fixes status visibility;
  it does not establish the cause of the reported slow customer conversion.

## Designer / Workflow settings

* Template Designer owns layout, variable fields, barcode definitions and Paper / Tray settings.
* New Media Assignment nodes inherit project settings. Select **Workflow override** explicitly to replace printing, Stock and printer profile for the recipe. Legacy nodes keep their existing override behaviour.
* Check to this step inspects data and plans without publishing output or granting production approval. Review shows logical template pages, physical output pages, sheets and inserted blank backs separately.
* **Accept data & jobs** accepts checked mappings, records and exclusions; **Production Review** separately checks and confirms the exact generation plan. Changed sources/templates require checking again.
* Review issues return to their actual settings source. Templates opened from Workflow offer **Return to Workflow**. Production destinations are remembered separately from assets/profiles.
* An incomplete check displays **Planned barcodes: Not fully checked**, rather than presenting zero as a verified count. Completed output/report history remains available.
* These settings are included in v3.0.8. Project/Overlay template formats remain unchanged. A recipe saved with the new settings-source flag requires this reader; older recipes remain readable.

## New in v3.0.7: Recovery and Production Reliability

* Reopening an existing PDF focuses its tab/window and clears the opening
  activity without hiding another task or discarding dirty edits and Undo.
* Operation-error recovery retains live readers, uses bounded waits, guards
  Qt callbacks and keeps close controls operable. Pending cleanup explains
  why a native task still owns the document; no unsafe forced close.
* Active PDF tabs, Split View and detached windows refresh page dimensions.
* Supported spot-colour scans can be genuinely pixel-redacted with an explicit
  process-colour conversion warning; Font Preflight uses shared native qpdf.
* PS Production Review checks Ghostscript before approval. Zero retained
  records still publish approved reports only without a PS converter.
* Results distinguish requested media output from actually published PS/JDF.
  Existing Windows/Mac account update routes, public key and formats remain.

## New in v3.0.2

* Conditional Mail Merge processes an ordered list of data files and routes
  records exclusively to different templates. Batch sequences, exception
  review, per-branch approval and reconciliation preserve source identities.
* Template Designer repeats selected fields across pages at exact coordinates
  or equal footer distance; Paste in place preserves position with one Undo.
* PDF measurement uses precise end ticks, paper rulers, draggable guides and
  snapping. Alt temporarily bypasses snapping; guides are not written to PDF.
* Duplex media setup supports repeated Stocks across template pages. Clipped
  merge-field names stay editable without blanking the canvas.
* Inserter I25 — 18 digits uses zero-start group/sheet sequences, physical sheet
  fronts, automatic EOG/check digit, conditional inserts and decoded QC reports.

## Development Update: Deep Search responsiveness

* Deep Search → Pause retains the current run, results and search position.
  Resume continues without rescanning. Pausing waits for a safe checkpoint;
  the current PDF text extraction or barcode decode must finish first.
* Cancel still stops the run and retains completed-file results. Close waits
  for the search and result readers to finish before clearing temporary data.
* Search database writes, counts, sorting and preview queries run in the
  background. Matches load visible pages with a bounded cache; progress is
  coalesced so the Editor remains usable while searching.
* Pause applies to the current application session only, not restart recovery.
  Search rules and complete HTML/Text/CSV exports remain unchanged.

## PDF tabs and separate windows

* Right-click a PDF tab → Split with… to edit two open documents side by side.
  Click either pane to route tools, Save, Print and Undo/Redo to that PDF.
* Swap sides, switch to stacked layout, or close the split without closing PDFs.
  Both tabs keep their own content, page, zoom and undo history.
* Move to New Window / Move to Window… preserve live edits. Drag outside a window
  to detach a PDF tab; drop onto another tab strip to move it there. Escape cancels.
* Busy PDF tasks must finish before moving. Separate windows provide PDF editing;
  Designer and tool/project tabs stay in their original window.
* Main-window exit, sign-out and updates include all windows' unsaved documents.
  Closing a separate window only closes its documents. Account lock applies to all.
* **Safe shutdown status:** Normal work has no extra status bar. If closing waits
  longer than three seconds, or fails, a shared notice appears below the top toolbar
  in both modes. Before cleanup starts you can retry or return to work; once cleanup
  starts, editing stays locked and you can retry close or open diagnostics.
  The notice shows elapsed time and pending work/readers without hiding in PDF mode.

## New in v3.0.5: PDF Workspace Tool Navigation

* Six categories: Search & Inspect, Pages & Documents, Annotate & Edit, Convert, Production & Data, Security. Existing actions and commands remain available.
* Favourites / Edit saves up to eight tools in your preferred order. Compact mode shows favourites and searchable category menus; long names have tooltips.
* Search matches names, descriptions, old category aliases and customized shortcuts. Arrow keys select, Enter runs, Esc closes menus.
* PDF Production Tools is in Production & Data and in the default favourites. It combines Fonts, Flatten and Repair in a persistent tool tab.
* Template, workflow and barcode profile formats are unchanged. Both platforms retain signed Managed updates and saved offline account approval.

## New in v3.0.5: Startup and Sign-in

* Saved approval is read in the background while Splash is visible. Valid saved approval opens the main window directly; sign-in appears only when needed, after Splash closes.
* Successful manual sign-in shows Opening workspace before entering the main window. No second Splash or artificial minimum delay.
* Offline approval, background account checks and revocation behaviour are unchanged. Managed updates confirm readiness after the sign-in or main window has painted.
* Windows/macOS share this startup flow. External PDFs wait until account access and Managed startup are ready.

## New in v3.0.5: PDF Production Tools

* **Production & Data → PDF Production Tools** opens a persistent PDF Workspace tab: Overview, Fonts, Flatten, Repair / Normalise, Results.
* Analyze is read-only and runs in the background. Overview combines the existing inspectors without approving processing; unsupported checks remain visible. Generate new copy executes only the selected processing section.
* Sources, output root and progress are shared. Editor input includes unsaved changes; source changes/closure invalidate results. Refresh source captures the original Editor again. Section changes preserve drafts and do not start jobs.
* Fonts retains strict original-font / trusted-reference validation. Batch scans isolate failures; configure safe embedding per PDF. Rasterisation and destructive normalisation remain explicit choices.
* Results separates analysis from production, keeps source/settings context and out-of-date evidence, and opens completed outputs/reports. Export JSON/CSV for review. Completed job bundles remain when a task is cancelled.
* Switch PDF/Designer without cancelling work. Ctrl+O chooses sources, Ctrl+W safely closes the tool, Ctrl+Tab cycles PDF Workspace tabs. Save/Undo cannot change a background PDF. Running close requests wait for safe cleanup.
* Narrow windows use a section dropdown; content scrolls while the shared action row remains visible. Old tool commands and Workflow settings remain compatible. Project formats remain unchanged.

## Development Update: Editor Font Preflight

* **Tools → Font Preflight / Safe Embed Fonts…**, under PDF Production Tools in left Production & Data: read-only existing-PDF font inventory, affected pages, exact original-face candidates, and JSON/CSV reports.
* Safe native repair currently supports verified simple TrueType / WinAnsi cases only. Select authorized original fonts, Check sources, then provide the authoritative reference PDF with the same font binary. Missing proof blocks repair; family names alone are insufficient.
* Repair Copy publishes PDF + audit together after original-object/stream checks, independent qpdf validation and exact 300 dpi reference comparisons on every page. No substitution, reflow or rasterisation. Originals and Editor Undo remain unchanged.
* Batch scan isolates file failures; inspect individual files to configure their fonts. Signed/encrypted/restricted sources and unverified formats are scan-only. No new public release is implied.

## Development Update: PDF Production Cleanup

* **Tools → Flatten PDF**: Analyse annotations/form appearances, choose all,
  current or selected pages, then generate a validated new copy. Open-document
  content and its Undo history are retained. Missing appearances and XFA are
  not silently guessed. Searchable text remains unless Rasterise is selected.
* **Tools → PDF Repair / Production Normalise**: Safe Repair rewrites structure;
  Normalise offers explicit removal/flatten/crop options. Maximum Compatibility
  rasterises with a loss confirmation. This cannot repair every broken PDF.
* Choose PDFs for batch processing; each file has its own result and audit.
  Cancel removes unpublished temporary PDFs and retains completed job bundles.
  Optional Production Preflight compares before/after findings.
* PDF Visual Workflow adds **Flatten PDF** and **Repair / Normalise PDF** before
  Extract Regions. Check to this step processes private copies, never approves
  production. Source/config changes invalidate cached results.
* Production filename editors share previews for `{{input.stem}}`, `{{job.id}}`,
  `{{system.date}}` and `{{workflow.sequence|pad:6}}`. Missing values are errors;
  illegal Windows filename characters are sanitised without changing data.
* New PDF workflows use v6; v1–v5 remain readable. Upgrade saved workflows to a
  new file. Old installations cannot read v6 PDF-cleanup nodes. Template,
  Overlay and barcode formats and the public application version are unchanged.
* Namespace/transform syntax currently applies to output naming. Designer text
  continues to save `{{Field_Name}}`; extended barcode/folder/report templates
  are future integrations. No arbitrary Python or shell execution is allowed.
* Digital signature validity cannot survive a derived copy. Encrypted input
  requires encrypted output. Transparency flattening is not offered; coverage
  limits are reported. Rasterisation does not automatically run OCR.

## Quick Start: Two Workspaces

* Use the main-toolbar **PDF Workspace | Document Designer** switch to change
  modes. Switching preserves open tabs, unsaved work and background jobs.
* Use **Send to Designer** from PDF Workspace to turn an edited PDF into either
  a multi-page Mail Merge template background or a PDF Overlay source.
* Mail Merge: import data → place fields/sequences/barcodes → preview records
  → save the `.pdcx` template → Generate Production PDF.
* Finished PDF: Auto Detect Mailpieces → review and accept boundaries → add
  overlay objects → generate and reconcile the result.
* Use **Visual Workflow** to connect compatible steps and reuse settings
  across customer datasets and letter templates.

## Document Designer

Document Designer is the workspace mode. It contains **Template Designer** for
template layout, **PDF Overlay** for finished PDFs, and **Visual Workflow** for
production workflows.

### Template Designer: Templates, Fields and Data

* Design owns **Paper / Tray…**, Simplex/Duplex and template-page Stocks / printer mappings.
  **Inserter… → Apply barcode to required fronts…** appears only for Inserter I25 controls.
  Production shows the plan and provides **Edit template settings in Design…**.
* Barcode / QR **Content source** explicitly chooses Direct Content or Barcode Logic.
  Logic overrides direct Content; the inspector lists its sources. First-time setup
  preserves literal text and field references such as `{{Seq}}`; displayed numbers
  are resolved previews. Cancel preserves the previous source; switches support Undo.
* Start with a blank page or a multi-page PDF background. One customer record
  can produce several fixed template pages; the background remains intact.
* Import CSV, delimited/tab-delimited TXT and Excel data; select import options,
  map source columns and drag fields onto the canvas.
* Add static, variable or mixed text using `{{Field_Name}}`, images, lines,
  rectangles, Code 128, QR Code and I25 (Interleaved 2 of 5) barcodes.
* Generate running sequences and reference values without adding them to the
  imported customer file. Configure sequence starts and increments as needed.
* Use structured conditions for visibility and alternative content. Templates
  and rules do not execute user-provided Python.
* Edit position, size, rotation and text properties numerically; multi-select
  objects to apply common settings. Rulers, snapping and alignment help place
  objects accurately. Undo/Redo preserves editing continuity.
* Select a footer or group of fields, then use **Edit / right-click → Repeat on
  template pages…** to copy to chosen pages at the same coordinates or distance
  from the page bottom. Copies are independent and the entire operation has one
  Undo. **Ctrl+Shift+V (Paste in place)** preserves exact coordinates; objects
  that would extend outside the destination page are rejected without shifting.
* Select installed Windows fonts. Missing-glyph repairs or automatic fallback
  replace unsupported characters while retaining the primary font, with a
  report of affected pages and characters for review.
* Save and reopen templates with field mappings, rules and page settings.
  If a linked source file is missing, locate it before preview or generation.
* Navigate individual records in Preview without generating the whole job.

### PDF Overlay and Mailpiece Detection
* Add text, sequences and inserter barcodes to an existing finished PDF.
  Text-only overlays do not require a control barcode.
* Group mailpieces by fixed page count or use **Auto Detect Mailpieces**.
  Text-layer analysis suggests first-page, identifier and page-number rules.
* Review the proposed boundaries and exceptions before accepting them. Use
  teach-once profiles for recurring layouts and split/merge boundaries when
  needed. Source changes require a new scan and acceptance.
* Production keeps source-page mappings, reconciliation and barcode QC.
  Inserter values and read positions must match the actual machine's spec.

### Inserter I25 — 18 digits
* Select a barcode in Template Designer or PDF Overlay. In **Barcode properties**,
  choose **Inserter I25 — 18 digits**, then **Configure…**. Workflow reuses the
  same template/overlay profile and generation engine.
* **Sequence:** group starts at 00 and cycles through 99 → 00; sheet sequence starts at 00 per envelope.
  Full envelope identity is retained separately from the cycling group digits.
* **Inserts:** six Never / Always / Conditional controls; each group of three
  uses weights 1, 2 and 4. VS1/VS2 output-bin diversion remains Off.
* **Customer info:** nine zeros or an exact nine-digit ASCII data field; leading
  zeros are preserved. Values are never truncated or padded.
* **Placement:** choose Simplex/Duplex without creating Media, or follow active
  Media settings. One mark per physical sheet front; odd duplex envelopes get
  a blank back without a mark. Apply to required template pages at the same
  position with a target-page summary and one Undo.
* **Preview:** segmented payload, barcode image, automatic EOG and check digit.
  Digit 8 is fixed zero. Digit 18 is the modulo-10 complement of the first 17
  digits weighted 3,1 from the left. No extra checksum is appended.
* Generation checks all records and front-side positions before composition,
  then decodes final marks. **barcodes.csv** records full envelope, sheet,
  output page, zero-based barcode sheet sequence, insert masks, EOG, check digit and decode result.
* More than 99 sheets, invalid data, missing or duplicate controls block
  production with record/page/object details. Dimensions, rotation and read
  positions remain subject to actual inserter validation.
* Existing Generic profiles keep their payloads. Current template/overlay
  saves use versions 12/8; fixed Generic layouts use profile v3, while the
  Inserter I25 encoding remains unchanged.

### Generic — Custom Barcode Layout
* Select a barcode → **Configure… → Generic — custom barcode layout**.
  Set **Total length** and add/reorder named segments. Every segment has its
  own Length; the positions and sum are shown and must match Total.
* Choose **Fixed**, **Data field** (imported/mapped CSV, TXT, Excel or Workflow
  extraction values), **System field**, or **Running sequence**. Imported
  fields and system values with the same name stay separate.
* **Numeric:** nonnegative ASCII digits, normalized then zero-padded to Length.
  `000001` becomes `01` in two digits. **Text:** preserve the exact value and
  leading zeros; exact length is required, with no trimming or truncation.
* Running sequences can reference a template sequence or use a barcode-only
  counter: Start 0, Increment 1 by default; per record/envelope, output page,
  or physical sheet within envelope. Duplex faces share a sheet number.
* Overflow stops by default. Explicit **Cycle** is available only for Numeric
  sequences. **barcode-cycles.csv** records full/raw and encoded values with
  record, envelope, page, object, segment and source-row identity. Data fields
  are never cycled or shortened.
* The preview checks available samples, not the entire job. Missing data allows
  saving a structurally valid layout for later configuration; production still
  validates all visible marks in the background before composing any pages.
  Final-PDF decoding and **barcodes.csv** reconcile exact payloads/counts.
* I25 needs an even number of ASCII digits; Code 128 uses printable ASCII;
  use QR for Unicode. Barcode dimensions must support the chosen length.
* Old token profiles require **Convert to fixed-length layout…**. Confirm any
  unknown segment lengths and Total; conversion does not silently rewrite the
  saved profile. Invalid drafts stay available for correction or cancellation.

## Visual Workflow: Settings, Checks and Results

### Build and Configure
* The node library is grouped into **Sources**, **Data preparation**, **Design**
  and **Production output**. Search matches names and function descriptions.
* **Add next step** offers compatible steps and explains unavailable choices.
  Existing PDF/linear Mail Merge recipes retain their current behavior.
* **Create Visual Workflow → Conditional Mail Merge** creates a v5 recipe with
  **For each Data File**, a shared preparation chain, **Batch Sequence** and
  exclusive named template routes. Free cycles and nested loops are not allowed.
* Data steps include field cleaning, field creation, sorting, validation,
  filtering and running sequences. Other steps cover Visual Extraction Regions,
  mailpiece grouping, mappings, letter templates, media and output splitting.
* Select a node to use **Settings | Input | Output | Issues**. Common settings
  can be edited directly; regions, complex rules and media use dedicated editors.
* Draft settings stay with their node when navigating. Invalid drafts show a
  reason and block saving/execution until fixed; applied changes use Undo/Redo.
* Repeated node types retain separate settings, counts, statuses and evidence.

### Check to This Step
* Conditional Mail Merge checks all configured source files. Its shared
  sequence follows file order and each file's filtered/sorted records; exceptions
  reserve their numbers. Refer to the default field as `{{WorkflowSeq}}` in the
  letter template. A conflicting imported/template sequence field is blocked.
* Add named routes with All/Any conditions and choose a saved template per
  route. Exactly one condition must match. An explicit fallback applies only
  when none match; multiple matches always go to **Exceptions**.
* On **Review & approve**, preview a branch record, review exceptions and
  approve selected/all checked branches. Partial production requires explicit
  acknowledgement. **Run approved** produces independent outputs per source
  file and template, with reconciliation CSV, exceptions CSV and a JSON log.
  **Collect Results** collects results and reports; it does not merge PDFs.
* Recheck after data or rules change. Valid completed branches are retained;
  reopening a saved recipe requires a new check and approval, and never resumes
  production automatically. Folder inputs are a fixed snapshot, not a hot folder.
* Select the target node and click **Check to this step**. For Mail Merge,
  explicitly choose one batch job. PDF checks use the current workflow sources.
* Checks process the complete input, even when downstream steps are unfinished.
  Missing input or an incompatible source-to-target path is reported clearly.
* **Input / Output** display 50 rows per page. Press Enter to search, compare
  before/after values and follow original record/envelope/page identities even
  after sorting or filtering. Tables do not load the whole dataset into the UI.
* **Inspect field…** reads any field, including columns outside the compact
  table. Long values are bounded and show a notice when truncated.
* **Issues** identifies the node, source record/page, field and cause. Use
  **Locate source** to inspect the corresponding PDF, record or Designer object.
* Compose/Overlay checks validate the template, data and output plan and can
  preview one record. Output/Reports checks validate configuration. These checks
  do not generate or publish production PDF/PS/JDF/report files or approve jobs.
* Results are temporary and separate from production status. Changing sources
  or upstream settings makes affected results stale; check again before relying
  on them. Editing settings does not automatically rescan large files.
* While a task runs, pan, zoom, select nodes and browse completed evidence.
  Graph edits and repeated execution are locked. Cancellation retains completed
  results. Narrow windows offer **Split view / Steps / Canvas / Details**;
  panel choices and widths are retained during the current session.
* Formal production remains a separate **Review / Run** operation with full
  validation and operator acceptance.

## Print Media, Printer Profiles and PostScript

* Assign logical **Stocks**, rather than hard-coding tray numbers in templates.
  Rules can use template pages, page-in-mailpiece or first/middle/last page roles.
* Open **Page → Print Media / Stocks…** in a Mail Merge template, or
  **Production → Print Media / Stocks…** in PDF Overlay. In Visual Workflow,
  configure the **Media Assignment** node.
* Choose PDF + PostScript (no separate job ticket), or PDF + Canon offline JDF.
  Printer profiles map Stocks to MediaType/paper attributes or MediaPosition.
  Save/load profiles for each environment without changing the logical Stocks.
* Use **Profile library…** to browse device mappings and import profiles.
  Use **Export paper-selection test PS…** for a small proof before production.
* PS output retains a PDF proof, page-level media CSV and machine-readable logs.
  Software checks PS page counts and dimensions before publication; failed or
  cancelled jobs do not publish unfinished production files.
* Tray mappings and DFE queue overrides require an actual printer proof. A
  generic profile is not a verified device preset. PS needs a compatible
  PostScript controller; transparency may be flattened at the chosen resolution.

## Output Limits and Print-Order Filenames

* **Output limits & file naming…** is shared by Template Designer Production,
  PDF Overlay results and the Visual Workflow toolbar. Defaults: 250 MB PDF,
  500 MB PS, up to 1,000 complete envelopes per part. MB is decimal.
* The system always caps each file at 2,000 MB, each part at 20,000 pages,
  and each job at 10,000 parts. Automatic count does not disable byte limits.
* Parts retain complete envelopes, duplex blank backs and whole-job numbering.
  An oversize single envelope stops production; resolution is not reduced.
* Print summary names include a six-digit part number, physical sheets (SHT),
  envelopes (ENV) and D/S. PDF and PS have the same basename. Custom structures
  use the existing variable engine; previews show example counts until final
  byte validation. Changing policy requires a fresh production review.
* Open production PDF lets you choose a part. Print parts in numeric order;
  use outputs.csv and each part's matching media package. All parts are checked
  before the complete set is published. In-progress cross-restart resume is
  not offered; cancelled attempts do not publish partial production files.

## Production Summary and Limits

* Generation runs in the background with progress and cancellation at safe
  checkpoints. Inspect input/processed/successful/failed records, expected and
  generated pages, published files, CSV control reports and JSON job logs.
* Reconciliation discrepancies and critical failures are reported explicitly.
  Successful software validation does not replace printer or inserter testing.
* Mailpiece detection uses text-layer evidence. Without reliable page/end
  markers, it cannot prove completeness; uncertain boundaries need review.
* Fixed multi-page templates are supported. Dynamic flowing tables/overflow,
  AFP/IPDS and unattended production are outside the current feature scope.
* v3.0.1 adds node inspection and the local printer-profile library. Use
  Help → Check for Updates in a managed installation to check for releases.

## Key Features

### 1. File Management & Viewing
* **Multi-Format Support:** Open PDF files natively. PostScript (`.ps`,
  `.eps`) files are automatically converted to PDF for viewing.
* **Multi-Document Tabs:** Open several documents in tabs (`Ctrl+Tab`),
  close or rearrange them, and split one document into two side-by-side
  panes (View → Split View).
* **Visual Organizer:** Visually reorder, rotate, delete and extract pages
  in a drag-and-drop interface.
* **Page Layouts:** Single page, continuous scrolling and two-page facing
  layouts, with fit-width, fit-page and actual-size presets.
* **Intuitive Navigation:** Page controls, go-to-page, zoom
  (`Ctrl+ +/-`, `Ctrl+MouseWheel`), hand panning (hold Space) and a
  magnifier tool.
* **Drag & Drop:** Open PDF or PostScript files by dropping them onto the
  window; dropping several files opens several tabs.
* **Detailed PDF Analysis:** Inspect metadata, permissions, fonts
  (usage counts and embedded status), page statistics and image properties.

### 2. Page Manipulation
* **Rotate:** Rotate single pages, custom ranges, or all pages by 90, 180
  or 270 degrees — via the Rotate panel, the bottom-bar quick rotate menu,
  or the thumbnail context menu.
* **Insert:** Insert pages from another PDF at any position or at repeating
  intervals; blank pages of a chosen size are also supported.
* **Delete:** Remove pages using odd/even rules, every-Nth-page rules,
  custom ranges (`e.g. 1, 3, 5-8`) or complex patterns.
* **Extract:** Extract a subset of pages into a new PDF using the same
  powerful selection rules.
* **Split:** Divide a large PDF into smaller files by page count or custom
  ranges.
* **Thumbnail Reordering:** Drag thumbnails in the Pages panel to reorder
  the document directly (undoable).

### 3. Annotation & Content Editing
* **Text Markup:** Highlight, underline, strikethrough and squiggly marks
  follow the selected words.
* **Sticky Notes, Freehand & Shapes:** Add notes, freehand ink and
  rectangle annotations with configurable color and line width.
* **Stamps & Signatures:** 14 standard rubber stamps plus reusable custom
  image and text stamps. Use **Add image…** to import a PNG/JPG, or
  **Add text…** to generate a bordered text stamp; **Remove** deletes it
  from the personal stamp library.
  Signature and general image insertion are also available.
* **Redaction:** Permanently remove sensitive content (with confirmation).
* **Watermarks:** Apply text or image watermarks with opacity, rotation and
  page-range control.
* **Annotation Management:** List and remove annotations per page; every
  annotation step is undoable.

### 4. Search & Data Extraction
* **File Search:** Find PDF files by name across folders and subfolders.
* **In-Document Search (`Ctrl+F`):** Live search panel listing every match
  with context; clicking a result jumps to the page and highlights it.
* **Deep Content Search:** Search the text inside all PDF files in a folder
  and its subfolders, with contextual previews, per-keyword/source filters,
  CSV export and a printable HTML report. Open results at their source pages.
* **Selected Search Pages:** Print or extract selected in-document search pages,
  or send selected pages to Designer without re-entering page numbers.
* **Barcode / QR Code:** Read barcodes and QR codes from one PDF or a whole
  folder at configurable DPI.
* **Extract Text by Position:** Draw a rectangle on a page, then extract the
  text from that region across all pages to Excel or text.

### 5. Batch Processing & Conversion
* **Office to PDF:** Batch convert Word, Excel and PowerPoint files.
  (LibreOffice on macOS, Microsoft Office on Windows.)
* **PostScript to PDF:** Batch convert `.ps` / `.eps` files via Ghostscript.
* **TXT to PDF:** Batch convert text files into individual PDFs or one
  combined document.
* **PDF to Word:** Convert the open PDF into an editable `.docx`.
* **Batch Print:** Print multiple PDFs with printer, paper, orientation,
  margins, copies and duplex settings.
* **Add Banner Sheet:** In **Print PDF**, **Batch Print** or **Direct Print AFP**,
  tick this option to print a summary before each collated copy. The summary
  shows the file name, submission time, source pages and final print settings.
  Pressing **Print** saves the current choice for all three print tools.
  It uses the body paper and tray. With duplex, the banner back stays blank
  and the first body page starts on a fresh sheet. Choose an explicit **Two-sided**
  setting if the driver cannot report its default. Use one page per side and
  keep blank sides enabled in the printer driver for this layout.
* **Print paper safety:** Single and Batch Print distinguish PDF size from output
  paper. Unsupported or uncertain paper requires confirmation; identical batch
  cases can share a temporary choice. **Printer settings** preserves the driver's
  configured paper, not detected tray stock. Fit uses the live printable area;
  changed driver geometry requires confirmation. Actual Size / Custom Scale keep
  your chosen scale and can intentionally exceed the paper. Non-full-page margins
  are applied once. Driver/DFE stock substitution still requires a physical proof.
* **PDF Overlay:** Batch overlay a template PDF onto all target files.

### 6. Utilities & Tools
* **Merge PDFs:** Use a dedicated workbench tab to arrange sources, select pages,
  preview and combine them. Open the merged PDF or send it directly to Designer;
  the PDF tool sidebar remains available.
* **PDF Ruler:** Measure page distances in mm/cm with zoom-independent results,
  short dimension ticks and a generous endpoint drag area. Drag and release to
  measure, or click two points. Endpoint drags preserve the grab offset;
  hold Shift for horizontal/vertical alignment. Activating Measure
  shows top/left paper rulers with cursor markers and a reference page; rulers
  follow zoom, scrolling and page rotation, and disappear when leaving the tool.
  Ruler coordinates start at the displayed page's top-left. They show paper size;
  calibrated distances remain on measurement lines. Rulers are not saved to PDF.
  Drag from the top/left ruler to add horizontal/vertical reference guides.
  Alt+drag moves an existing guide; drop outside the page to remove it, or press
  Esc to cancel. Right-click a guide to set its exact position or remove it.
  Click the ruler corner or right-click a ruler to show/hide guides, clear the
  page, or toggle snapping. Measurement endpoints snap within 8 screen pixels
  to guides/page edges; hold Alt to bypass snapping and Shift to constrain axes.
  Guides remain in the current workspace and are cleared on document reload;
  they are never written to PDF or added to PDF Undo/Redo history.
  Calibrate page scale and save measurement lines as PDF annotations.
* **Inspector / Preflight:** Check fonts, images, page boxes and production
  warnings; jump to affected pages and export findings.
* **Merge CSV/Excel:** Merge data from many spreadsheet files into one
  master file.
* **PDF Compression:** Reduce file sizes with several compression levels.
* **Page Count Report:** Generate an Excel report for all PDFs in a folder.

### 7. Security
* **Encrypt PDF:** Protect files with AES-256 password encryption and
  granular permissions.
* **Decrypt PDF:** Remove password protection.

## Editing Model

Edits such as deleting, inserting, rotating, annotating or reordering pages
are performed on a working copy. Use `File → Save` (`Ctrl+S`) or `Save As`
to make changes permanent. Every edit can be undone (`Ctrl+Z`) or redone
(`Ctrl+Y`); the Edit → Undo History window jumps to any earlier state.

## Support

For questions, bug reports, or technical support, please contact Andy Leung
at: **andy846@gmail.com**

---

Thank you for using PDFDocuEdit Pro!
""".replace("__APP_VERSION__", APP_VERSION)


class ReadmeDialog(ToolDialog):
    def __init__(self, parent=None):
        super().__init__("README", "readme", parent)
        self.resize(860, 640)
        self.text_edit = QTextEdit()
        self.text_edit.setPlainText(README_CONTENT)
        self.text_edit.setReadOnly(True)
        layout = QVBoxLayout()
        layout.addWidget(self.text_edit)
        self._root.addLayout(layout)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        self._root.addWidget(buttons)
