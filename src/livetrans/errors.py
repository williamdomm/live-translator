"""Exceptions the CLI turns into short, actionable messages instead of tracebacks."""

from __future__ import annotations


class LivetransError(Exception):
    """Base class for expected, user-facing failures."""


class ToolMissingError(LivetransError):
    """An external program (llama-server, ffmpeg) is not installed."""


class ModelNotAvailableError(LivetransError):
    """Model weights are not on disk and downloading was not allowed."""


class UnsupportedError(LivetransError):
    """The requested combination is not available on this platform / profile yet."""


class MediaError(LivetransError):
    """A video or subtitle file could not be read or written."""
