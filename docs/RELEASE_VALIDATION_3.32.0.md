# Release Validation — v3.32.0

Windows x64 Managed update release. See the [unified release guide](UNIFIED_RELEASE.md) and [release notes](RELEASE_NOTES_3.32.0.md). This `main` record includes verification completed after source freeze.

| Check | Result |
|---|---|
| Owner feature acceptance | Owner confirmed practical testing passed on 2026-12-07 Hong Kong time |
| Source and tag | `88a2da68cae6f6af406c180d7d2b0ef97a8b1c82` on `main`. The public tag points to the same commit |
| Windows regression | GitHub Actions was skipped at the owner's request. Local isolated regression on the frozen SHA passed 3,856 tests, with 5 skipped across 247 modules |
| AFP engine regression | Frozen engine `f64502401746f63fd540957ddb893f0e5e44bd56`. Renderer and PDF export tests recorded 391 passed, 11 skipped and 3 expected failures. |
| Windows packaging | Native Windows x64 candidate and pinned AFP runtime built locally. The frozen login shell and worker admission checks used an isolated application profile requiring reauthentication. The existing real Windows approval was preserved |
| Original Windows Launcher | Signed `3.0.3 → 3.31.0 → 3.32.0` upgrades passed. Launcher hash and settings were preserved |
| Account Windows Launcher | Signed direct `3.31.0 → 3.32.0` upgrade passed. Launcher hash and settings were preserved |
| Account on the signed candidate | The isolated deployment started through Launcher and opened a synthetic PDF using the existing approved account |
| Public update routes | All 10 attachment names, sizes and digests matched. Both public manifest signatures and ZIP links verified. The existing update client, on the same Python 3.12.10 runtime used for the build, discovered both routes and downloaded and verified the complete ZIP |
| macOS, Windows installer and portable | Outside scope. macOS update checks may report no package on this release |
| Physical printer scope | The owner confirmed feature testing. No printer model or device-level tray and duplex evidence was recorded with this candidate |

The initial source freeze exposed a missing-font issue on Windows offscreen printers. After the font selection fix, the final candidate passed 34 focused offscreen checks, four native banner layout checks and the full isolated regression. The initial diagnostics are preserved in the local evidence.

The native-tool download encountered a TLS issuer error. The build reused the existing v3.0.3 native-tool archive after verifying its original signature and complete SHA-256. The local evidence includes both preparation logs.

## Publication

[GitHub release v3.32.0](https://github.com/andy846/PDFDocuEdit_Pro/releases/tag/v3.32.0) is public and marked latest.

| Phase | Hong Kong time | Elapsed |
|---|---|---|
| Source frozen | 2026-12-07 02:14:51 | — |
| Build inputs verified | 2026-12-07 02:15:39 | 0:00:48 |
| Local full regression completed | 2026-12-07 02:30:15 | 0:14:52 |
| Windows packaging and frozen admission checks verified | 2026-12-07 02:33:09 | 0:02:50 |
| Windows update manifests and index signed | 2026-12-07 02:33:16 | 0:00:07 |
| Both Launcher upgrades verified and main synchronized | 2026-12-07 02:34:36 | 0:01:20 |
| Draft attachments verified | 2026-12-07 02:38:49 | 0:04:13 |
| Exact signed account result recorded | 2026-12-07 02:38:59 | — |
| Public release | 2026-12-07 02:39:11 | 0:00:12 |

Source fingerprint `0ecfdf0f0b10004bbe3c6d0dbe52b5f18ddff6a5e86a268ea8338630823c4573`. Signed index SHA-256 `4f8fa81820ebf9df801658535ffdafa8e0aa3d3e19e0f99ad5007fc5f2f5e310`.

| Windows x64 update | Bytes | SHA-256 |
|---|---:|---|
| [Legacy Launcher](https://github.com/andy846/PDFDocuEdit_Pro/releases/download/v3.32.0/PDFDocuEdit-Pro-v3.32.0-Update-Windows-x64.zip) | 424,420,848 | `713eb79d88c73757c80709b0c132ec22c29b15aa015faf373f3dfbe493e0ede5` |
| [Account Launcher](https://github.com/andy846/PDFDocuEdit_Pro/releases/download/v3.32.0/PDFDocuEdit-Pro-v3.32.0-Update-Windows-x64-Private.zip) | 424,420,848 | `713eb79d88c73757c80709b0c132ec22c29b15aa015faf373f3dfbe493e0ede5` |

Use **Check for Updates** from an existing Windows Managed installation. Local evidence is retained in `build/probes/release-v3.32.0/`; original Launcher evidence is in `build/probes/332qa/result.json`.
