"""Model servers must not outlive the app: a left-over one keeps the model's memory (gigabytes)."""

import os
import subprocess
import sys
import textwrap
import time

import pytest

pytestmark = pytest.mark.skipif(os.name != "posix", reason="the stand-in server is a script with a shebang")

FAKE_SERVER = """\
#!{python}
import http.server, sys
port = int(sys.argv[sys.argv.index("--port") + 1])
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
    def log_message(self, *a):
        pass
http.server.HTTPServer(("127.0.0.1", port), H).serve_forever()
"""


@pytest.fixture
def fake_server(tmp_path):
    exe = tmp_path / "llama-server"
    exe.write_text(FAKE_SERVER.format(python=sys.executable), encoding="utf-8")
    exe.chmod(0o755)
    return exe


def _gone(pid: int, seconds: float = 10.0) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.1)
    return False


def test_quitting_during_a_run_stops_the_model_server(fake_server):
    app = textwrap.dedent("""
        import sys, threading, time
        from livetrans.adapters.llm.server import LlamaServer
        ready = threading.Event()
        def run():
            with LlamaServer("model.gguf", binary=sys.argv[1]) as server:
                print(server.pid, flush=True)
                ready.set()
                time.sleep(600)
        threading.Thread(target=run, daemon=True).start()
        ready.wait()
    """)  # the main thread ends here, as when the window is closed during a run
    out = subprocess.run(
        [sys.executable, "-c", app, str(fake_server)], capture_output=True, text=True, timeout=60, check=True
    )
    assert _gone(int(out.stdout))
