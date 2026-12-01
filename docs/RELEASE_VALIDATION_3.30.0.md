# Release Validation — v3.30.0

Scope is Windows x64 Managed updates. The [unified release guide](UNIFIED_RELEASE.md) defines the gates. This `main` record includes results collected after source freeze. See the [release notes](RELEASE_NOTES_3.30.0.md).

| Check | Result |
|---|---|
| Owner feature UAT | Owner confirmed the development build passed on 2026-12-02 Hong Kong time |
| Source and tag | Windows built from `85a70d21868c7a257564a5831ccafd8557d44fbf` on `main`. The public tag points to the same commit |
| Windows release CI | [Run 46721205514](https://github.com/andy846/PDFDocuEdit_Pro/actions/runs/46721205514) passed. 3,833 tests passed and 3 skipped across 247 modules. Native packaging, the frozen account shell and unauthenticated worker rejection passed |
| Original Windows Launcher | Upgraded `3.0.3 → 3.21.0 → 3.30.0` using signed updates. The original Launcher binary and settings were preserved |
| Account Windows Launcher | Upgraded directly `3.21.0 → 3.30.0` using the signed account update. The original Launcher binary and settings were preserved |
| Signed candidate account | Launched through the isolated Windows Launcher, resumed an existing approved account and opened a synthetic PDF in PDF Workspace |
| Public update routes | Anonymous latest-release discovery, both signed Windows manifests and both ZIP download routes verified. All 10 remote attachment sizes and SHA-256 digests matched the signed files. The application updater also discovered the release through both routes and downloaded and verified the complete update archive |
| macOS, Windows installer and portable | Outside this release scope. A macOS updater that reads the latest release may report that an update is unavailable |
| Physical printer output | Not tested for this release |

The local AFP Workspace preflight hit the initial 120-second limit. The full AFP Workspace module passed on recheck with the standard per-module limit, with 30 tests in 166.95 seconds. The release CI ran the complete Windows suite independently.

The [initial candidate 46713671786](https://github.com/andy846/PDFDocuEdit_Pro/actions/runs/46713671786) on `b3528b8db0c952622fd808e3e49d034782b37e0c` failed `test_annotation_commands_registered` because its exact list omitted Batch Redaction Review. The revised test checks that the new command is present without a default shortcut and keeps all 20 existing shortcut assertions. The 17 annotation UI tests passed locally before the corrected commit was sent through the full Windows release workflow.

## Publication

[GitHub release v3.30.0](https://github.com/andy846/PDFDocuEdit_Pro/releases/tag/v3.30.0) is public and marked latest.

| Phase | Hong Kong time | Elapsed |
|---|---|---|
| Main sync verified and corrected CI dispatched | 2026-12-02 02:59:50 | — |
| Windows CI started | 2026-12-02 02:59:56 | — |
| Full isolated regression completed | 2026-12-02 03:38:55 | 0:37:38 |
| Windows package build and frozen admission checks completed | 2026-12-02 03:41:35 | 0:02:40 |
| Windows CI completed | 2026-12-02 03:42:07 | 0:42:11 |
| Candidate downloaded and verified | 2026-12-02 03:43:34 | 0:01:04 |
| Update manifests and index signed | 2026-12-02 03:43:40 | 0:00:06 |
| Original Launcher consecutive upgrades verified | 2026-12-02 03:44:14 | 0:00:34 |
| Draft attachments verified | 2026-12-02 03:46:35 | 0:02:21 |
| Account Launcher and signed application validated | 2026-12-02 03:46:54 | — |
| Public release | 2026-12-02 03:47:06 | 0:00:12 |

Source fingerprint `781c209cad9321a44f48248bc7e9bed46cdd7d3215cc286c1aefa787747be6a1`. Signed index SHA-256 `dd9d50193150f34cdcd920a75e3dfa614a766eba189041e528bcd878980e985a`.

| Windows x64 update | Bytes | SHA-256 |
|---|---:|---|
| [Account Launcher](https://github.com/andy846/PDFDocuEdit_Pro/releases/download/v3.30.0/PDFDocuEdit-Pro-v3.30.0-Update-Windows-x64-Private.zip) | 427,342,527 | `83b94c54adc918136c6e7374e0d9ebf08ffdd3edeee3df9c40ba50cfada451a5` |
| [Legacy Launcher](https://github.com/andy846/PDFDocuEdit_Pro/releases/download/v3.30.0/PDFDocuEdit-Pro-v3.30.0-Update-Windows-x64.zip) | 427,342,527 | `83b94c54adc918136c6e7374e0d9ebf08ffdd3edeee3df9c40ba50cfada451a5` |

Existing installations can use **Check for Updates**. The CI evidence, signed index, account check and public verification are retained locally in `build/probes/release-v3.30.0/`. The original Launcher acceptance result is in `build/probes/330qa/result.json`.
