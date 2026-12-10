# Release Validation — v3.33.0

Windows x64 Managed update release. See the [unified release guide](UNIFIED_RELEASE.md) and [release notes](RELEASE_NOTES_3.33.0.md). This `main` record includes verification completed after source freeze.

| Check | Result |
|---|---|
| Owner feature acceptance | Owner confirmed practical testing passed on 2026-12-10 Hong Kong time |
| Source and tag | `730d1378277373d6fca630aeca55c8884ade2e2e` on `main`. The public tag points to the same commit |
| Windows regression | GitHub Actions was skipped at the owner's request. Local isolated regression on the frozen SHA passed 3,871 tests, with 5 skipped across 248 modules |
| AFP engine regression | Reused the previously verified runtime at engine commit `f64502401746f63fd540957ddb893f0e5e44bd56`. The engine pin, runtime and notices are unchanged from v3.32.0. |
| Windows packaging | Native Windows x64 candidate built locally with the verified pinned AFP runtime. The frozen login shell and worker admission checks used an isolated application profile requiring reauthentication. The existing real Windows approval was preserved |
| Original Windows Launcher | Signed `3.0.3 → 3.32.0 → 3.33.0` upgrades passed. Launcher hash and settings were preserved |
| Account Windows Launcher | Signed direct `3.32.0 → 3.33.0` upgrade passed. Launcher hash and settings were preserved |
| Account on the signed candidate | The isolated deployment started through Launcher and opened a synthetic PDF using the existing approved account |
| Public update routes | All 10 attachment names, sizes and digests matched. Both public manifest signatures and ZIP links verified. The existing update client, on the same Python 3.12.10 runtime used for the build, discovered both routes and downloaded and verified the complete ZIP |
| macOS, Windows installer and portable | Outside scope. macOS update checks may report no package on this release |
| NAS performance scope | The 300,000-page local comparison and desktop PDF parity are documented. The 30-minute target on the original NAS corpus has no timed evidence |

The build reused the v3.0.3 native-tool archive after verifying its original signature and complete SHA-256. The new Deep Search worker was included in frozen admission checks.

Initial runs recorded restricted-environment AFP snapshot failures, a native Qt test interruption and a duplicate Batch Redaction icon. AFP and the interrupted module passed their isolated rechecks. The icon fix changed the candidate SHA, so the final run repeated all 248 modules on the new SHA. The first draft lookup failed immediately after creation. A later lookup found the same draft at the reviewed SHA, and upload resumed on that draft.

## Publication

[GitHub release v3.33.0](https://github.com/andy846/PDFDocuEdit_Pro/releases/tag/v3.33.0) is public and marked latest.

| Phase | Hong Kong time | Elapsed |
|---|---|---|
| Source frozen | 2026-12-10 11:40:32 | — |
| Build inputs verified | 2026-12-10 11:42:20 | 0:01:48 |
| Local full regression completed | 2026-12-10 11:54:22 | 0:13:50 |
| Windows packaging and frozen admission checks verified | 2026-12-10 11:57:31 | 0:03:00 |
| Windows update manifests and index signed | 2026-12-10 11:57:38 | 0:00:07 |
| Both Launcher upgrades verified and main synchronized | 2026-12-10 12:01:01 | 0:03:23 |
| Draft attachments verified | 2026-12-10 12:03:54 | 0:02:53 |
| Exact signed account result recorded | 2026-12-10 12:03:56 | — |
| Public release | 2026-12-10 12:04:08 | 0:00:12 |

Source fingerprint `2dd272fb73bc013a74cc55758ac59a36d89b677e356dd6bc50cfc5d4d3716a21`. Signed index SHA-256 `9dc3a80ad509383e8eb4a37bd8048c23eb1d6d02f6116d55b9db7513dbe07351`.

| Windows x64 update | Bytes | SHA-256 |
|---|---:|---|
| [Legacy Launcher](https://github.com/andy846/PDFDocuEdit_Pro/releases/download/v3.33.0/PDFDocuEdit-Pro-v3.33.0-Update-Windows-x64.zip) | 424,460,389 | `3c59ee28e9bdccccb42685c224bf464c862d0416e2971be4011a2fe76a11534b` |
| [Account Launcher](https://github.com/andy846/PDFDocuEdit_Pro/releases/download/v3.33.0/PDFDocuEdit-Pro-v3.33.0-Update-Windows-x64-Private.zip) | 424,460,389 | `3c59ee28e9bdccccb42685c224bf464c862d0416e2971be4011a2fe76a11534b` |

Use **Check for Updates** from an existing Windows Managed installation. Local evidence is retained in `build/probes/release-v3.33.0/`; original Launcher evidence is in `build/probes/333qa/result.json`.
