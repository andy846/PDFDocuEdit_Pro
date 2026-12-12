"""Select CI tests from changed files without repeating the full suite on pushes."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"

SMOKE_TESTS = ("tests/test_commands.py", "tests/test_source_contract.py")
UI_TESTS = (
    "tests/test_afp_call_tray_ui.py",
    "tests/test_afp_batch_report.py",
    "tests/test_afp_batch_pdf.py",
    "tests/test_afp_supervisor.py",
    "tests/test_afp_workspace.py",
    "tests/test_afp_failure_feedback_ui.py",
    "tests/test_afp_reports_ui.py",
    "tests/test_afp_review_ui.py",
    "tests/test_afp_sheet_qc_ui.py",
    "tests/test_afp_image_cache_ui.py",
    "tests/test_measurement.py",
    "tests/test_popup_shapes_ui.py",
    "tests/test_quick_extraction_export_ui.py",
    "tests/test_quick_extraction_workbench_ui.py",
    "tests/test_quick_extraction_ui.py",
    "tests/test_deep_search_shutdown.py",
    "tests/test_point_annotation_geometry_ui.py",
    "tests/composition/test_worker_large_events.py",
    "tests/composition/test_multi_profile_scale_ui.py",
    "tests/composition/test_mailpiece_profiles_ui.py",
    "tests/test_postscript_open_ui.py",
    "tests/test_command_dispatch_safety.py", "tests/composition/test_review_dashboard_ui.py",
    "tests/composition/test_output_limits_ui.py",
    "tests/test_close_status.py",
    "tests/test_print_paper.py", "tests/test_print_geometry.py",
    "tests/test_queued_open_lifecycle.py", "tests/test_error_recovery_lifecycle.py",
    "tests/test_sidebar_navigation.py",
    "tests/test_private_auth_ui.py",
    "tests/test_watermark_close_reopen.py",
    "tests/test_session_temp_cleanup.py",
    "tests/test_watermark_integrity.py",
    "tests/composition/test_production_review_ui.py",
    "tests/test_workflow_inspection_ui.py",
    "tests/composition/test_profile_library_ui.py",
    "tests/composition/test_media_ui.py",
    "tests/composition/test_designer_page_drafts.py",
    "tests/composition/test_production_console_ui.py",
    "tests/composition/test_postscript_ui.py",
    "tests/composition/test_review_fixes.py",
    "tests/test_workflow_designer_home.py",
    "tests/test_mail_merge_workflow_ui.py",
    "tests/test_workflow_ui.py",
    "tests/test_merge_workbench_ui.py",
    "tests/test_advanced_organizer.py",
    "tests/test_detailed_dialogs.py",
    "tests/test_entrypoint.py",
    "tests/test_large_organizer.py",
    "tests/test_low_resolution.py",
    "tests/test_organizer_audit.py",
    "tests/test_organizer_blank_dialog.py",
    "tests/test_organizer_rotation_regression.py",
    "tests/test_p1_ui.py",
    "tests/test_pdf_inspection.py",
    "tests/test_batch_redaction.py",
    "tests/test_p2_ui.py",
    "tests/test_p3_ui.py",
    "tests/test_p4_ui.py",
    "tests/test_p5_ui.py",
    "tests/test_page_navigation_sync.py",
    "tests/test_page_overlay.py",
    "tests/test_scoped_shortcuts.py",
    "tests/test_search_page_actions.py",
    "tests/test_shortcut_customization.py",
    "tests/test_thumbnail_loading.py",
    "tests/test_tools_port.py",
    "tests/test_ui_regressions.py",
    "tests/test_ui_smoke.py",
    "tests/test_update_ui.py",
    "tests/test_windows_taskbar.py",
    "tests/test_overlay_ui.py",
    "tests/composition/test_auto_fallback.py",
    "tests/composition/test_bulk_typography.py",
    "tests/composition/test_canvas_continuity.py",
    "tests/composition/test_compact_layout.py",
    "tests/composition/test_designer_consolidation.py",
    "tests/composition/test_designer_controls.py",
    "tests/composition/test_designer_entry.py",
    "tests/composition/test_designer_hardening.py",
    "tests/composition/test_designer_usability.py",
    "tests/composition/test_document_designer.py",
    "tests/composition/test_excel_import.py",
    "tests/composition/test_glyph_repair_ui.py",
    "tests/composition/test_i25.py",
    "tests/composition/test_layout_geometry.py",
    "tests/composition/test_mailpiece_detection.py",
    "tests/composition/test_multipage_ui.py",
    "tests/composition/test_optional_overlay_barcode.py",
    "tests/composition/test_pdf_overlay_ui.py",
    "tests/composition/test_rules_ui.py",
    "tests/composition/test_sequences.py",
    "tests/composition/test_text_fit_ui.py",
    "tests/composition/test_workspace.py",
    "tests/composition/test_workspace_modes.py",
    "tests/composition/test_workspace_handoff.py",
)
CROSS_PLATFORM_TESTS = (
    "tests/composition/test_production.py",
    "tests/test_annotation_transactions.py",
    "tests/test_annotations.py",
    "tests/test_bookmarks.py",
    "tests/test_commands.py",
    "tests/test_deep_search.py",
    "tests/test_deep_search_detailed.py",
    "tests/test_deep_search_parallel.py",
    "tests/test_deep_search_responsive.py",
    "tests/test_font_inspector.py",
    "tests/test_font_preflight.py",
    "tests/test_pdf_runtime.py", "tests/test_prepare_qpdf.py", "tests/test_pdf_operations.py",
    "tests/test_font_preflight_ui.py",
    "tests/test_pdf_production.py", "tests/test_pdf_production_ui.py",
    "tests/test_ocr.py",
    "tests/test_io_atomic.py",
    "tests/test_mutation_transactions.py",
    "tests/test_pdf_engine.py",
    "tests/test_printing.py",
    "tests/test_redaction_save.py",
    "tests/test_search_detailed.py",
    "tests/test_settings.py",
    "tests/test_source_contract.py",
    "tests/test_stability_contracts.py",
    "tests/test_tasks.py",
    "tests/test_toc.py",
    "tests/test_undo_history.py",
    "tests/composition/test_models_data.py",
    "tests/composition/test_renderer.py",
)
ZERO_SHA = "0" * 40


def is_ui_change(path: str) -> bool:
    return path in {"main.py", "core/viewer.py", "core/pdf_runtime.py"} or path.startswith(
        ("afp/", "ui/", "dialogs/", "styles/", "composition/designer/", "composition/preview/", "workflow/workspace",
         "workflow/regions_ui", "workflow/canvas", "workflow/chrome", "workflow/mail_merge_ui", "workflow/node_settings",
         "workflow/inspection_ui", "workflow/drafts", "workflow/node_presentation", "auth/application", "auth/ui", "auth/controller")
    ) or path in UI_TESTS


def is_cross_platform_change(path: str) -> bool:
    return path.startswith(("afp/", "core/", "ui/", "dialogs/", "styles/", "updates/", "composition/", "workflow/")) or path in {
        "main.py", "launcher.py", "pyproject.toml", "requirements-base.txt", "requirements-dev.txt",
        "scripts/prepare_qpdf.py", "scripts/prepare_composition_assets.py", "scripts/prepare_macos.py",
        "build_assets/composition/BUNDLE_INFO.json", "build_assets/macos/SOURCES.json"
    } or path in CROSS_PLATFORM_TESTS


def focused_tests(paths: list[str]) -> tuple[str, ...]:
    selected = set(SMOKE_TESTS)
    test_sources = {
        path.relative_to(ROOT).as_posix(): path.read_text(encoding="utf-8")
        for path in TESTS.rglob("test_*.py")
    }
    for path in paths:
        if path.startswith("afp/"):
            selected.update(test_path for test_path in test_sources if test_path.startswith("tests/test_afp"))
        if path.startswith("tests/") and path in test_sources:
            selected.add(path)
        if path.endswith(".py") and "/" in path and not path.startswith("tests/"):
            before = len(selected)
            module = path.removesuffix(".py").replace("/", ".")
            candidate = f"tests/test_{Path(path).stem}.py"
            if candidate in test_sources:
                selected.add(candidate)
            parent, stem = module.rsplit(".", 1)
            for test_path, source in test_sources.items():
                if (f"from {module} import" in source or f"import {module}" in source
                        or f"from {parent} import {stem}" in source):
                    selected.add(test_path)
            if path.startswith("core/") and len(selected) == before:
                selected.add("tests/test_stability_contracts.py")
        if is_ui_change(path):
            selected.add("tests/test_ui_smoke.py")
        if path.startswith(("scripts/", "installer/", ".github/")) or path in {
            "PDFDocuEdit Pro.spec", "pyproject.toml", "requirements-base.txt",
            "requirements-dev.txt", "requirements-windows.txt",
        }:
            selected.add("tests/test_portable_build.py")
            selected.add("tests/test_update_release.py")
        if path.startswith(".github/") or path == "scripts/ci_plan.py":
            selected.add("tests/test_ci_plan.py")
    return tuple(sorted(selected))


def changed_paths(event: str, before: str, base_sha: str) -> list[str]:
    if event == "workflow_dispatch":
        return []
    if event == "pull_request":
        base = subprocess.check_output(
            ["git", "merge-base", "HEAD", base_sha], cwd=ROOT, text=True
        ).strip()
    elif before and before != ZERO_SHA:
        base = before
    else:
        base = subprocess.check_output(
            ["git", "merge-base", "HEAD", "origin/main"], cwd=ROOT, text=True
        ).strip()
    changed = subprocess.check_output(
        ["git", "diff", "--name-only", "-z", base, "HEAD"], cwd=ROOT
    )
    return [item.decode("utf-8").replace("\\", "/") for item in changed.split(b"\0") if item]


def plan(event: str, ref: str, paths: list[str]) -> dict[str, str]:
    release = ref.startswith("refs/tags/v") or event == "workflow_dispatch"
    full = release or event == "pull_request" or ref == "refs/heads/main"
    return {
        "full": str(full).lower(),
        "ui": str(release or any(is_ui_change(path) for path in paths)).lower(),
        "cross_platform": str(release or any(is_cross_platform_change(path) for path in paths)).lower(),
        "focused_tests": " ".join(focused_tests(paths)),
    }


def run_tests(mode: str, tests: str = "") -> int:
    if mode == "focused":
        paths = tests.split()
        available = {item.relative_to(ROOT).as_posix() for item in TESTS.rglob("test_*.py")}
        if not paths or any(path not in available for path in paths):
            raise ValueError("Invalid focused test selection")
        from scripts.regression_suite import run
        return run(paths, ROOT / "build/ci-focused")
    elif mode == "core":
        command = [sys.executable, "scripts/regression_suite.py", "--group", "core", "--output", "build/ci-core"]
    elif mode == "ui":
        command = [sys.executable, "scripts/regression_suite.py", "--group", "ui", "--output", "build/ci-ui"]
    elif mode == "cross":
        command = [sys.executable, "-m", "pytest", *CROSS_PLATFORM_TESTS]
    else:
        raise ValueError(f"Unknown test mode: {mode}")
    return subprocess.call(command, cwd=ROOT)


def main() -> int:
    if len(sys.argv) >= 3 and sys.argv[1] == "run":
        return run_tests(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else "")
    if sys.argv[1:] != ["plan"]:
        raise SystemExit("Usage: ci_plan.py plan | run {focused|core|ui|cross} [test paths]")
    values = plan(
        os.environ["GITHUB_EVENT_NAME"],
        os.environ["GITHUB_REF"],
        changed_paths(
            os.environ["GITHUB_EVENT_NAME"],
            os.environ.get("GITHUB_EVENT_BEFORE", ""),
            os.environ.get("GITHUB_BASE_SHA", ""),
        ),
    )
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        for key, value in values.items():
            output.write(f"{key}={value}\n")
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    raise SystemExit(main())
