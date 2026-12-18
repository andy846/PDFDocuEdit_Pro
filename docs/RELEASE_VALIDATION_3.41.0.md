# Release validation for v3.41.0

The owner confirmed hands-on feature testing. GitHub CI was skipped as requested. The Windows x64 Managed update used local release validation. [Release notes](RELEASE_NOTES_3.41.0.md)

| Check | Result |
| --- | --- |
| Frozen source and public tag | `d7fc502e8fc20edf1e4ffb9b8d6bd23b0c6098ce` |
| AFP runtime | `d0cb525e1c2327015f6b250f1c29da65120da522`. Reused the pinned and verified worker |
| Windows regression | 3,996 passed, 5 skipped across 253 isolated modules |
| Native package | Isolated freeze and login-shell checks passed. Unauthenticated workers were denied |
| Original Launcher | Signed 3.0.3 → 3.40.0 → 3.41.0. Launcher hash and settings preserved |
| Account Launcher | Signed direct 3.40.0 → 3.41.0. Launcher hash and settings preserved |
| Signed candidate account | Existing approved account opened a synthetic PDF from the signed candidate |
| Public update | Both manifests, signatures, complete archive contents and 10 remote attachment digests verified |
| Canon PRISMA and device output | Device acceptance pending |
| macOS, Installer and Portable | Outside this Windows update scope |

GitHub published [v3.41.0](https://github.com/andy846/PDFDocuEdit_Pro/releases/tag/v3.41.0) as latest at 2026-12-18 13:32:12 Hong Kong time.

| Stage | End time in Hong Kong | Elapsed since previous milestone |
| --- | --- | --- |
| Source freeze | 2026-12-18 12:05:19 | — |
| Build inputs | 2026-12-18 12:06:31 | 0:01:13 |
| Local regression | 2026-12-18 12:20:42 | 0:14:11 |
| Frozen candidate | 2026-12-18 12:23:19 | 0:02:37 |
| Signing | 2026-12-18 12:23:28 | 0:00:09 |
| Launcher checks and main sync | 2026-12-18 12:25:43 | 0:02:15 |
| Draft verification | 2026-12-18 13:31:57 | 1:06:14 |
| Signed account acceptance | 2026-12-18 13:32:01 | 0:00:04 |
| Public release | 2026-12-18 13:32:12 | 0:00:10 |

| Managed update | Bytes | SHA-256 |
| --- | --- | --- |
| [PDFDocuEdit-Pro-v3.41.0-Update-Windows-x64.zip](https://github.com/andy846/PDFDocuEdit_Pro/releases/download/v3.41.0/PDFDocuEdit-Pro-v3.41.0-Update-Windows-x64.zip) | 381,589,146 | `575e0c5a5027f005d78beaebf047869723fa76aec9f422000cb872b9cf41b281` |
| [PDFDocuEdit-Pro-v3.41.0-Update-Windows-x64-Private.zip](https://github.com/andy846/PDFDocuEdit_Pro/releases/download/v3.41.0/PDFDocuEdit-Pro-v3.41.0-Update-Windows-x64-Private.zip) | 381,589,146 | `575e0c5a5027f005d78beaebf047869723fa76aec9f422000cb872b9cf41b281` |

Source fingerprint `8314bed73e5b8c24ec1bd433465726e9239870a010ca323b41b97c2b5d656b4c`.
Signed release index SHA-256 `8093a9c7ca7120e7c8cd9f1b0ab42b62908d05540a720823711a6688dfb552a2`.

The PDF UI module encountered a native access violation during the first run. The updater module encountered a Windows access-denied error during a temporary-directory rename. Both modules passed in fresh isolated processes on the same frozen source. The initial results and both rechecks are retained.

GitHub returned the new draft URL before the release appeared in the authenticated list. Upload resumed against the same draft after its tag and source SHA were verified.

The first live Python updater probe encountered an issuer certificate error. Windows Schannel verified HTTPS transport and the current updater's manifest validator verified both route signatures. A subsequent updater probe using the normal trust settings detected both live routes.

Local receipts are under `build/probes/release-v3.41.0/`.
