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


def test_best_quality_on_a_small_gpu_lets_llama_cpp_split_the_model(tmp_path, monkeypatch):
    from livetrans.application import llm_servers
    from livetrans.config.profiles import PROFILES, Quality, with_quality

    win = PROFILES["win-940mx"]
    assert with_quality(win, None) is win
    best = with_quality(win, Quality.BEST)
    assert best.mt == "hymt3-7b-q4" and with_quality(best, Quality.FAST).mt == "hymt3-1.8b-q4"
    seen = {}
    monkeypatch.setattr(llm_servers, "resolve", lambda c, allow: f"/models/{c.name}.gguf")
    monkeypatch.setattr(llm_servers, "LlamaServer", lambda path, **kw: seen.setdefault(path, kw))
    llm_servers.translation_server(best, False, tmp_path)
    llm_servers.translation_server(win, False, tmp_path)
    assert seen["/models/hymt3-7b-q4.gguf"]["n_gpu_layers"] is None  # 4.9 GB on a 2 GB card: auto split
    assert seen["/models/hymt3-1.8b-q4.gguf"]["n_gpu_layers"] == 99  # fits: everything on the GPU


def test_measured_speeds_are_remembered_per_machine_and_model():
    from livetrans.application.batch import speeds
    from livetrans.config.profiles import PROFILES, Quality, with_quality

    win = PROFILES["win-940mx"]
    assert speeds.load(win)["mt_s_per_line"] == win.est_mt_s_per_line
    speeds.record(win, "mt_s_per_line", 5.0)
    speeds.record(win, "mt_s_per_line", 3.0)
    assert speeds.load(win)["mt_s_per_line"] == 4.0  # blended, so one odd film does not swing it
    assert speeds.load(with_quality(win, Quality.BEST))["mt_s_per_line"] == win.est_mt_s_per_line
