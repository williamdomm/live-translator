"""Checks done by packaging/build.py that do not need a real build."""

import importlib.util
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _build_module():
    spec = importlib.util.spec_from_file_location("livetrans_build", ROOT / "packaging" / "build.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _fake_qt(root: Path, frameworks: list[str]) -> Path:
    qt = root / "_internal" / "PySide6"
    for name in frameworks:
        binary = qt / "Qt" / "lib" / f"{name}.framework" / "Versions" / "A" / name
        binary.parent.mkdir(parents=True)
        binary.write_bytes(b"")
    (qt / "QtGui.abi3.so").write_bytes(b"")
    (qt / "Qt" / "plugins" / "platforms").mkdir(parents=True)
    (qt / "Qt" / "plugins" / "platforms" / "libqcocoa.dylib").write_bytes(b"")
    return root


LINKS = {  # what otool -L reports for each fake binary
    "QtCore": [],
    "QtGui": ["QtCore", "QtDBus"],
    "QtDBus": ["QtCore"],
    "QtGui.abi3.so": ["QtCore", "QtGui"],
    "libqcocoa.dylib": ["QtCore", "QtGui"],
}


def _otool(cmd, **kwargs):
    path = Path(cmd[-1])
    lines = [f"{path}:"] + [
        f"\t@rpath/{n}.framework/Versions/A/{n} (compatibility version 6.0.0)" for n in LINKS[path.name]
    ]
    return subprocess.CompletedProcess(cmd, 0, stdout="\n".join(lines) + "\n", stderr="")


def test_qt_link_check_stops_a_build_that_dropped_a_needed_framework(tmp_path, monkeypatch):
    build = _build_module()
    monkeypatch.setattr(build.subprocess, "run", _otool)
    broken = _fake_qt(tmp_path / "broken", ["QtCore", "QtGui"])  # QtDBus left out, as in the first try
    with pytest.raises(SystemExit, match="QtGui -> QtDBus"):
        build.check_qt_links(broken)
    build.check_qt_links(_fake_qt(tmp_path / "complete", ["QtCore", "QtGui", "QtDBus"]))  # passes
