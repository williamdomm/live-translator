"""Libraries imported inside functions only fail when the feature is used: check they are declared."""

import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_everything_macos_audio_capture_imports_is_in_its_extra():
    source = (ROOT / "src/livetrans/adapters/capture/loopback_macos.py").read_text(encoding="utf-8")
    names = "ScreenCaptureKit|CoreMedia|libdispatch"
    imported = set(re.findall(rf"^\s+(?:import|from) ({names})\b", source, re.M))
    assert imported == set(names.split("|"))
    extras = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    declared = " ".join(extras["optional-dependencies"]["live-macos"])
    for name in imported - {"CoreMedia"}:  # CoreMedia comes with ScreenCaptureKit
        assert f"pyobjc-framework-{name}" in declared, f"{name} is imported but not declared"
