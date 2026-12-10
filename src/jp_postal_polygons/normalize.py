"""Input normalization and validation helpers."""

from __future__ import annotations

import math
import re
import unicodedata
from collections.abc import Callable, Sequence

_HYPHEN_RE = re.compile(r"[-‐‑‒–—―−ー－\s]+")
_VERSION_SEGMENT_RE = re.compile(r"^[A-Za-z0-9._-]+$")
VALID_SPECIAL_KINDS: frozenset[str] = frozenset({"building_floor", "large_office", "po_box"})


def _require_str(value: object, name: str) -> str:
    if isinstance(value, int) and not isinstance(value, bool):
        raise ValueError(f"{name} must be a string, not int (to preserve leading zeros).")
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a string, got {type(value).__name__}.")
    return unicodedata.normalize("NFKC", value).strip()


def normalize_postal_code(value: str) -> str:
    """Normalize a 7-digit Japanese postal code string."""
    text = _require_str(value, "postal_code")
    digits = _HYPHEN_RE.sub("", text)
    if len(digits) != 7 or not digits.isdigit():
        raise ValueError(f"Invalid postal_code {value!r}: expected 7 digits.")
    return digits


def normalize_pref_code(value: str) -> str:
    """Normalize a 2-digit Japanese prefecture code ('01'..'47')."""
    text = _require_str(value, "pref")
    if len(text) != 2 or not text.isdigit():
        raise ValueError(f"Invalid pref code {value!r}: expected 2 digits ('01'-'47').")
    num = int(text)
    if num < 1 or num > 47:
        raise ValueError(f"Invalid pref code {value!r}: must be between '01' and '47'.")
    return text


def normalize_municipality_code(value: str) -> str:
    """Normalize a 5-digit Japanese municipality code."""
    text = _require_str(value, "municipality")
    if len(text) != 5 or not text.isdigit():
        raise ValueError(f"Invalid municipality code {value!r}: expected 5 digits.")
    return text


def normalize_special_kind(value: str) -> str:
    """Validate and normalize a special postcode kind."""
    text = _require_str(value, "kind").lower()
    if text not in VALID_SPECIAL_KINDS:
        valid = ", ".join(sorted(VALID_SPECIAL_KINDS))
        raise ValueError(f"Invalid kind {value!r}: expected one of {valid}.")
    return text


def normalize_filter_values(
    value: str | Sequence[str] | None,
    normalizer: Callable[[str], str],
    name: str,
) -> tuple[str, ...] | None:
    """Normalize a single value or sequence of values into a deduplicated tuple."""
    if value is None:
        return None
    if isinstance(value, str):
        return (normalizer(value),)
    if isinstance(value, int) and not isinstance(value, bool):
        raise ValueError(f"{name} must be a string or sequence of strings, not int.")
    if not isinstance(value, Sequence):
        raise ValueError(f"{name} must be a string or sequence of strings.")
    if len(value) == 0:
        raise ValueError(f"{name} sequence must not be empty.")
    seen: dict[str, None] = {}
    for item in value:
        norm = normalizer(item)
        seen[norm] = None
    return tuple(seen.keys())


def validate_coordinates(*, lat: float, lon: float) -> tuple[float, float]:
    """Validate finite WGS84/OGC:CRS84 latitude and longitude."""
    if isinstance(lat, bool) or isinstance(lon, bool):
        raise ValueError("lat and lon must be finite numbers, not bool.")
    try:
        lat_f = float(lat)
        lon_f = float(lon)
    except (TypeError, ValueError) as exc:
        raise ValueError("lat and lon must be finite numbers.") from exc
    if not (math.isfinite(lat_f) and math.isfinite(lon_f)):
        raise ValueError(f"lat and lon must be finite, got lat={lat!r}, lon={lon!r}.")
    if not (-90.0 <= lat_f <= 90.0):
        raise ValueError(f"lat must be in [-90, 90], got {lat_f}.")
    if not (-180.0 <= lon_f <= 180.0):
        raise ValueError(f"lon must be in [-180, 180], got {lon_f}.")
    return lat_f, lon_f


def validate_version_segment(version: str) -> str:
    """Ensure a dataset version string is a safe single path segment."""
    if not isinstance(version, str) or not version:
        raise ValueError("version must be a non-empty string.")
    if version in {".", ".."} or not _VERSION_SEGMENT_RE.match(version):
        raise ValueError(f"Invalid version identifier {version!r}.")
    return version
