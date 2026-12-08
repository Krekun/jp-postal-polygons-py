"""Upstream source resolution (Hugging Face, GitHub Releases, local data_dir)."""

from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ._version import USER_AGENT
from .errors import DatasetUnavailableError, IntegrityError, UnsupportedSchemaError
from .normalize import validate_version_segment

DEFAULT_HF_BASE_URL = "https://huggingface.co"
DEFAULT_GITHUB_BASE_URL = "https://github.com"
REPO_ID = "Krekun/jp-postal-polygons"

DATASET_FILENAMES: dict[str, str] = {
    "areas": "japan_postal_areas.parquet",
    "status": "postal_status.parquet",
    "crosswalk": "postal_census_crosswalk.parquet",
}
FILENAME_TO_DATASET: dict[str, str] = {v: k for k, v in DATASET_FILENAMES.items()}

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_SUPPORTED_SCHEMA_MAJOR = 1


@dataclass(frozen=True)
class FileSpec:
    """Metadata and download locations for a single dataset file."""

    logical_name: str
    filename: str
    sha256: str | None
    size: int | None
    hf_url: str | None
    github_url: str | None


@dataclass(frozen=True)
class VersionCatalog:
    """Resolved metadata and file catalog for a specific dataset version."""

    dataset_version: str
    revision: str
    schema_version: str | None
    metadata: dict[str, Any]
    files: dict[str, FileSpec]


