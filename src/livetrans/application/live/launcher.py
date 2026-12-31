"""Live mode owns a Qt event loop (overlay, region picker), so user interfaces start it as a child process
(`livetrans live …`) and follow its output.

The child is stopped by closing its standard input, not by killing it: it then ends the session itself and
stops its model servers. The same happens when the app that started it goes away for any reason."""

from __future__ import annotations

import os
import sys
import threading
from collections.abc import Callable

from livetrans.config.runtime import self_command

FOLLOW_STDIN = "LIVETRANS_STOP_WITH_STDIN"  # set by the interfaces, not by a session in a terminal


def live_environment(**extra: str) -> dict[str, str]:
    """Environment for the child process; start it with a pipe as standard input and close that to stop it."""
    return {**os.environ, "PYTHONUNBUFFERED": "1", "COLUMNS": "110", FOLLOW_STDIN: "1", **extra}


def when_stdin_closes(stop: Callable[[], None]) -> None:
    """In the child: call `stop` (from a thread) once the interface closes our standard input or is gone."""
    if os.environ.get(FOLLOW_STDIN) != "1" or sys.stdin is None:
        return

    # read the descriptor, not sys.stdin: a thread blocked inside that object's lock aborts the interpreter when
    # the session ends by itself
    fd = sys.stdin.fileno()

    def wait() -> None:
        while os.read(fd, 1024):
            pass
        stop()

    threading.Thread(target=wait, daemon=True, name="stop-with-stdin").start()


def live_command(
    source: str,
    target: str,
    outputs: list[str],
    show_source: bool,
    download: bool,
    style: str = "natural",
) -> list[str]:
    cmd = [
        *self_command(),
        "live",
        "--source",
        source,
        "--to",
        ",".join(outputs),
        "--target",
        target,
        "--style",
        style,
    ]
    if show_source:
        cmd.append("--show-source")
    if download:
        cmd.append("--download")
    return cmd
