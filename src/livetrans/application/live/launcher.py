"""Live mode owns a Qt event loop (overlay, region picker), so user interfaces start it as a child process
(`livetrans live …`) and follow its output."""

from __future__ import annotations

from livetrans.config.runtime import self_command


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
