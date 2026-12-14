"""Local real-time movie translation."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("livetrans")
except PackageNotFoundError:  # running from a source tree that was never installed
    __version__ = "0.0.0"
