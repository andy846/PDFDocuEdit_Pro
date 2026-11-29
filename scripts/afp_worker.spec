# -*- mode: python ; coding: utf-8 -*-

import os
from pathlib import Path

from PyInstaller.utils.hooks import copy_metadata

scripts = Path(SPECPATH)
root = scripts.parent
source = Path(os.environ["PDFDOCUEDIT_AFP_ENGINE_SOURCE"])
auth_source = Path(os.environ["PDFDOCUEDIT_AFP_AUTH_SOURCE"])
backend = source / "backend"
read_afp = backend / "vendor/readafp"

datas = [
    (str(source / "LICENSE"), "licenses/AFP-Production-Studio"),
    (str(read_afp / "LICENSE.MIT"), "licenses/readAFP"),
]
for distribution in (
    "defusedxml", "et-xmlfile", "fonttools", "openpyxl", "Pillow", "resvg-py", "segno",
    "keyring", "jaraco.classes", "jaraco.context", "jaraco.functools",
    "more-itertools", "pywin32-ctypes",
):
    datas += copy_metadata(distribution)

hiddenimports = [
    "pdfdocuedit_auth_build",
    "keyring.backends.Windows",
    "win32ctypes.pywin32",
    "encodings.cp037",
    "encodings.cp500",
    # TTFont resolves the TrueType tables through dynamic imports.
    "fontTools.ttLib.tables._c_m_a_p",
    "fontTools.ttLib.tables._g_l_y_f",
    "fontTools.ttLib.tables._h_e_a_d",
    "fontTools.ttLib.tables._h_h_e_a",
    "fontTools.ttLib.tables._h_m_t_x",
    "fontTools.ttLib.tables._l_o_c_a",
    "fontTools.ttLib.tables._m_a_x_p",
    "fontTools.ttLib.tables._p_o_s_t",
]

a = Analysis(
    [str(scripts / "afp_worker_bootstrap.py")],
    pathex=[str(root), str(backend), str(read_afp / "src"), str(auth_source)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["PyQt5", "PyQt6", "PySide2", "PySide6", "flask", "werkzeug",
              "webview", "pythonnet", "clr", "pymupdf", "fitz", "pytest",
              "supabase", "tkinter", "numpy"],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [], exclude_binaries=True,
    name="AFPWorker", console=True, contents_directory="lib", upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, upx=False, name="afp-runtime")
