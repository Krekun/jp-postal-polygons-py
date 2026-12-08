"""Package version and User-Agent constants."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("jp-postal-polygons")
except PackageNotFoundError:
    __version__ = "0.1.0"

USER_AGENT = f"jp-postal-polygons/{__version__}"
