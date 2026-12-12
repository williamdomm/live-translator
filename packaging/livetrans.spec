# PyInstaller spec for the packaged app. Run through packaging/build.py, which also fetches llama.cpp.
# ruff: noqa
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parent
TOOLS = Path(os.environ["LIVETRANS_TOOLS_DIR"])  # llama.cpp binaries for this platform
ICON = str(ROOT / "packaging" / "windows" / "livetrans.ico") if sys.platform == "win32" else None

datas = collect_data_files("livetrans")  # UI stylesheets, translations, catalogs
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
