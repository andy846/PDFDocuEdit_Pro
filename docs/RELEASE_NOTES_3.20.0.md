# v3.20.0 Windows integration candidate

AFP Studio joins PDF Workspace and Document Designer as a separate Windows
workspace. It has its own document tabs, shortcuts, search and background jobs.

- Open Standard or RDW AFP and inspect pages, groups, structured fields,
  resources, media and CALL TRAY. Choose external FormDefs in the open settings.
- Preview uses verified embedded TrueType outlines when available and can
  refine to 300 DPI. The findings panel identifies substitutions and omissions.
- Batch AFP Report writes an Excel summary by file. Batch conversion supports
  standalone lossless PDF and PDF plus Canon JDF with a validated press profile.
- The shared menu fix fits all choices in compact dropdowns. The workspace
  switcher preserves the PDF toolbar controls at existing window widths.

## Windows update preparation

The Windows updater requires a three-component version. Both existing update
routes use `3.20.0` and the same application payload. The application bundle
contains a separate AFP worker at `afp-runtime/AFPWorker.exe`. Its AFP engine
revision is pinned in `build_assets/afp_engine.json`. Use
`python -m scripts.build_afp_worker --help` for packaging and pass the built
`afp-runtime` directory with `--afp-runtime` to the Windows candidate builder.

Local candidate preparation and startup verification precede signed update
acceptance. Public distribution also requires the AFP licensing review described
in the [integration plan](AFP_INTEGRATION_MASTER_PLAN.md#122-授權). Canon JDF
qualification remains specific to the press, controller, media and print proof.
