# Document Designer implementation and acceptance

This development work uses the released v3.34.0 source `bf3c55e7bb6472b6665af68b50d221a1686d8dfe` as the baseline. The audit documents the execution paths, reuse boundaries and existing options. [Source audit](document_designer_audit.md)

## Changes and expected equivalence

| Change | Original behaviour and evidence | Candidate behaviour | Verification |
|---|---|---|---|
| Template Print Plan | A media-enabled generation built the same full plan twice, then built a one-record plan for artwork. Reproduction counted two equal record-count plans in one authorised generation. | Reuse the full plan in media reporting, assembly and drawing. Capture the first record's fixed physical pattern once for drawing. | Compare page order, source mapping, blanks, sheet counts, paper stock and split membership. Independent review and the existing sequence and barcode plan checks still run. |
| Record Preview | A two-object page generated the page context five times when requested with glyph and rule details. | Generate the page context once. Reuse the selections actually painted for glyph and rule detail. | Assert one context calculation, unchanged text, visibility and glyph report. Compare sampled preview rasters from the same synthetic records. |
| Template and Overlay rendering | Template barcode artwork and mark bookkeeping could resolve the same object twice. Overlay chose and checked an object, then resolved it again while drawing. | Carry the selected value through drawing and mark creation in the same render pass. Keep separate preflight, mark audit fields and independent final-output decoding. | Use real Code 128, QR and I25 fixtures. Compare exact decoded payloads, quiet-zone geometry, object scope, record and sheet markers. |
| Shrink to fit | Actual text generation rejected a text box that overflowed. Design mode clipped its placeholder and showed an issue. | Opt in for each text object in the existing inspector. The configured size is tried first, followed by a fitted size bounded by the selected minimum. Review records the actual size by output page and blocks any opted-in box that still cannot fit. | Compare strict output for unchanged projects. Exercise long and multiline values, CJK fallback, rotated Overlay, selection, undo, preview, saved projects, review and generated PDF. |

The principal implementation paths are [template generation](../../composition/production/generator.py), [shared drawing and text layout](../../composition/engine/renderer.py), [overlay rendering](../../composition/overlay/renderer.py) and [production review](../../composition/review/service.py). Source identity, authorization, independent decoding, reconciliation and atomic publication remain separate stages. The review and barcode context builders still validate their own data. No production cache is shared across independently checked jobs.

## Benchmark evidence

Run [`scripts/benchmark_designer.py`](../../scripts/benchmark_designer.py) with `.venv-dev` from the D-drive checkout. Pass matching `--source`, `--commit`, `--output`, `--records`, `--cases` and `--repeat` values for the frozen release and candidate. Use a fresh output directory for each source and `--resume` to add missing repetitions. Compare using `--compare <before> <after> --output <report-directory>`. Use the recorded synthetic inputs with `--preview-from` for separate preview worker timings. Add the canonical Ghostscript `bin` directory to the process `PATH` for the PostScript workload.

The completed Windows A/B used 24 runs for each source. The 1,000 and 10,000 cases show median Generate seconds from three runs. The 50,000 cases show one complete pair, including independent output checks. Some first-pass runs overlapped and are included in the recorded timing ranges.

| Workload | Records / envelopes | v3.34.0 | Candidate | Change |
|---|---:|---:|---:|---:|
| Single-page PDF | 1,000 | 4.00 s | 4.08 s | +2.0% |
| Single-page PDF | 10,000 | 37.52 s | 36.89 s | −1.7% |
| Single-page PDF | 50,000 | 174.76 s | 178.46 s | +2.1% |
| Mixed duplex PDF + PostScript | 1,000 | 123.85 s | 123.10 s | −0.6% |
| Mixed duplex PDF + JDF | 10,000 | 591.22 s | 582.41 s | −1.5% |
| Mixed duplex PDF + JDF | 50,000 | 2,862.84 s | 2,896.52 s | +1.2% |
| Variable-length Overlay | 1,000 | 18.77 s | 19.11 s | +1.8% |
| Variable-length Overlay | 10,000 | 181.25 s | 176.41 s | −2.7% |
| Variable-length Overlay | 50,000 | 887.54 s | 890.81 s | +0.4% |
| Generated sequences | 1,000 | 1.94 s | 1.80 s | −7.2% |

