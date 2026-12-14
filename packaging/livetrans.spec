# PyInstaller spec for the packaged app. Run through packaging/build.py, which also fetches llama.cpp.
# ruff: noqa
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).parent
TOOLS = Path(os.environ["LIVETRANS_TOOLS_DIR"])  # llama.cpp binaries for this platform
ICON = str(ROOT / "packaging" / "windows" / "livetrans.ico") if sys.platform == "win32" else None

datas = collect_data_files("livetrans")  # UI stylesheets, translations, catalogs
datas += copy_metadata("livetrans")  # the version shown by --version and in Settings
binaries = []
hiddenimports = collect_submodules("livetrans")  # adapters are imported lazily, by name

# Libraries that load data files or native code at runtime, which import analysis cannot see.
packages = ["vieneu", "sea_g2p", "pysilero_vad", "imageio_ffmpeg", "transformers", "tokenizers", "scenedetect"]
packages += ["kernels"]  # imported by transformers; reads kernels/_internals/python_depends.json at import
if sys.platform == "darwin":
    packages += ["mlx", "mlx_whisper", "ocrmac"]
else:
    packages += ["faster_whisper", "ctranslate2", "rapidocr", "soundcard"]
for name in packages:
    d, b, h = collect_all(name)
    datas += d
    binaries += b
    hiddenimports += h

# llama.cpp: server binary plus its shared libraries, kept together in tools/.
binaries += [(str(p), "tools") for p in TOOLS.iterdir() if p.is_file()]

a = Analysis(
    [str(ROOT / "packaging" / "entry.py")],
    pathex=[str(ROOT / "src")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    excludes=["gradio", "tkinter", "matplotlib", "IPython", "pytest", "mypy", "ruff"],
    noarchive=False,
)
# Qt parts the app never uses, pulled in by plugins: the virtual keyboard (QML, Quick), the PDF image format,
# network information, TLS and TUIO touch input (Network). About 20 MB on macOS. QtDBus stays: QtGui links it on macOS.
# build.py checks that every Qt library the kept parts link to is still there. Windows keeps them until checked.
if sys.platform == "darwin":
    import re

    _UNUSED_QT = re.compile(
        r"(Qt6?(Qml|Quick|Pdf|VirtualKeyboard|Network|OpenGL)"
        r"|plugins/(networkinformation|tls|platforminputcontexts|generic)/|imageformats/libqpdf)"
    )
    a.binaries = [b for b in a.binaries if not _UNUSED_QT.search(b[0].replace("\\", "/"))]
    a.datas = [d for d in a.datas if not _UNUSED_QT.search(d[0].replace("\\", "/"))]

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="livetrans",
    console=True,  # command line, terminal UI, and the child process of live mode
    icon=ICON,
    codesign_identity=None,
    entitlements_file=None,
)
executables = [exe]
if sys.platform == "win32":
    # The desktop app without a console window; Start menu and desktop shortcuts point here.
    executables.append(
        EXE(
            pyz,
            a.scripts,
            [],
            exclude_binaries=True,
            name="livetrans-app",
            console=False,
            icon=ICON,
        )
    )
coll = COLLECT(*executables, a.binaries, a.datas, name="livetrans")
