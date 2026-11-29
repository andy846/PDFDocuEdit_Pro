"""Frozen worker inputs must be pinned to the AFP engine commit."""
from pathlib import Path
from zipfile import ZipFile

import pytest

from scripts import build_afp_worker as build


def test_worker_uses_only_the_pinned_headless_dependencies(tmp_path):
    backend = tmp_path / "backend"
    backend.mkdir()
    requirements = backend / "requirements.txt"
    requirements.write_text(
        "\n".join([*(f"{name}==1.2.3" for name in build.AFP_PACKAGES), "Flask==4.0.0"]),
        encoding="utf-8",
    )
    selected = build.pinned_packages(tmp_path)
    assert set(selected[:len(build.AFP_PACKAGES)]) == {f"{name}==1.2.3" for name in build.AFP_PACKAGES}
    assert any(pin.startswith("keyring==") for pin in selected)
    assert not any(pin.casefold().startswith(("flask", "pyqt", "pymupdf")) for pin in selected)
    requirements.write_text(requirements.read_text(encoding="utf-8") + "\nfonttools>=1.0", encoding="utf-8")
    with pytest.raises(ValueError, match="one exact version: fonttools"):
        build.pinned_packages(tmp_path)


def test_engine_archive_reads_only_committed_source_and_not_sample_files(tmp_path, monkeypatch):
    commit = "a" * 40
    monkeypatch.setattr(build.subprocess, "check_output", lambda *_args, **_kwargs: commit)

    def archive(command, **_kwargs):
        assert command[3:5] == ["archive", "--format=zip"]
        assert command[6] == commit
        assert tuple(command[7:]) == build.ENGINE_FILES
        output = command[5].removeprefix("--output=")
        with ZipFile(output, "w") as capsule:
            capsule.writestr("backend/afpstudio/services/documents.py", "source")
            capsule.writestr("backend/vendor/readafp/src/readafp/samples/sample.afp", b"fixture")

    monkeypatch.setattr(build.subprocess, "run", archive)
    source = build.snapshot_engine(Path("unused"), commit, tmp_path)
    assert (source / "backend/afpstudio/services/documents.py").read_text(encoding="utf-8") == "source"
    assert not list(source.rglob("*.afp"))


@pytest.mark.parametrize("value", ["main", "abc", "f" * 39, "F" * 40, "HEAD^{commit}"])
def test_source_requires_a_full_commit(value):
    with pytest.raises(ValueError, match="full lowercase"):
        build.checked_commit(Path("unused"), value)
