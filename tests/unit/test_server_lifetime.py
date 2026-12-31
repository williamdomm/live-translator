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


def test_live_mode_ends_and_stops_its_server_when_the_app_closes_its_input(fake_server):
    live = textwrap.dedent("""
        import asyncio, contextlib, sys
        from livetrans.adapters.llm.server import LlamaServer
        from livetrans.application.live.launcher import when_stdin_closes
        from livetrans.application.live.session import _stop

        async def session():
            with LlamaServer("model.gguf", binary=sys.argv[1]) as server:
                print(server.pid, flush=True)
                await asyncio.sleep(600)

        async def main():
            loop = asyncio.get_running_loop()
            task = loop.create_task(session())
            when_stdin_closes(lambda: _stop(loop, task))
            with contextlib.suppress(asyncio.CancelledError):
                await task
        asyncio.run(main())
    """)
    from livetrans.application.live.launcher import live_environment

    proc = subprocess.Popen(
        [sys.executable, "-c", live, str(fake_server)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        env=live_environment(),
    )
    assert proc.stdin and proc.stdout
    server = int(proc.stdout.readline())
    proc.stdin.close()
    assert proc.wait(timeout=20) == 0
    assert _gone(server)
    proc.stdout.close()


def test_live_mode_can_end_by_itself_while_the_app_is_still_there():
    from livetrans.application.live.launcher import live_environment

    code = "from livetrans.application.live.launcher import when_stdin_closes; when_stdin_closes(lambda: None)"
    proc = subprocess.Popen(
        [sys.executable, "-c", code], stdin=subprocess.PIPE, stderr=subprocess.PIPE, env=live_environment()
    )
    try:
        assert proc.wait(timeout=20) == 0, proc.stderr and proc.stderr.read()
    finally:
        proc.communicate()
