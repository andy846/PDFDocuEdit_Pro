"""Build an independent Windows AFP worker for local managed-update QA."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from afp.contracts import encode, envelope
from auth.config import AuthConfig

ROOT = Path(__file__).resolve().parents[1]
ENGINE_FILES = (
    "LICENSE",
    "backend/requirements.txt",
    "backend/afpstudio",
    "backend/vendor/readafp/LICENSE.MIT",
    "backend/vendor/readafp/src/readafp",
)
AFP_PACKAGES = {"defusedxml", "et-xmlfile", "fonttools", "openpyxl", "pillow", "resvg-py", "segno"}
AUTH_PACKAGES = (
    "keyring==25.7.0", "pywin32-ctypes==0.2.3", "jaraco.classes==3.4.0",
    "jaraco.context==6.1.2", "jaraco.functools==4.6.0", "more-itertools==11.1.0",
)
BUILD_PACKAGES = (
    "pyinstaller==6.14.2", "pyinstaller-hooks-contrib==2026.8", "setuptools==84.0.0",
    "altgraph==0.17.5", "packaging==26.3", "pefile==2023.2.7",
)


def checked_commit(engine: Path, commit: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Specify the full lowercase engine commit SHA.")
    resolved = subprocess.check_output(
        ["git", "-C", str(engine), "rev-parse", "--verify", f"{commit}^{{commit}}"],
        text=True,
    ).strip()
    if resolved != commit:
        raise ValueError("The requested SHA does not identify an AFP engine commit.")
    return resolved


def snapshot_engine(engine: Path, commit: str, stage: Path) -> Path:
    checked_commit(engine, commit)
    archive = stage / "engine.zip"
    subprocess.run(
        ["git", "-C", str(engine), "archive", "--format=zip",
         f"--output={archive}", commit, *ENGINE_FILES],
        check=True,
    )
    source = stage / "engine"
    with ZipFile(archive) as capsule:
        for member in capsule.infolist():
            name = Path(member.filename)
            if (name.is_absolute() or name.drive or ".." in name.parts
                    or "\\" in member.filename or ":" in member.filename
                    or stat.S_ISLNK(member.external_attr >> 16)):
                raise ValueError("The AFP engine source snapshot contains an unsafe path.")
            if any(part in {"sample", "samples", "fixtures", "static", "templates"} for part in name.parts):
                continue
            capsule.extract(member, source)
    return source


def pinned_packages(source: Path) -> tuple[str, ...]:
    pins = {}
    for line in (source / "backend/requirements.txt").read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"([a-zA-Z0-9_.-]+)(.*)", line.strip())
        if match is None:
            continue
        package, constraint = match.groups()
        package = package.casefold()
        if package not in AFP_PACKAGES:
            continue
        if package in pins or not re.fullmatch(r"==[0-9]+(?:\.[0-9]+){1,3}", constraint):
            raise ValueError(f"AFP worker dependency requires one exact version: {package}.")
        pins[package] = package + constraint
    if missing := AFP_PACKAGES - pins.keys():
        raise ValueError("Missing pinned AFP worker dependencies: " + ", ".join(sorted(missing)))
    return (*sorted(pins.values()), *AUTH_PACKAGES, *BUILD_PACKAGES)


def digest(file: Path) -> str:
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def private_config(stage: Path) -> str:
    project = json.loads((ROOT / "build_assets/auth/PROJECT.json").read_text(encoding="utf-8"))
    valid = AuthConfig.from_dict(project)
    compiled = {
        "project_ref": valid.project_ref, "url": valid.url, "publishable_key": valid.publishable_key,
    }
    path = stage / "pdfdocuedit_auth_build.py"
    path.write_text("PROJECT = " + repr(compiled) + "\n", encoding="utf-8")
    return valid.project_ref


def verify_admission(worker: Path, stage: Path, project: str) -> None:
    """Verify real inherited binary pipes and denied admission without reading any credential."""
    local = stage / "qa-local"
    blocked = local / "PDFDocuEditPro/private-access" / project / "require-signin"
    blocked.parent.mkdir(parents=True)
    blocked.touch()
    session = stage / "qa-session"
    session.mkdir()
    source = session / "source.afp"
    source.write_bytes(b"synthetic frozen admission test")
    sha = digest(source)
    session_id = "00000000-0000-4000-8000-000000000001"
    result = subprocess.run(
        [str(worker), str(session), session_id, sha],
        input=encode(envelope(session_id, 0, sha, "open", {})),
        capture_output=True, cwd=worker.parent, timeout=30,
        env={**os.environ, "LOCALAPPDATA": str(local)},
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    expected = b"Private build: sign in with an approved account before running a worker."
    if result.returncode != 1 or result.stdout or expected not in result.stderr:
        raise ValueError("The frozen AFP worker did not reject the isolated unauthenticated request.")


def provision_python(stage: Path, packages: tuple[str, ...], *, uv: Path) -> Path:
    env = stage / "build-env"
    subprocess.run([str(uv), "venv", "--python", sys.executable, str(env)], check=True)
    python = env / "Scripts/python.exe"
    subprocess.run(
        [str(uv), "pip", "install", "--python", str(python), "--no-deps",
         "--only-binary", ":all:", *packages],
        check=True,
    )
    subprocess.run([str(uv), "pip", "check", "--python", str(python)], check=True)
    return python


def check_dependencies(python: Path, packages: tuple[str, ...]) -> None:
    code = (
        "import importlib.metadata as m, sys; "
        "assert sys.version_info[:2] == (3, 12); "
        "pins = [pair.split('==') for pair in sys.argv[1:]]; "
        "errors = [f'{name} expected {wanted}, found {m.version(name)}' "
        "for name, wanted in pins if m.version(name) != wanted]; "
        "raise SystemExit('; '.join(errors) if errors else 0)"
    )
    subprocess.run([str(python), "-I", "-c", code, *packages], check=True)


def build(engine: Path, commit: str, output: Path, *, python: Path | None = None, uv: Path | None = None) -> Path:
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12):
        raise ValueError("The local AFP worker build requires Windows with Python 3.12.")
    engine = engine.resolve(strict=True)
    output.mkdir(parents=True, exist_ok=True)
    output = output.resolve()
    if any(output.iterdir()):
        raise ValueError("Use a new or empty directory for the AFP worker build.")
    with TemporaryDirectory(dir=output, prefix=".afp-build-") as staging:
        stage = Path(staging)
        source = snapshot_engine(engine, commit, stage)
        pins = pinned_packages(source)
        if python is None:
            uv = uv or ROOT / ".venv-tools/bin/uv.exe"
            if not uv.is_file():
                raise ValueError("Provide the checked uv executable or a provisioned AFP build Python.")
            python = provision_python(stage, pins, uv=uv)
        python = python.resolve(strict=True)
        check_dependencies(python, pins)
        project = private_config(stage)
        environment = {
            **os.environ,
            "PDFDOCUEDIT_AFP_ENGINE_SOURCE": str(source),
            "PDFDOCUEDIT_AFP_AUTH_SOURCE": str(stage),
            "PYINSTALLER_CONFIG_DIR": str(stage / "pyinstaller"),
        }
        subprocess.run(
            [str(python), "-I", "-m", "PyInstaller", "--noconfirm",
             "--workpath", str(stage / "work"), "--distpath", str(stage / "dist"),
             str(ROOT / "scripts/afp_worker.spec")],
            cwd=ROOT, env=environment, check=True,
        )
        bundle = stage / "dist/afp-runtime"
        worker = bundle / "AFPWorker.exe"
        if not worker.is_file() or not (bundle / "lib" / "python312.dll").is_file():
            raise ValueError("Expected an independent one-directory Windows AFP worker.")
        verify_admission(worker, stage, project)
        info = {
            "schema": 1,
            "engine_commit": commit,
            "worker_sha256": digest(worker),
            "dependencies": dict(pin.split("==") for pin in pins),
        }
        (bundle / "BUNDLE_INFO.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf-8")
        target = output / bundle.name
        bundle.rename(target)
    return target


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--python", type=Path, help="Dedicated AFP build environment with exact pins")
    parser.add_argument("--uv", type=Path, help="Use a checked uv executable to provision the independent environment")
    args = parser.parse_args()
    print(build(args.engine, args.commit, args.output, python=args.python, uv=args.uv))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
