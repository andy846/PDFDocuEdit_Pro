"""Reproducible platform-native build and installer entry point."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_NAME = "PDFDocuEdit Pro"
VERSION = "3.34.0"
VERAPDF_VERSION = "1.30.2"
VERAPDF_INSTALLER_SHA256 = (
    "6cc6341cb1af644044054b81f00a6590a7918abb18f762243de115258bcad838"
)


def run(*args: str, env: dict[str, str] | None = None) -> None:
    subprocess.run(args, cwd=ROOT, check=True, env=env)


def sha256(path: Path) -> None:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    checksum = path.with_suffix(path.suffix + ".sha256")
    checksum.write_text(f"{digest}  {path.name}\n", encoding="utf-8")


def build_macos() -> Path:
    print("OCR is not bundled in the macOS build.")
    from scripts.prepare_macos import require_arm64
    require_arm64()
    validate_verapdf_bundle()
    run(sys.executable, "scripts/make_icns.py")
    run(
        sys.executable,
        "-m",
        "PyInstaller",
        "--clean",
        "--noconfirm",
        "PDFDocuEdit Pro.spec",
    )
    app = ROOT / "dist" / f"{APP_NAME}.app"
    if not app.exists():
        raise FileNotFoundError(app)
    run(sys.executable, "-m", "scripts.finalize_macos", str(app))
    release = ROOT / "release"
    release.mkdir(exist_ok=True)
    arch = platform.machine()
    suffix = "-Private" if os.environ.get("PDFDOCUEDIT_BUILD_AUTH") == "1" else ""
    dmg = release / f"PDFDocuEdit-Pro-{VERSION}-macOS-{arch}{suffix}.dmg"
    with tempfile.TemporaryDirectory(prefix="pdfdocuedit-dmg-") as value:
        staging = Path(value)
        shutil.copytree(app, staging / app.name, symlinks=True)
        os.symlink("/Applications", staging / "Applications")
        run(
            "hdiutil",
            "create",
            "-volname",
            APP_NAME,
            "-srcfolder",
            str(staging),
            "-ov",
            "-format",
            "UDZO",
            str(dmg),
        )
    notary_profile = os.environ.get("PDFDOCUEDIT_NOTARY_PROFILE")
    if notary_profile:
        run(
            "xcrun",
            "notarytool",
            "submit",
            str(dmg),
            "--keychain-profile",
            notary_profile,
            "--wait",
        )
        run("xcrun", "stapler", "staple", str(dmg))
    sha256(dmg)
    return dmg


def validate_tesseract_bundle() -> None:
    root = ROOT / "Tesseract"
    required = (
        root / "tesseract.exe",
        root / "tessdata" / "eng.traineddata",
        root / "tessdata" / "chi_tra.traineddata",
        root / "tessdata" / "configs" / "pdf",
        root / "BUNDLE_INFO.json",
    )
    missing = [str(path.relative_to(ROOT)) for path in required if not path.is_file()]
    if not list(root.glob("*.dll")):
        missing.append("Tesseract/*.dll")
    if missing:
        raise RuntimeError(
            "Bundled Tesseract 5.5.3 assets are incomplete: " + ", ".join(missing)
        )
    metadata = json.loads((root / "BUNDLE_INFO.json").read_text(encoding="utf-8"))
    if metadata.get("tesseract_version") != "5.5.3.20260724":
        raise RuntimeError(
            "Bundled Tesseract metadata is not pinned to 5.5.3.20260724."
        )
    version = subprocess.run(
        [str(root / "tesseract.exe"), "--version"],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.splitlines()
    if not version or not version[0].startswith("tesseract v5.5.3"):
        raise RuntimeError("Bundled tesseract.exe is not version 5.5.3.")


def _verapdf_platform_key() -> str:
    if platform.system() == "Windows":
        return "windows-x64"
    machine = platform.machine().casefold()
    return "macos-arm64" if machine in {"arm64", "aarch64"} else "macos-x64"


def validate_verapdf_bundle() -> None:
    root = ROOT / "VeraPDF"
    windows = platform.system() == "Windows"
    launcher = root / ("verapdf.bat" if windows else "verapdf")
    java = root / "jre" / "bin" / ("java.exe" if windows else "java")
    metadata_path = root / "BUNDLE_INFO.json"
    required = (launcher, java, metadata_path)
    missing = [str(path.relative_to(ROOT)) for path in required if not path.is_file()]
    if missing:
        raise RuntimeError(
            "Bundled veraPDF/Temurin assets are incomplete: " + ", ".join(missing)
        )
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    if metadata.get("verapdf_version") != VERAPDF_VERSION:
        raise RuntimeError(f"Bundled veraPDF must be pinned to {VERAPDF_VERSION}.")
    installer = metadata.get("verapdf_installer", {})
    if installer.get("sha256", "").casefold() != VERAPDF_INSTALLER_SHA256:
        raise RuntimeError("Bundled veraPDF installer checksum metadata is invalid.")
    runtime = metadata.get("java_runtimes", {}).get(_verapdf_platform_key(), {})
    if not runtime.get("version") or len(runtime.get("sha256", "")) != 64:
        raise RuntimeError("Bundled Temurin runtime metadata is incomplete.")
    environment = os.environ.copy()
    environment["JAVA_HOME"] = str(root / "jre")
    environment["PATH"] = (
        str(root / "jre" / "bin") + os.pathsep + environment.get("PATH", "")
    )
    command = (
        ["cmd.exe", "/d", "/s", "/c", str(launcher), "--version"]
        if windows
        else [str(launcher), "--version"]
    )
    result = subprocess.run(
        command,
        cwd=root,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=60,
        check=False,
    )
    version_output = result.stdout + result.stderr
    if result.returncode or VERAPDF_VERSION not in version_output:
        raise RuntimeError(
            f"Bundled veraPDF {VERAPDF_VERSION} offline smoke test failed."
        )


def _clean_portable_tree(tree: Path) -> None:
    """Remove cache/temp/debug artefacts from a portable distribution tree."""
    purge_dirs = {"__pycache__", ".pytest_cache", ".ruff_cache", "tests", "test"}
    purge_suffixes = {".pyc", ".pyo", ".log", ".tmp", ".bak"}
    for dirpath, dirnames, filenames in os.walk(tree, topdown=False):
        for name in filenames:
            full = Path(dirpath) / name
            if full.suffix.casefold() in purge_suffixes:
                full.unlink(missing_ok=True)
        for name in list(dirnames):
            if name in purge_dirs:
                shutil.rmtree(Path(dirpath) / name, ignore_errors=True)


def _windows_artifact_prefix() -> str:
    suffix = "-Document-Designer-Dev" if os.environ.get("PDFDOCUEDIT_ENABLE_COMPOSITION") == "1" and VERSION.startswith("2.") else ""
    return f"PDFDocuEdit-Pro-v{VERSION}{suffix}"


def build_portable_zip() -> Path:
    """Create the Portable ZIP from the PyInstaller ``dist`` folder."""
    dist_dir = ROOT / "dist" / APP_NAME
    if not dist_dir.is_dir():
        raise FileNotFoundError(
            f"PyInstaller output not found at {dist_dir}. Run PyInstaller first."
        )
    with tempfile.TemporaryDirectory(prefix="pdfdocuedit-portable-") as value:
        staging = Path(value) / APP_NAME
        shutil.copytree(dist_dir, staging)
        _clean_portable_tree(staging)
        release = ROOT / "release"
        release.mkdir(exist_ok=True)
        zip_path = release / f"{_windows_artifact_prefix()}-Portable-Windows-x64.zip"
        shutil.make_archive(
            str(zip_path.with_suffix("")),
            "zip",
            root_dir=str(Path(value)),
            base_dir=APP_NAME,
        )
    sha256(zip_path)
    return zip_path


def _find_inno_setup_compiler() -> str | None:
    """Locate Inno Setup even when its standard install folder is not on PATH."""
    compiler = shutil.which("ISCC.exe") or shutil.which("iscc")
    if compiler:
        return compiler
    program_roots = (
        os.environ.get("ProgramFiles(x86)"),
        os.environ.get("ProgramFiles"),
    )
    for root in program_roots:
        if not root:
            continue
        candidate = Path(root) / "Inno Setup 6" / "ISCC.exe"
        if candidate.is_file():
            return str(candidate)
    return None


def _windows_signing_settings() -> tuple[str, str, str] | None:
    """Return Authenticode settings, failing fast on partial configuration."""
    signtool = os.environ.get("PDFDOCUEDIT_SIGNTOOL")
    certificate = os.environ.get("PDFDOCUEDIT_CERT_SHA1")
    if bool(signtool) != bool(certificate):
        raise RuntimeError(
            "Set both PDFDOCUEDIT_SIGNTOOL and PDFDOCUEDIT_CERT_SHA1, "
            "or leave both unset."
        )
    if not signtool or not certificate:
        return None
    timestamp_url = os.environ.get(
        "PDFDOCUEDIT_TIMESTAMP_URL", "http://timestamp.digicert.com"
    )
    return signtool, certificate, timestamp_url


def _sign_windows_file(path: Path, settings: tuple[str, str, str]) -> None:
    signtool, certificate, timestamp_url = settings
    run(
        signtool,
        "sign",
        "/sha1",
        certificate,
        "/fd",
        "SHA256",
        "/tr",
        timestamp_url,
        "/td",
        "SHA256",
        "/d",
        APP_NAME,
        str(path),
    )


def _inno_signing_args(settings: tuple[str, str, str] | None) -> list[str]:
    """Configure ISCC to sign Setup and its embedded uninstaller."""
    if settings is None:
        return []
    signtool, certificate, timestamp_url = settings
    name = "pdfdocuedit_authenticode"
    command = (
        f"$q{signtool}$q sign /sha1 {certificate} /fd SHA256 "
        f"/tr {timestamp_url} /td SHA256 /d $q{APP_NAME}$q $f"
    )
    return [f"/S{name}={command}", f"/DMySignTool={name}"]


def _check_afp_runtime(runtime: Path) -> None:
    from afp.enabled import worker_in
    from scripts.distribution_safety import assert_public_distribution

    if worker_in(runtime, verify=True) is None:
        raise RuntimeError("AFP build requires a complete verified worker bundle.")
    record = json.loads((runtime / "BUNDLE_INFO.json").read_text(encoding="utf-8"))
    pinned = json.loads((ROOT / "build_assets/afp_engine.json").read_text(encoding="utf-8"))
    if record["engine_commit"] != pinned["engine_commit"]:
        raise RuntimeError("AFP worker was built from a different engine revision.")
    assert_public_distribution(runtime)


def build_windows(
    *, portable_only: bool = False, updates_only: bool = False,
    afp_runtime: Path | None = None, output_root: Path | None = None,
) -> tuple[Path | None, Path | None]:
    if afp_runtime is not None:
        if os.environ.get("PDFDOCUEDIT_BUILD_AUTH") != "1":
            raise RuntimeError("The Windows AFP worker requires an account-enabled application.")
        _check_afp_runtime(afp_runtime)
    validate_tesseract_bundle()
    validate_verapdf_bundle()
    dist = ROOT / "dist" if output_root is None else output_root / "dist"
    command = (sys.executable, "-m", "PyInstaller", "--clean", "--noconfirm")
    if output_root is None:
        run(*command, "PDFDocuEdit Pro.spec")
    else:
        run(
            *command, "--distpath", str(dist), "--workpath", str(output_root / "work"),
            "PDFDocuEdit Pro.spec", env={**os.environ, "PDFDOCUEDIT_ISOLATED_WINDOWS_BUILD": "1"},
        )
    application = dist / APP_NAME
    if afp_runtime is not None:
        shutil.copytree(afp_runtime, application / "afp-runtime")
        _check_afp_runtime(application / "afp-runtime")
    signing = _windows_signing_settings()
    executable = application / f"{APP_NAME}.exe"
    if signing:
        _sign_windows_file(executable, signing)
    if updates_only:
        return None, None
    portable = build_portable_zip()
    if portable_only:
        return None, portable
    compiler = _find_inno_setup_compiler()
    if not compiler:
        raise RuntimeError(
            "Inno Setup 6 (ISCC.exe) is required to build the installer."
        )
    installer_name = f"{_windows_artifact_prefix()}-Legacy-Setup-Windows-x64"
    run(compiler, *_inno_signing_args(signing), f"/F{installer_name}", "installer/PDFDocuEditPro.iss")
    output = ROOT / "release" / f"{installer_name}.exe"
    sha256(output)
    return output, portable


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--updates-only", action="store_true", help="Build only the Windows application for update packaging")
    parser.add_argument("--portable-only", action="store_true", help="Build Windows ZIP without Inno Setup")
    parser.add_argument("--run-tests", action="store_true", help="Explicitly run the full local suite (normally covered by CI)")
    parser.add_argument("--composition", "--document-designer", action="store_true", help="Build Document Designer with verified platform assets")
    parser.add_argument("--afp-runtime", type=Path, help="Verified AFP worker directory for a Windows account build")
    parser.add_argument("--output-root", type=Path, help="Fresh isolated build directory for a Windows update build")
    args = parser.parse_args(argv or [])
    if args.afp_runtime is not None and platform.system() != "Windows":
        parser.error("--afp-runtime requires Windows.")
    if args.output_root is not None:
        if not args.updates_only or platform.system() != "Windows":
            parser.error("--output-root requires a Windows --updates-only build.")
        args.output_root = args.output_root.resolve()
        args.output_root.mkdir(parents=True, exist_ok=False)
    if args.afp_runtime is not None:
        args.afp_runtime = args.afp_runtime.absolute()
    if args.composition:
        if platform.system() not in {"Windows", "Darwin"}:
            parser.error("Composition builds require Windows x64 or macOS arm64.")
        os.environ["PDFDOCUEDIT_ENABLE_COMPOSITION"] = "1"
        if platform.system() == "Windows":
            run(sys.executable, "scripts/prepare_composition_assets.py")

    if sys.version_info[:2] != (3, 12):
        current = ".".join(map(str, sys.version_info[:3]))
        raise RuntimeError(
            "PDFDocuEdit Pro build requires Python 3.12.x. "
            f"Current interpreter: {current}"
        )
    run(sys.executable, "scripts/verify_source.py")
    if args.run_tests:
        test_environment = os.environ.copy()
        test_environment.setdefault("QT_QPA_PLATFORM", "offscreen")
        run(sys.executable, "-m", "pytest", env=test_environment)
    system = platform.system()
    if args.updates_only and system != "Windows":
        parser.error("--updates-only requires Windows.")
    if system == "Darwin":
        output = build_macos()
        print(f"Created {output}")
    elif system == "Windows":
        if args.afp_runtime is not None or args.output_root is not None:
            setup_exe, portable_zip = build_windows(
                portable_only=args.portable_only, updates_only=args.updates_only,
                afp_runtime=args.afp_runtime, output_root=args.output_root,
            )
        else:
            setup_exe, portable_zip = (build_windows(updates_only=True) if args.updates_only else
                                       build_windows(portable_only=True) if args.portable_only else build_windows())
        if setup_exe is not None:
            print(f"Created {setup_exe}")
        if portable_zip is not None:
            print(f"Created {portable_zip}")
    else:
        raise RuntimeError("Release builds are supported only on Windows and macOS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
