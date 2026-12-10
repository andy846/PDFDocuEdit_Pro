# Release Validation — v3.34.0

Windows x64 Managed update only. See the [release notes](RELEASE_NOTES_3.34.0.md).

| Check | Result |
|---|---|
| Owner feature acceptance | Owner confirmed hands-on testing passed on 2026-12-10 Hong Kong time |
| Source and public tag | `bf3c55e7bb6472b6665af68b50d221a1686d8dfe` |
| Windows regression | Local isolated regression passed 3,939 tests, with 5 skipped across 249 modules. GitHub Actions was skipped at the owner's request |
| AFP runtime | Verified the frozen runtime at `f64502401746f63fd540957ddb893f0e5e44bd56` |
| Native build | Windows x64 frozen candidate passed the isolated login-shell and worker admission checks |
| Original Launcher | Signed `3.0.3 → 3.33.0 → 3.34.0` upgrade passed with the original Launcher and settings preserved |
| Account Launcher | Signed direct `3.33.0 → 3.34.0` upgrade passed with the existing Launcher and settings preserved |
| Signed candidate account | Opened a synthetic PDF through the isolated signed Launcher deployment with the existing Windows account approval |
| Public updater | Verified all 10 attachment names, sizes and digests. The application updater found both signed routes and verified the complete account ZIP. An independent Windows HTTPS download verified the complete legacy ZIP against the same signed digest |
| Other distribution packages | Outside scope. The macOS updater may report that this release has no package for it |
| Strict Merge on SMB | Local replacement and alias checks passed. Real SMB remains unverified |

The initial parallel run recorded worker timeouts and native interruptions. All 21 affected modules passed isolated rechecks on the same frozen source. The initial and recheck logs and JUnit records are retained locally.

The first GitHub lookup after draft creation returned no result. Upload resumed on the same draft once it was discoverable at the reviewed source.

The final publication and updater checks passed after retrying transient GitHub and HTTPS errors.

## Publication

[GitHub release v3.34.0](https://github.com/andy846/PDFDocuEdit_Pro/releases/tag/v3.34.0) is public and marked latest.

| Phase | Hong Kong time | Elapsed from prior phase |
|---|---|---|
| Source frozen | 2026-12-10 22:51:44 | — |
| Build inputs verified | 2026-12-10 23:19:06 | 0:27:22 |
| Final local regression | 2026-12-10 23:34:47 | 0:15:41 |
| Windows candidate verified | 2026-12-10 23:38:11 | 0:03:24 |
| Windows update signed | 2026-12-10 23:38:21 | 0:00:10 |
| Both Launcher upgrades verified and main synchronized | 2026-12-10 23:42:23 | 0:04:02 |
| Draft attachments verified | 2026-12-10 23:47:17 | 0:04:54 |
| Signed candidate account verified | 2026-12-10 23:51:22 | 0:04:04 |
| Public release | 2026-12-10 23:51:36 | 0:00:14 |

Source fingerprint `b3ab3f007c05421203dd41220da8f6ab741877ec8706b8b53d083d8bf74e6f2f`. Signed index SHA-256 `4223f8492be74ae08072516057a706ec5542eb612cfab751932c1c3679b88594`.

| Windows x64 update | Bytes | SHA-256 |
|---|---:|---|
| [Legacy Launcher](https://github.com/andy846/PDFDocuEdit_Pro/releases/download/v3.34.0/PDFDocuEdit-Pro-v3.34.0-Update-Windows-x64.zip) | 424,485,895 | `050172c3b86337541953d2b2fade6ac09e833cdf623e349e9500ecd2e9162e3c` |
| [Account Launcher](https://github.com/andy846/PDFDocuEdit_Pro/releases/download/v3.34.0/PDFDocuEdit-Pro-v3.34.0-Update-Windows-x64-Private.zip) | 424,485,895 | `050172c3b86337541953d2b2fade6ac09e833cdf623e349e9500ecd2e9162e3c` |

Local evidence is retained in `build/probes/release-v3.34.0/`.
