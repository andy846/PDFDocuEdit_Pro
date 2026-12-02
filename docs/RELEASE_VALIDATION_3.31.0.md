# Release Validation — v3.31.0

Windows x64 Managed update release. See the [unified release guide](UNIFIED_RELEASE.md) and [release notes](RELEASE_NOTES_3.31.0.md). This `main` record includes verification completed after source freeze.

| Check | Result |
|---|---|
| Owner Banner Sheet acceptance | Owner confirmed practical testing passed on 2026-12-02 Hong Kong time |
| Source and tag | `480ec681347a6cb29f7870a008dbafb0f4c5e0ef` on `main`. The public tag points to the same commit |
| Windows regression | GitHub Actions was skipped at the owner's request. Local isolated regression on the frozen SHA passed 3,842 tests, with 5 skipped across 247 modules |
| Windows packaging | Native Windows x64 candidate and pinned AFP runtime built locally. The frozen login shell and worker admission checks used an isolated application profile requiring reauthentication. The existing real Windows approval was preserved |
| Original Windows Launcher | Signed `3.0.3 → 3.30.0 → 3.31.0` upgrades passed. Launcher hash and settings were preserved |
| Account Windows Launcher | Signed direct `3.30.0 → 3.31.0` upgrade passed. Launcher hash and settings were preserved |
| Account on the signed candidate | The isolated deployment started through Launcher and opened a synthetic PDF using the existing approved account |
| Public update routes | All 10 attachment names, sizes and digests matched. Both public manifest signatures and ZIP links verified. The existing update client, on the same Python 3.12.10 runtime used for the build, discovered both routes and downloaded and verified the complete ZIP |
| macOS, Windows installer and portable | Outside scope. macOS update checks may report no package on this release |
| Physical printer scope | The owner confirmed feature testing. No printer model or device-level tray and duplex evidence was recorded with this candidate |

The first run recorded native or environment failures in `tests/composition/test_pdf_overlay_ui.py`, `tests/test_p4_ui.py`. Initial logs and complete clean rechecks are retained alongside the aggregated results.

The first public update-client check in the development Python environment encountered a TLS issuer error. The same updater code passed on the candidate build interpreter with standard certificate validation.

## Publication

[GitHub release v3.31.0](https://github.com/andy846/PDFDocuEdit_Pro/releases/tag/v3.31.0) is public and marked latest.

| Phase | Hong Kong time | Elapsed |
|---|---|---|
| Source frozen | 2026-12-02 12:19:10 | — |
| Build inputs verified | 2026-12-02 12:43:24 | 0:24:14 |
| Local full regression completed | 2026-12-02 12:43:05 | 0:23:09 |
| Windows packaging and frozen admission checks verified | 2026-12-02 12:46:02 | 0:02:38 |
| Windows update manifests and index signed | 2026-12-02 12:46:09 | 0:00:07 |
| Both Launcher upgrades verified and main synchronized | 2026-12-02 12:49:44 | 0:03:35 |
| Draft attachments verified | 2026-12-02 12:52:30 | 0:02:46 |
| Exact signed account result recorded | 2026-12-02 12:52:51 | — |
| Public release | 2026-12-02 12:53:02 | 0:00:11 |

Source fingerprint `83f02b7c3fd0360766cc9b87207aa2dd53961c41e00a5b97411793ae4af5c2a0`. Signed index SHA-256 `2b510e698faf8dc3fceca23c9741842262263b190976e0d385ba9a3ef468e956`.

| Windows x64 update | Bytes | SHA-256 |
|---|---:|---|
| [Legacy Launcher](https://github.com/andy846/PDFDocuEdit_Pro/releases/download/v3.31.0/PDFDocuEdit-Pro-v3.31.0-Update-Windows-x64.zip) | 424,387,435 | `1ef11e434feb40e029823082c832ae491f034a5358424f2c6db04c22256e7bd3` |
| [Account Launcher](https://github.com/andy846/PDFDocuEdit_Pro/releases/download/v3.31.0/PDFDocuEdit-Pro-v3.31.0-Update-Windows-x64-Private.zip) | 424,387,435 | `1ef11e434feb40e029823082c832ae491f034a5358424f2c6db04c22256e7bd3` |

Use **Check for Updates** from an existing Windows Managed installation. Local evidence is retained in `build/probes/release-v3.31.0/`; original Launcher evidence is in `build/probes/331qa/result.json`.