def _http_get_bytes(url: str, *, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise DatasetUnavailableError(f"Failed to fetch {url}: {exc}") from exc


def _http_get_json(url: str, *, timeout: float = 30.0) -> Any:
    raw = _http_get_bytes(url, timeout=timeout)
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DatasetUnavailableError(f"Invalid JSON from {url}: {exc}") from exc


def _validate_schema_version(metadata: dict[str, Any]) -> str | None:
    schema_ver = metadata.get("schema_version")
    if schema_ver is None:
        return None
    if not isinstance(schema_ver, str):
        raise UnsupportedSchemaError(f"Invalid schema_version type: {type(schema_ver).__name__}")
    major_str = schema_ver.split(".", 1)[0]
    try:
        major = int(major_str)
    except ValueError as exc:
        raise UnsupportedSchemaError(f"Invalid schema_version: {schema_ver!r}") from exc
    if major != _SUPPORTED_SCHEMA_MAJOR:
        raise UnsupportedSchemaError(
            f"Unsupported schema_version {schema_ver!r} (expected major {_SUPPORTED_SCHEMA_MAJOR})."
        )
    return schema_ver


def parse_sha256sums(text: str) -> dict[str, str]:
    """Parse standard SHA256SUMS.txt content into {filename: sha256_lower}."""
    sums: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        parts = stripped.split(None, 1)
        if len(parts) != 2:
            continue
        digest, fname = parts[0].strip(), parts[1].strip().lstrip("*").strip()
        if _SHA256_RE.match(digest) and fname:
            sums[fname] = digest.lower()
    return sums


class SourceResolver:
    """Resolves dataset versions, metadata, and file specs from HF/GitHub/local."""

    def __init__(
        self,
        *,
        hf_base_url: str = DEFAULT_HF_BASE_URL,
        github_base_url: str = DEFAULT_GITHUB_BASE_URL,
        timeout: float = 30.0,
    ) -> None:
        self.hf_base_url = hf_base_url.rstrip("/")
        self.github_base_url = github_base_url.rstrip("/")
        self.timeout = timeout

    def hf_resolve_url(self, revision: str, filename: str) -> str:
        rev_q = urllib.parse.quote(revision, safe="")
        file_q = urllib.parse.quote(filename, safe="/")
        return f"{self.hf_base_url}/datasets/{REPO_ID}/resolve/{rev_q}/{file_q}"

    def github_release_url(self, version: str, filename: str) -> str:
        ver_q = urllib.parse.quote(version, safe="")
        file_q = urllib.parse.quote(filename, safe="")
        return f"{self.github_base_url}/{REPO_ID}/releases/download/{ver_q}/{file_q}"

    def resolve_latest_version(self) -> str:
        """Resolve the latest dataset_version from HF main/metadata.json."""
        url = self.hf_resolve_url("main", "metadata.json")
        meta = _http_get_json(url, timeout=self.timeout)
        if not isinstance(meta, dict) or not isinstance(meta.get("dataset_version"), str):
            raise DatasetUnavailableError(f"Missing dataset_version in {url}.")
        return validate_version_segment(meta["dataset_version"])

    def _resolve_hf_revision(self, version: str) -> str:
        """Resolve a tag name to a commit SHA when HF refs API is available."""
        refs_url = f"{self.hf_base_url}/api/datasets/{REPO_ID}/refs"
        try:
            refs = _http_get_json(refs_url, timeout=self.timeout)
        except DatasetUnavailableError:
            return version
        if isinstance(refs, dict):
            for tag in refs.get("tags", []):
                if (
                    isinstance(tag, dict)
                    and tag.get("name") == version
                    and isinstance(tag.get("targetCommit"), str)
                    and tag["targetCommit"]
                ):
                    return tag["targetCommit"]
        return version

    def _fetch_hf_tree(self, revision: str) -> list[dict[str, Any]]:
        """Fetch all entries from HF Tree API, following pagination if present."""
        rev_q = urllib.parse.quote(revision, safe="")
        base = f"{self.hf_base_url}/api/datasets/{REPO_ID}/tree/{rev_q}"
        entries: list[dict[str, Any]] = []
        cursor: str | None = None
        seen_cursors: set[str] = set()
        while True:
            url = base if cursor is None else f"{base}?cursor={urllib.parse.quote(cursor, safe='')}"
            data = _http_get_json(url, timeout=self.timeout)
            if isinstance(data, list):
                entries.extend(item for item in data if isinstance(item, dict))
                break
            if isinstance(data, dict) and isinstance(data.get("items"), list):
                entries.extend(item for item in data["items"] if isinstance(item, dict))
                next_cursor = data.get("nextCursor") or data.get("cursor")
                if (
                    not isinstance(next_cursor, str)
                    or not next_cursor
                    or next_cursor in seen_cursors
                ):
                    break
                seen_cursors.add(next_cursor)
                cursor = next_cursor
            else:
                break
        return entries

    def fetch_github_sha256sums(self, version: str) -> dict[str, str]:
        """Fetch and parse SHA256SUMS.txt from GitHub Releases."""
        url = self.github_release_url(version, "SHA256SUMS.txt")
        raw = _http_get_bytes(url, timeout=self.timeout)
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise DatasetUnavailableError(f"Invalid UTF-8 in {url}: {exc}") from exc
        return parse_sha256sums(text)

    def resolve_version_catalog(self, version: str) -> VersionCatalog:
        """Resolve metadata and file specs for an explicit version from HF."""
        ver = validate_version_segment(version)
        revision = self._resolve_hf_revision(ver)
        meta_url = self.hf_resolve_url(revision, "metadata.json")
        meta = _http_get_json(meta_url, timeout=self.timeout)
        if not isinstance(meta, dict):
            raise DatasetUnavailableError(f"Invalid metadata.json at {meta_url}.")
        meta_ver = meta.get("dataset_version")
        if isinstance(meta_ver, str) and meta_ver != ver:
            raise DatasetUnavailableError(
                f"Version mismatch: requested {ver!r}, metadata.json has {meta_ver!r}."
            )
        schema_ver = _validate_schema_version(meta)

        tree_entries = self._fetch_hf_tree(revision)
        by_path: dict[str, dict[str, Any]] = {
            e["path"]: e for e in tree_entries if isinstance(e.get("path"), str)
        }

        files: dict[str, FileSpec] = {}
        for logical_name, filename in DATASET_FILENAMES.items():
            entry = by_path.get(filename)
            if entry is None:
                continue
            lfs = entry.get("lfs")
            sha256: str | None = None
            if isinstance(lfs, dict) and isinstance(lfs.get("oid"), str):
                oid = lfs["oid"].strip().lower()
                if _SHA256_RE.match(oid):
                    sha256 = oid
            size = entry.get("size")
            size_int = int(size) if isinstance(size, int) and not isinstance(size, bool) else None
            gh_url = (
                self.github_release_url(ver, filename)
                if logical_name in ("areas", "crosswalk")
                else None
            )
            files[logical_name] = FileSpec(
                logical_name=logical_name,
                filename=filename,
                sha256=sha256,
                size=size_int,
                hf_url=self.hf_resolve_url(revision, filename),
                github_url=gh_url,
            )

        return VersionCatalog(
            dataset_version=ver,
            revision=revision,
            schema_version=schema_ver,
            metadata=meta,
            files=files,
        )

    @staticmethod
    def verify_cross_source_hash(
        filename: str,
        expected_sha256: str | None,
        github_sums: dict[str, str],
    ) -> str:
        """Verify GitHub SHA256SUMS.txt against expected HF sha256 if both exist."""
        gh_hash = github_sums.get(filename)
        if gh_hash is None:
            raise DatasetUnavailableError(
                f"{filename} is not listed in GitHub Releases SHA256SUMS.txt."
            )
        if expected_sha256 is not None and gh_hash != expected_sha256.lower():
            raise IntegrityError(
                f"Cross-source SHA-256 mismatch for {filename}: "
                f"HF={expected_sha256}, GitHub={gh_hash}."
            )
        return gh_hash


def inspect_local_data_dir(data_dir: Path, *, expected_version: str | None) -> VersionCatalog:
    """Inspect a local data_dir without any network access."""
    if not data_dir.exists() or not data_dir.is_dir():
        raise DatasetUnavailableError(f"data_dir does not exist or is not a directory: {data_dir}")

    meta_path = data_dir / "metadata.json"
    meta: dict[str, Any] = {}
    schema_ver: str | None = None
    if meta_path.exists():
        try:
            loaded = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise DatasetUnavailableError(f"Failed to read {meta_path}: {exc}") from exc
        if not isinstance(loaded, dict):
            raise DatasetUnavailableError(f"Invalid metadata.json in {data_dir}.")
        meta = loaded
        schema_ver = _validate_schema_version(meta)

    meta_ver = meta.get("dataset_version") if isinstance(meta.get("dataset_version"), str) else None
    if expected_version is not None:
        if meta_ver is None:
            raise DatasetUnavailableError(
                f"version={expected_version!r} specified with data_dir, "
                f"but {meta_path} is missing or lacks dataset_version."
            )
        if meta_ver != expected_version:
            raise ValueError(
                f"data_dir version mismatch: expected {expected_version!r}, found {meta_ver!r}."
            )
        resolved_version = expected_version
    else:
        resolved_version = meta_ver or "unknown"

    files: dict[str, FileSpec] = {}
    for logical_name, filename in DATASET_FILENAMES.items():
        fpath = data_dir / filename
        if fpath.is_file():
            files[logical_name] = FileSpec(
                logical_name=logical_name,
                filename=filename,
                sha256=None,
                size=fpath.stat().st_size,
                hf_url=None,
                github_url=None,
            )

    return VersionCatalog(
        dataset_version=resolved_version,
        revision=resolved_version,
        schema_version=schema_ver,
        metadata=meta,
        files=files,
    )
