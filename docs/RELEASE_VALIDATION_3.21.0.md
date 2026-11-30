# Release Validation — 3.21.0

Release process follows the [unified release guide](UNIFIED_RELEASE.md). Scope is Windows x64 Managed updates. This record includes results collected after the tag was frozen.

| Item | Status |
| --- | --- |
| Windows local 2.2 preview UAT | Owner confirmed on 2026-12-01 before the 3.21.0 version bump |
| Preview performance | Final packaged A/B passed 11 of 12 checks. The cold-start median in the 2,000-page scenario was 2.11 s versus 1.72 s, a 22.8% increase against the 15% target |
| Frozen source | `6021bd6bd84a65da040f0ed557c507a80009e22e` on `main`, also the public tag commit |
| Windows release CI | [Run 46504006687](https://github.com/andy846/PDFDocuEdit_Pro/actions/runs/46504006687) passed. Across 245 modules, 3,811 tests passed and three macOS-native tests were skipped. Frozen account-shell, native packaging and unauthenticated worker checks passed |
| Original Windows Launcher | Passed `3.0.3 → 3.20.1 → 3.21.0` with signed updates, unchanged Launcher hash and preserved settings |
| Account Windows Launcher | Passed direct `3.20.1 → 3.21.0` with signed updates, unchanged Launcher hash and preserved settings |
| Account on the signed v3.21.0 candidate | Windows resumed an existing approved account on the signed build, opened PDF Workspace and displayed the synthetic acceptance PDF. The owner previously confirmed preview UAT. The signed-build check used the existing session without another password entry |
| Draft, public assets and update endpoints | All 10 attachment names, sizes and SHA-256 digests matched. Anonymous latest-release discovery, both manifest signatures and both public ZIP links were verified |
| macOS, Windows Installer and Portable | Outside this release scope |

The first two [Windows CI attempts](https://github.com/andy846/PDFDocuEdit_Pro/actions/runs/46489599268) on
`f66d477da48af2748824436fe9ded6bf522e072c` each failed during the first QtNetwork import after 16 multi-window tests.
Local Windows runs passed, including five fresh processes, a GC teardown probe and a Python 3.12.10 control.
The multi-window test now imports the entry point before creating its first QApplication, matching application startup.
The routing and teardown assertions remain in the release regression suite.
Both Windows workflows now use the same AFP preparation step. The original general UI job timed out because its AFP environment was absent. The two affected modules passed all 13 tests with the pinned runtime locally, and both were included in the passing release run.

## Publication and hashes

[GitHub release v3.21.0](https://github.com/andy846/PDFDocuEdit_Pro/releases/tag/v3.21.0) became the latest public release on 2026-12-01 at 05:01:15 Hong Kong time.

- Source fingerprint `b0cd6d516a025879505604919e45c5d40ae0a68726fbb6d7b08fef86840e942a`.
- Signed release index SHA-256 `597564e4635d72fa179ecab6d6b0467d3705561fa681ad6a471dfb5734ee3996`.
- Both Windows update ZIPs have SHA-256 `4344ae6da0cfe154f53fe152e53b62187fb282b3b31c33713875cfc21639192b` and size 427,284,602 bytes.

| Phase | Hong Kong time on 2026-12-01 |
| --- | --- |
| Corrected Windows CI dispatched | 04:14:46 |
| CI and frozen packaging success observed | 04:56:15 |
| Artifact downloaded and verified | 04:57:08 |
| Windows updates signed | 04:57:13 |
| Original Launcher upgrades verified | 04:57:47 |
| Account Launcher direct upgrade and Workspace observed | By 05:01:02 |
| Draft attachments verified | 05:00:37 |
| Public release | 05:01:15 |

The CI report, signed index, Launcher tests, account observation and public endpoint verification are retained in `build/probes/release-v3.21.0/`. The original Launcher recheck is in `build/probes/3210qa/result.json`.

## Windows downloads

Use **Check for Updates** in an existing Windows Managed Launcher. Manual downloads are available for the [account Launcher](https://github.com/andy846/PDFDocuEdit_Pro/releases/download/v3.21.0/PDFDocuEdit-Pro-v3.21.0-Update-Windows-x64-Private.zip) and the [legacy Launcher](https://github.com/andy846/PDFDocuEdit_Pro/releases/download/v3.21.0/PDFDocuEdit-Pro-v3.21.0-Update-Windows-x64.zip).
