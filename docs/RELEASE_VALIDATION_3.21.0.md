# Release Validation — 3.21.0

Release process follows the [unified release guide](UNIFIED_RELEASE.md). Scope is Windows x64 Managed updates. The frozen tag records preparation state.

| Item | Status |
| --- | --- |
| Windows local 2.2 preview UAT | Owner confirmed on 2026-12-01 before the 3.21.0 version bump |
| Preview performance | Final packaged A/B passed 11 of 12 checks. The cold-start median in the 2,000-page scenario was 2.11 s versus 1.72 s, a 22.8% increase against the 15% target |
| Frozen source and Windows release CI | Pending |
| Windows signing and two Launcher upgrades | Pending |
| Login on the signed v3.21.0 candidate | Pending |
| Draft, public assets and update endpoints | Pending |
| macOS, Windows Installer and Portable | Outside this release scope |

The first two [Windows CI attempts](https://github.com/andy846/PDFDocuEdit_Pro/actions/runs/46489599268) on
`f66d477da48af2748824436fe9ded6bf522e072c` each failed during the first QtNetwork import after 16 multi-window tests.
Local Windows runs passed, including five fresh processes, a GC teardown probe and a Python 3.12.10 control.
The multi-window test now imports the entry point before creating its first QApplication, matching application startup.
The routing and teardown assertions remain in the release regression suite.
Both Windows workflows now use the same AFP preparation step so the general UI job runs AFP tests with the pinned worker environment.
