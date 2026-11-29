"""Register this checkout as the current Windows user's AFP opener."""
from __future__ import annotations

import ctypes
import json
import sys
from ctypes import wintypes

from scripts.launch_dev import application_root, environment

EXTENSION = ".afp"
PROG_ID = "PDFDocuEditPro.AfpStudio.Dev"
APP_NAME = "PDFDocuEdit Pro AFP Studio (Development)"
CAPABILITIES = r"Software\PDFDocuEditPro\AfpStudioDev\Capabilities"


def _has_protected_choice(winreg) -> bool:
    path = rf"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\{EXTENSION}"
    for key in ("UserChoiceLatest", "UserChoice"):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{path}\{key}"):
                return True
        except FileNotFoundError:
            continue
        except PermissionError:
            return True
    return False


def effective_command() -> str | None:
    query = ctypes.windll.shlwapi.AssocQueryStringW
    query.argtypes = (wintypes.DWORD, wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                      wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
    command = ctypes.create_unicode_buffer(32768)
    length = wintypes.DWORD(len(command))
    assocstr_command = 1
    if query(0, assocstr_command, EXTENSION, "open", command, ctypes.byref(length)) == 0:
        return command.value
    return None


def register() -> dict:
    if sys.platform != "win32":
        raise RuntimeError("AFP file association is only available on Windows.")
    import winreg

    root = application_root()
    python = environment(root)
    launcher = root / "scripts/launch_dev.py"
    icon = root / "icon.ico"
    if not launcher.is_file() or not icon.is_file():
        raise RuntimeError("Development launcher or application icon is missing.")

    def write(path, name, value):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)

    classes = r"Software\Classes"
    handler = rf"{classes}\{PROG_ID}"
    command = f'"{python}" "{launcher}" "%1"'
    icon_location = f'"{icon}",0'
    write(handler, "", "AFP document (PDFDocuEdit Pro)")
    write(rf"{handler}\DefaultIcon", "", icon_location)
    write(rf"{handler}\shell\open\command", "", command)
    write(rf"{classes}\{EXTENSION}\OpenWithProgids", PROG_ID, "")
    write(CAPABILITIES, "ApplicationName", APP_NAME)
    write(CAPABILITIES, "ApplicationDescription", "Open AFP documents in the AFP Studio development workspace.")
    write(CAPABILITIES, "ApplicationIcon", icon_location)
    write(rf"{CAPABILITIES}\FileAssociations", EXTENSION, PROG_ID)
    write(r"Software\RegisteredApplications", APP_NAME, CAPABILITIES)
    protected = _has_protected_choice(winreg)
    if not protected:
        write(rf"{classes}\{EXTENSION}", "", PROG_ID)
    ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
    current = effective_command()
    return {"extension": EXTENSION, "registered_app": APP_NAME, "default_active": current == command,
            "protected_choice": protected, "command": command, "effective_command": current}


def main() -> int:
    try:
        print(json.dumps(register(), indent=2))
    except (OSError, RuntimeError) as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
