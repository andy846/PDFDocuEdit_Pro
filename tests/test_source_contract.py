from __future__ import annotations

from pathlib import Path

from core.resources import APP_VERSION, COPYRIGHT_NOTICE

ROOT = Path(__file__).resolve().parent.parent
ACTIVE = [
    ROOT / "main.py",
    ROOT / "PDFdocuEdit_Pro.py",
    ROOT / "core",
    ROOT / "dialogs",
    ROOT / "ui",
    ROOT / "styles",
    ROOT / "composition",
    ROOT / "afp",
]
FORBIDDEN = (
    "PyQt5",
    "exec_",
    "QDesktopWidget",
    "tempfile.mktemp",
    "QThread.terminate",
    "os.startfile",
    "shell=True",
    "to be implemented",
)


def active_python_files():
    for location in ACTIVE:
        if location.is_file():
            yield location
        else:
            yield from location.rglob("*.py")


def test_active_source_uses_only_qt6_apis() -> None:
    violations = []
    for path in active_python_files():
        text = path.read_text(encoding="utf-8")
        violations.extend(
            f"{path.relative_to(ROOT)} contains {value}"
            for value in FORBIDDEN
            if value in text
        )
    assert not violations, "\n".join(violations)


def test_release_inputs_exist() -> None:
    required = (
        "PDFDocuEdit Pro.spec",
        "installer/PDFDocuEditPro.iss",
        "installer/PDFDocuEditPro.version.txt",
        "requirements-base.txt",
        "requirements-windows.txt",
        "requirements-macos.txt",
        "scripts/build.py",
        "scripts/prepare_verapdf.py",
        "build_assets/verapdf/BUNDLE_INFO.json",
        "build_assets/verapdf/auto-install.xml",
        "THIRD_PARTY_NOTICES.md",
    )
    assert not [value for value in required if not (ROOT / value).exists()]


def test_splash_asset_casing_matches_runtime_and_packaging() -> None:
    assert (ROOT / "Splash.png").is_file()
    assert 'resource_path("Splash.png")' in (ROOT / "main.py").read_text(encoding="utf-8")
    assert 'ROOT / "Splash.png"' in (ROOT / "PDFDocuEdit Pro.spec").read_text(
        encoding="utf-8"
    )
    assert 'ROOT / "Splash.png"' in (ROOT / "scripts/verify_source.py").read_text(
        encoding="utf-8"
    )
    assert '"Splash.png:."' in (ROOT / "pyinstaller_prompt.txt").read_text(
        encoding="utf-8"
    )


def test_release_metadata_is_v3_34_0() -> None:
    from dialogs.readme_dialog import README_CONTENT
    from updates.protocol import version

    assert "PDF Editing & Print Production Suite — v" + APP_VERSION in README_CONTENT
    assert "New in v3.20.0: AFP Studio on Windows" in README_CONTENT
    assert all(term in README_CONTENT for term in ("CALL TRAY", "Batch AFP Report", "PDF + Canon JDF"))
    assert "New in v3.20.1: AFP network files and wheel zoom" in README_CONTENT
    assert "New in v3.21.0 — PyMuPDF 2.2" in README_CONTENT
    assert all(label in README_CONTENT for label in ("Fuzzy text matching", "Use MuPDF native repair"))
    assert "New in v3.30.0" in README_CONTENT
    assert all(label in README_CONTENT for label in ("Go to Page Label…", "Show Layers Panel", "Batch Redaction…", "Direct Print AFP…"))
    assert "New in v3.31.0" in README_CONTENT
    assert "Add Banner Sheet" in README_CONTENT
    assert "New in v3.32.0" in README_CONTENT
    assert "New in v3.33.0 — Batch Redaction and Deep Search" in README_CONTENT
    assert "Include Excel Review Report" in README_CONTENT
    assert "scans multiple PDFs in parallel" in README_CONTENT
    assert "New in v3.34.0 — Faster extraction and verified PDF sources" in README_CONTENT
    assert all(label in README_CONTENT for label in (
        "Extract Text Region", "Strict source verification", "Skip pages with extractable", "Needs review",
    ))
    assert "New in v3.40.0 — AFP Engineering and Document Designer" in README_CONTENT
    assert all(label in README_CONTENT for label in (
        "AFP Organizer", "Resource Manager", "Review output", "Shrink to fit",
    ))
    assert "New in v3.41.0 — AFP Studio status bar" in README_CONTENT
    assert all(label in README_CONTENT for label in ("Logical Pages", "Sheet Preview", "CALL TRAY", "Findings"))
    assert APP_VERSION == "3.41.0"
    assert version(APP_VERSION) > version("3.40.0")
    assert "Copyright © 2026 Andy Leung" in COPYRIGHT_NOTICE
    assert 'version = "3.41.0"' in (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert '#define MyAppVersion "3.41.0"' in (
        ROOT / "installer/PDFDocuEditPro.iss"
    ).read_text(encoding="utf-8")
    assert 'VERSION = "3.41.0"' in (ROOT / "scripts/build.py").read_text(encoding="utf-8")
    assert "filevers=(3, 41, 0, 0)" in (
        ROOT / "installer/PDFDocuEditPro.version.txt"
    ).read_text(encoding="utf-8")


def test_windows_installer_has_professional_shell_integration() -> None:
    script = (ROOT / "installer/PDFDocuEditPro.iss").read_text(encoding="utf-8")
    required = (
        "SetupIconFile=..\\icon.ico",
        "DisableWelcomePage=no",
        "SetupLogging=yes",
        "CloseApplications=yes",
        "VersionInfoDescription={#MyAppName} Setup",
        'Subkey: "Software\\Classes\\.pdf\\OpenWithProgids"',
        'Subkey: "Software\\Classes\\.ps\\OpenWithProgids"',
        'Subkey: "Software\\Classes\\.eps\\OpenWithProgids"',
        'Subkey: "Software\\RegisteredApplications"',
        "SignedUninstaller=yes",
    )
    assert not [entry for entry in required if entry not in script]
    assert 'Subkey: "Software\\Classes\\.pdf"; ValueType:' not in script


def test_v3_enables_designer_by_default_and_keeps_override(monkeypatch):
    import sys

    from composition.enabled import is_enabled

    monkeypatch.delenv("PDFDOCUEDIT_ENABLE_COMPOSITION",raising=False)
    monkeypatch.setattr(sys,"frozen",False,raising=False)
    assert is_enabled()
    monkeypatch.setenv("PDFDOCUEDIT_ENABLE_COMPOSITION","0")
    assert not is_enabled()


def test_managed_installer_uses_launcher_and_avoids_existing_installations() -> None:
    script = (ROOT / "installer/PDFDocuEditProManaged.iss").read_text(encoding="utf-8")
    assert '#define MyAppExeName "Launcher.exe"' in script
    assert 'Source: "{#ManagedStage}\\PDFDocuEditPro\\*"' in script
    assert "FileExists(InstallRoot + 'state.json')" in script
    assert "FileExists(InstallRoot + 'PDFDocuEdit Pro.exe')" in script


def test_windows_icon_uses_high_dpi_master_sizes() -> None:
    source = (ROOT / "main.py").read_text(encoding="utf-8")
    assert "GetDpiForWindow" in source
    assert "round(32 * dpi / 96)" in source
    assert "128, 256" in source


def test_print_paths_do_not_pump_gui_events():
    source = (ROOT / "core/viewer.py").read_text(encoding="utf-8")
    assert "QApplication.processEvents()" not in source
