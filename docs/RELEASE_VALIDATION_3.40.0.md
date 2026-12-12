# Release validation for v3.40.0

The owner confirmed hands-on feature testing on 2026-12-13 Hong Kong time. GitHub CI was skipped as requested. The Windows x64 Managed update used local release validation. [Release notes](RELEASE_NOTES_3.40.0.md)

| Check | Result |
| --- | --- |
| Frozen source and public tag | `43f157af78984f5063b7cf53f6ecafa6701c95d3` |
| AFP runtime | `d0cb525e1c2327015f6b250f1c29da65120da522`. Independent engine regression passed 87 tests |
| Windows regression | 3,995 passed, 5 skipped across 253 isolated modules |
| Native package | Isolated freeze and login-shell checks passed. Unauthenticated workers were denied |
| Original Launcher | Signed 3.0.3 → 3.34.0 → 3.40.0. Launcher hash and settings preserved |
| Account Launcher | Signed direct 3.34.0 → 3.40.0. Launcher hash and settings preserved |
| Signed candidate account | Existing approved account opened a synthetic PDF from the signed candidate |
| Public update | Both manifests, signatures, complete archive contents and 10 remote attachment digests verified |
| Canon PRISMA and device output | Device acceptance pending |
| macOS, Installer and Portable | Outside this Windows update scope |

GitHub published [v3.40.0](https://github.com/andy846/PDFDocuEdit_Pro/releases/tag/v3.40.0) as latest at 2026-12-13 03:33:33 Hong Kong time.

| Stage | End time in Hong Kong | Elapsed since previous milestone |
| --- | --- | --- |
| Source freeze | 2026-12-13 03:09:55 | — |
| Build inputs | 2026-12-13 03:10:43 | 0:00:48 |
| Local regression | 2026-12-13 03:26:23 | 0:15:41 |
| Frozen candidate | 2026-12-13 03:29:04 | 0:02:41 |
| Signing | 2026-12-13 03:29:16 | 0:00:12 |
| Launcher checks and main sync | 2026-12-13 03:30:14 | 0:00:58 |
| Draft verification | 2026-12-13 03:33:19 | 0:03:05 |
| Signed account acceptance | 2026-12-13 03:33:21 | 0:00:02 |
| Public release | 2026-12-13 03:33:33 | 0:00:11 |

| Managed update | Bytes | SHA-256 |
| --- | --- | --- |
| [PDFDocuEdit-Pro-v3.40.0-Update-Windows-x64.zip](https://github.com/andy846/PDFDocuEdit_Pro/releases/download/v3.40.0/PDFDocuEdit-Pro-v3.40.0-Update-Windows-x64.zip) | 381,583,154 | `c8bdfd4000f2113d98a8c67b20a934f5b1f2d1b3f6a16ab547b0537d8fe1e47e` |
| [PDFDocuEdit-Pro-v3.40.0-Update-Windows-x64-Private.zip](https://github.com/andy846/PDFDocuEdit_Pro/releases/download/v3.40.0/PDFDocuEdit-Pro-v3.40.0-Update-Windows-x64-Private.zip) | 381,583,154 | `c8bdfd4000f2113d98a8c67b20a934f5b1f2d1b3f6a16ab547b0537d8fe1e47e` |

Source fingerprint `cfc31f9d76dccd2a3ac87d5e39879d39344cecb357413310f2186b184539b3ad`.
Signed release index SHA-256 `2c5836d81d5ae5f3c78b7ca0ba2f32d42abb3de08381cf6f2a8761e496b38a68`.

The initial run had 2 interrupted or failed modules. The retained same-source rechecks passed.

Local receipts are under `build/probes/release-v3.40.0/`.
