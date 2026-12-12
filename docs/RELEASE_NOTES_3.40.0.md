# PDFDocuEdit Pro v3.40.0

This release contains the Windows x64 Managed update. Use **Check for Updates** from your existing installation. The update includes signed entry points for the original Windows Launcher and the account-enabled Windows Launcher. A macOS installation checking this release may report that no Mac update is available.

## AFP Studio

- Open AFP Studio from its new welcome page. The redesigned title bar leaves more room for preview.
- Use **AFP Organizer…** to reorder Page Groups, extract complete Documents, merge two files or inspect copy ranges and trays. For eligible simplex Documents, resolve conflicting Medium Map names in the second AFP and review the new names.
- Use **Resource Manager…** with two AFP tabs to replace a supported, same-name resource. Review CALL TRAY changes, positioned-text Overlays and Page Segments, or an embedded TrueType face whose used glyphs and metrics can be verified.
- **Save AFP bundle…** creates a derived AFP, an Excel mapping and a verification record. Check the job on the target device before production use. Supported layouts and operator steps are listed in the [AFP engineering guide](AFP_NATIVE_ENGINEERING.md).
- The bundled AFP worker uses [AFP Production Studio source d0cb525](https://github.com/andy846/AFP-Production-Studio/commit/d0cb525e1c2327015f6b250f1c29da65120da522).

## Document Designer

- Use **Text layout → Shrink to fit** for individual text objects and set a minimum font size. Production Review records fitted sizes and identifies text that still overflows.
- Record Preview, Mail Merge and PDF Overlay reuse calculations within the same job. [Implementation and output comparisons](validation/document_designer_implementation.md)
