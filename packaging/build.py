"""Build the installable app for the current platform.

    uv run python packaging/build.py            # macOS: dist/livetrans-<version>-macos-arm64.dmg
                                                # Windows: dist/livetrans-<version>-windows-x64-setup.exe

Steps: fetch a pinned llama.cpp release, install the app with this platform's extras into a separate
environment (build/venv, so the development environment is untouched), freeze it with PyInstaller, then wrap
it as a macOS .app inside a .dmg, or as a Windows installer (Inno Setup). Model weights are not included:
the app downloads them from its Models screen.
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tomllib
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
DIST = ROOT / "dist"
LLAMA_CPP_BUILD = "b13098"  # pinned: the app is tested against this server version
LLAMA_ASSETS = {
    "darwin": f"llama-{LLAMA_CPP_BUILD}-bin-macos-arm64.tar.gz",
    "win32": f"llama-{LLAMA_CPP_BUILD}-bin-win-vulkan-x64.zip",  # any GPU, no CUDA install needed
}
EXTRAS = {
    # "scenes": the batch page offers "Detect scene cuts", which imports scenedetect
    "darwin": ["batch", "scenes", "live", "live-macos", "stt-mlx", "stt-cohere", "ocr-macos", "tts"],
    "win32": ["batch", "scenes", "live", "live-windows", "stt-cpu", "stt-cohere", "ocr-onnx", "tts"],
}


def run(*cmd: str | Path, env: dict[str, str] | None = None) -> None:
    print("+", " ".join(map(str, cmd)), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, env=env)


def version() -> str:
    with (ROOT / "pyproject.toml").open("rb") as f:
        return str(tomllib.load(f)["project"]["version"])


def fetch_llama_cpp() -> Path:
    """Download and unpack the pinned llama.cpp release; return the folder holding llama-server."""
    asset = LLAMA_ASSETS[sys.platform]
    archive = BUILD / "downloads" / asset
    if not archive.exists():
        archive.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_CPP_BUILD}/{asset}"
        print(f"downloading {url}", flush=True)
        urllib.request.urlretrieve(url, archive)
    unpacked = BUILD / "llama.cpp"
    shutil.rmtree(unpacked, ignore_errors=True)
    unpacked.mkdir(parents=True)
    if asset.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            z.extractall(unpacked)
    else:
        with tarfile.open(archive) as t:
            t.extractall(unpacked, filter="data")
    server = next(unpacked.rglob("llama-server.exe" if sys.platform == "win32" else "llama-server"))
    tools = BUILD / "tools"
    shutil.rmtree(tools, ignore_errors=True)
    tools.mkdir()
    shutil.copy2(server, tools / server.name)
    if sys.platform == "darwin":
        for name in _macos_rpath_libs(server):  # only what the server links, not the other tools
            shutil.copy2(server.parent / name, tools / name, follow_symlinks=True)
    else:  # Windows: backends are DLLs loaded at runtime, so ship every DLL of the release
        for dll in server.parent.glob("*.dll"):
            shutil.copy2(dll, tools / dll.name)
    return tools


def _macos_rpath_libs(binary: Path) -> list[str]:
    """@rpath libraries `binary` needs, followed through their own dependencies."""
    found: list[str] = []
    todo = [binary]
    while todo:
        cmd = ["otool", "-L", str(todo.pop())]
        out = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
        for line in out.splitlines()[1:]:
            ref = line.strip().split(" ", 1)[0]
            if ref.startswith("@rpath/") and (name := ref.removeprefix("@rpath/")) not in found:
                found.append(name)
                todo.append(binary.parent / name)
    return found


def freeze(tools: Path) -> Path:
    env = {**os.environ, "UV_PROJECT_ENVIRONMENT": str(BUILD / "venv"), "LIVETRANS_TOOLS_DIR": str(tools)}
    extras = [arg for e in EXTRAS[sys.platform] for arg in ("--extra", e)]
    run("uv", "sync", "--frozen", "--no-dev", "--group", "package", *extras, env=env)
    run(
        "uv", "run", "--no-sync", "pyinstaller", "--noconfirm", "--clean",
        "--distpath", BUILD / "pyinstaller", "--workpath", BUILD / "pyinstaller-work",
        ROOT / "packaging" / "livetrans.spec",
        env=env,
    )  # fmt: skip
    return BUILD / "pyinstaller" / "livetrans"


def check_qt_links(frozen: Path) -> None:
    """Fail the build if a bundled Qt library or plugin links to a Qt framework that was left out (the spec
    drops unused Qt parts on macOS; a wrong guess would only show when the app starts)."""
    qt = next(frozen.rglob("PySide6"), None)
    if qt is None:
        return
    present = {p.name.removesuffix(".framework") for p in (qt / "Qt" / "lib").glob("*.framework")}
    missing: set[str] = set()
    for binary in [
        *qt.glob("*.so"),
        *(qt / "Qt" / "plugins").rglob("*.dylib"),
        *(qt / "Qt" / "lib").glob("*/Versions/A/Qt*"),
    ]:
        out = subprocess.run(["otool", "-L", str(binary)], capture_output=True, text=True, check=True).stdout
        for line in out.splitlines()[1:]:
            ref = line.strip().split(" ", 1)[0]
            if (
                ref.startswith("@rpath/Qt")
                and (name := ref.removeprefix("@rpath/").split(".")[0].split("/")[0])
                and name not in present
            ):
                missing.add(f"{binary.name} -> {name}")
    if missing:
        raise SystemExit("Qt libraries left out but still linked:\n  " + "\n  ".join(sorted(missing)))


def macos_app(frozen: Path) -> Path:
    """A .app whose launcher opens the desktop app (the same executable also serves the command line).

    It is built inside the disk-image staging folder, and the frozen app is moved, not copied: the bundle
    is over a gigabyte, and every copy needs that much free disk space.
    """
    staging = BUILD / "dmg"
    shutil.rmtree(staging, ignore_errors=True)
    app = staging / "livetrans.app"
    contents = app / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    (contents / "Resources").mkdir()
    shutil.move(frozen, contents / "Resources" / "livetrans")
    shutil.copy2(ROOT / "packaging" / "macos" / "livetrans.icns", contents / "Resources" / "livetrans.icns")
    launcher = contents / "MacOS" / "livetrans-launcher"
    shutil.copy2(ROOT / "packaging" / "macos" / "launcher.sh", launcher)
    launcher.chmod(0o755)
    plist = (ROOT / "packaging" / "macos" / "Info.plist").read_text(encoding="utf-8")
    (contents / "Info.plist").write_text(plist.replace("{{VERSION}}", version()), encoding="utf-8")
    run("codesign", "--force", "--deep", "--sign", "-", app)  # ad-hoc: required to run on Apple Silicon
    return app


def macos_dmg(app: Path) -> Path:
    staging = app.parent
    (staging / "Applications").symlink_to("/Applications")
    DIST.mkdir(exist_ok=True)
    dmg = DIST / f"livetrans-{version()}-macos-{platform.machine()}.dmg"
    dmg.unlink(missing_ok=True)
    # ULMO (lzma): 444 MB instead of 678 MB with UDZO (zlib) for the same app; opens on macOS 10.15 and later
    run("hdiutil", "create", "-volname", "livetrans", "-srcfolder", staging, "-ov", "-format", "ULMO", dmg)
    return dmg


def windows_installer(frozen: Path) -> Path:
    # winget installs Inno Setup per user (LOCALAPPDATA) unless run elevated; check both install locations
    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
        Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
    ]
    iscc = shutil.which("iscc") or next((str(p) for p in candidates if p.is_file()), str(candidates[-1]))
    DIST.mkdir(exist_ok=True)
    run(
        iscc, f"/DAppVersion={version()}", f"/DSourceDir={frozen}", f"/DOutputDir={DIST}",
        ROOT / "packaging" / "windows" / "livetrans.iss",
    )  # fmt: skip
    return DIST / f"livetrans-{version()}-windows-x64-setup.exe"


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.parse_args()
    if sys.platform not in LLAMA_ASSETS:
        raise SystemExit(f"packaging is supported on macOS and Windows, not {sys.platform}")
    frozen = freeze(fetch_llama_cpp())
    shutil.rmtree(BUILD / "pyinstaller-work", ignore_errors=True)  # intermediate files, hundreds of MB
    if sys.platform == "darwin":
        check_qt_links(frozen)
    out = macos_dmg(macos_app(frozen)) if sys.platform == "darwin" else windows_installer(frozen)
    print(f"\nbuilt {out} ({out.stat().st_size / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