The evidence confirms less repeated work. It does not establish a consistent production speedup. For the 1,000-record PostScript workload, the three-run generation ranges overlap at 123.52–162.26 s before and 122.48–198.94 s after. The six-record detailed trace recorded 5 → 3 Print Plan calls and 180 → 156 rule resolutions in Generate, with 24 matching independently decoded barcodes. The focused preview test recorded 5 → 1 context calculations, and the Overlay test recorded 2 → 1 selections. All 12 before/after preview raster samples matched. The preview probe measures the raster worker, with no claim about GUI event-loop latency.

All 10 workload/size comparisons passed for page geometry, extracted text and its positions, selected rendered pixels at 144 DPI, output membership, paper/source maps, barcode payloads and JDF semantics where applicable. Each edition generated 639,328 pages and independently decoded 442,664 barcodes over the matrix. The 50,000-record duplex case produced 200,000 pages, 100,000 sheets, 50,000 inserted blanks and 200,000 exact barcode decodes on each edition. The 50,000-envelope Overlay had 133,332 output pages, 66,666 sheets, 16,667 blanks and 66,666 exact barcode decodes in each edition.

A separate Ghostscript re-interpretation of both PostScript parts in the second 1,000-record trial matched text and geometry on all 4,000 pages. All 16 raster samples at 144 DPI matched. The production runs also matched the PostScript paper-selection reports. The interpreter evidence and logs are under `build/probes/ddbench/ps-appearance/`.

In the 50,000-record duplex pair, composer peak working set was about 218 → 218 MiB, sampled temporary disk use was 1.56 → 1.56 GiB, and PDF output bytes were 738,332,146 → 738,379,980. PDF byte identity varies with generated resource IDs and metadata. Review, assembly, native process memory, and individual phase measurements are available in the full results. Rendering and independent barcode QC accounted for most of this workload. Chunk save took about 12 seconds on each side. The audit therefore retains current chunk sizing, source resource checks, and independent decoding. The mixed-font fixture emitted MuPDF `Index bounds` diagnostics on both editions. The reported equivalence covers the checks above, including sampled visual comparisons.

An additional 1,000-envelope Overlay generation with 250, 500 and 750 page chunks took 14.47 s, 13.66 s and 13.94 s respectively. Chunk saves fell from 11 to 6 to 4. Sampled temporary disk use stayed within 13.0–13.2 MiB. All page, sample raster and control-barcode checks matched. This single sweep supports keeping the 500-page default. Reproduce it with `--chunk-size` and a fresh result directory for each value.

The tested candidate is recorded in `build/probes/ddbench/candidate-source-id.txt`, with content hashes for the modified production files in `candidate-source-manifest.txt`. See `before/matrix.json`, `after/matrix.json`, `parity-final/comparison.json` and `preview/` in that folder for full timings, run ranges and output evidence. The benchmark uses only synthetic inputs.

The Windows regression ran 19 modules with 307 tests passing. The targeted rerun checked the final text layout, inspector, review and reuse tests, including mixed CJK and Latin text with a per-character repair font. All 37 passed. Nine selected UI tests also passed with the native Windows Qt plugin, including rapid editing and rejecting superseded preview results. These runs include overlapping tests. Ruff, source verification and the Git difference check passed.

## Owner UAT

1. Open a copy of an existing project. Preview and review it with **Shrink to fit** off. Compare the PDF with its current production reference, including unchanged text, fonts, placement and sheet counts.
2. In the object inspector, select one ordinary text object and enable **Text layout → Shrink to fit**. Use a long name or address with mixed Chinese and English. In Record Preview, check the reported point size, text completeness, fallback font and alignment. Switch records and confirm each value is measured independently. Save, reopen and test Undo and Redo on a copy.
3. Set a minimum at which the long value cannot fit. Check that Production Review identifies the record, page and object and stops the job before publishing. Reduce the minimum or enlarge the box, then run a fresh review. The Summary and each affected Paper sheets row report the fitted size. Confirm the final PDF matches the approved preview.
4. Run one variable-length PDF Overlay and one duplex, multi-stock Mail Merge. Compare blank backs, envelope totals, source page links, media stock counts, part sizes and exact barcode payloads. Inspect the correct PDF/JDF or PDF/PostScript pairs. Record printer tray, stock, duplex and inserter tests separately.

An enabled text fitting setting requires this development build or a later build that supports the field. The editor keeps existing default project files compatible when the setting is off. Fonts smaller than 6 pt can keep their original settings. Shrink to fit starts at 6 pt so an operator can set a readable lower bound. If the chosen size or geometry changes, approval must be renewed.
