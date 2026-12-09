"""Behavior that differs between a source run and a packaged (PyInstaller) build."""

import sys

from livetrans.adapters.llm import server
from livetrans.config import runtime


def test_source_run_restarts_through_python_and_uses_tools_on_path(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert runtime.self_command() == [sys.executable, "-m", "livetrans"]
    assert runtime.bundled_tool("llama-server") is None


def test_packaged_build_restarts_itself_and_prefers_its_own_llama_server(tmp_path, monkeypatch):
    exe = tmp_path / "livetrans"
    tool = tmp_path / "tools" / ("llama-server.exe" if sys.platform == "win32" else "llama-server")
    tool.parent.mkdir()
    tool.write_bytes(b"")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe))
    monkeypatch.setattr(server.shutil, "which", lambda name: f"/usr/bin/{name}")

    assert runtime.self_command() == [str(exe)]
    assert server.find_llama_server() == str(tool)  # the shipped, known-good version
    assert server.find_llama_server("/opt/llama/llama-server") == "/usr/bin//opt/llama/llama-server"
    monkeypatch.setenv("LIVETRANS_LLAMA_SERVER", "my-llama-server")
    from livetrans.config.settings import get_settings

    get_settings.cache_clear()
    assert server.find_llama_server() == "/usr/bin/my-llama-server"  # the user's choice wins
