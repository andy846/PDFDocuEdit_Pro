"""The development entry point must use its own checkout and environment."""
import json
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import launch_dev, register_afp_association


def workspace(tmp_path):
    root = tmp_path / "Project with spaces"
    (root / ".venv-dev/Scripts").mkdir(parents=True)
    (root / ".venv-dev/Scripts/pythonw.exe").touch()
    (root / "main.py").write_text("", encoding="utf-8")
    return root


def test_launch_uses_local_python_and_preserves_document_arguments(tmp_path, monkeypatch):
    root = workspace(tmp_path)
    calls = []

    def spawn(args, **kwargs):
        calls.append((args, kwargs))
        return type("Process", (), {"pid": 1234})()

    monkeypatch.setattr(launch_dev.subprocess, "Popen", spawn)
    result = launch_dev.launch(root, ["C:/Input with spaces/example.pdcx"])
    args, options = calls[0]
    assert args == [str(root / ".venv-dev/Scripts/pythonw.exe"), "-u", str(root / "main.py"),
                    "C:/Input with spaces/example.pdcx"]
    assert options["cwd"] == root
    assert options["stdin"] == launch_dev.subprocess.DEVNULL
    assert options["creationflags"] == getattr(launch_dev.subprocess, "CREATE_NO_WINDOW", 0)
    assert result["pid"] == 1234
    assert all(Path(result[key]).parent == root / "build/dev-launch/logs" for key in ("stdout", "stderr"))


def test_missing_environment_fails_before_log_creation(tmp_path):
    (tmp_path / "main.py").touch()
    with pytest.raises(RuntimeError, match="venv-dev"):
        launch_dev.launch(tmp_path, [])
    assert not (tmp_path / "build").exists()


def test_logs_are_exclusively_created_for_each_launch(tmp_path, monkeypatch):
    root = workspace(tmp_path)
    monkeypatch.setattr(launch_dev.subprocess, "Popen", lambda *a, **k: type("P", (), {"pid": 1})())
    first = launch_dev.launch(root, [])
    second = launch_dev.launch(root, [])
    assert first["stdout"] != second["stdout"]
    assert Path(first["stdout"]).is_file() and Path(second["stderr"]).is_file()


def test_check_does_not_start_application(tmp_path, monkeypatch, capsys):
    root = workspace(tmp_path)
    monkeypatch.setattr(launch_dev, "application_root", lambda: root)
    monkeypatch.setattr(launch_dev.subprocess, "Popen", lambda *a, **k: pytest.fail("check launched an application"))
    assert launch_dev.main(["--check"]) == 0
    assert json.loads(capsys.readouterr().out)["root"] == str(root)
    assert not (root / "build").exists()


@pytest.mark.parametrize("choice", [None, "UserChoice", "UserChoiceLatest"])
def test_register_afp_handles_spaces_and_respects_windows_user_choice(tmp_path, monkeypatch, choice):
    root = workspace(tmp_path)
    (root / "scripts").mkdir()
    (root / "scripts/launch_dev.py").touch()
    (root / "icon.ico").touch()
    registry = {}

    def open_key(hive, key):
        if choice and key.endswith(f"\\{choice}"):
            return nullcontext((hive, key))
        raise FileNotFoundError(key)

    fake_winreg = SimpleNamespace(
        HKEY_CURRENT_USER="HKCU", REG_SZ=1,
        OpenKey=open_key,
        CreateKey=lambda hive, key: nullcontext((hive, key)),
        SetValueEx=lambda key, name, _, kind, value: registry.__setitem__((*key, name), value),
    )
    module = register_afp_association
    monkeypatch.setattr(module.sys, "platform", "win32")
    monkeypatch.setitem(module.sys.modules, "winreg", fake_winreg)
    monkeypatch.setattr(module, "application_root", lambda: root)
    command = f'"{root / ".venv-dev/Scripts/pythonw.exe"}" "{root / "scripts/launch_dev.py"}" "%1"'
    monkeypatch.setattr(module, "effective_command", lambda: "Another.exe" if choice else command)
    monkeypatch.setattr(module.ctypes, "windll", SimpleNamespace(shell32=SimpleNamespace(SHChangeNotify=lambda *args: None)), raising=False)
    result = module.register()
    assert result["command"] == command
    assert result["default_active"] == (choice is None)
    assert registry[("HKCU", r"Software\Classes\.afp\OpenWithProgids", module.PROG_ID)] == ""
    assert registry.get(("HKCU", r"Software\Classes\.afp", "")) == (None if choice else module.PROG_ID)
