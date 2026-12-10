# PDFDocuEdit Pro v3.34.0

## Windows x64 Managed update

- **Extract Text Region** and Visual Workflow **Extract Regions** share page analysis across multiple regions. Each field keeps its existing text boundaries and cleaning rules.
- **OCR → Create searchable PDF** can skip pages that already have extractable text. The option starts off. OCR removes temporary page images as it runs and reports processed and skipped pages.
- **Merge PDFs → Advanced → Strict source verification** matches output sources to the content and page ranges reviewed in the workspace. If the source changes, generation stops and preserves any existing PDF. Saved strict merge lists require v3.34.0 or later.
- **Compare PDFs** better aligns large changed page ranges around insertions and deletions. The results mark uncertain pages as **Needs review** for manual pairing.
- **Advanced Page Organizer** avoids a duplicate rollback copy when applying a page plan.
- Office conversion verifies each new PDF before publication. Spreadsheet merge retains duplicate columns and long CSV identifiers. **Deep Search** reports missing barcode decoding and flags incomplete reports.

Existing Windows x64 Managed installations can use **Check for Updates**. This release includes the legacy and account Windows update routes. The macOS updater may report that this release has no package for it.
