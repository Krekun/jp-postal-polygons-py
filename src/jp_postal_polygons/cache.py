"""Local versioned cache, atomic downloads, and inter-process locking."""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any

from filelock import FileLock
from platformdirs import user_cache_dir

from ._version import USER_AGENT
from .errors import DatasetUnavailableError, IntegrityError, OfflineDataMissingError
from .models import CacheInfo, CacheVersionInfo, DownloadResult
from .normalize import validate_version_segment
from .source import (
    CATALOG_FORMAT_VERSION,
    DATASET_FILENAMES,
    FileSpec,
    SourceResolver,
    VersionCatalog,
    _validate_schema_version,
)

_RETRYABLE_STATUS = {429, 500, 502, 503, 504}
_CHUNK_SIZE = 1024 * 1024  # 1 MiB
_PARALLEL_THRESHOLD_BYTES = 16 * 1024 * 1024  # 16 MiB
_RANGE_PART_SIZE = 16 * 1024 * 1024  # 16 MiB
_MAX_DOWNLOAD_WORKERS = 6
_PROGRESS_MIN_BYTES = 8 * 1024 * 1024  # 8 MiB
_CONTENT_RANGE_RE = re.compile(r"^bytes\s+(\d+)-(\d+)/(\d+|\*)$", re.IGNORECASE)


def default_cache_dir() -> Path:
    return Path(user_cache_dir("jp-postal-polygons"))


def _is_overlapping(a: Path, b: Path) -> bool:
    ra = a.resolve()
    rb = b.resolve()
    return ra == rb or ra in rb.parents or rb in ra.parents


class _ProgressReporter:
    """Thread-safe throttled stderr progress reporter for large downloads."""

    def __init__(self, label: str, total_bytes: int | None) -> None:
        self._enabled = (
            total_bytes is not None
            and total_bytes >= _PROGRESS_MIN_BYTES
            and os.environ.get("JP_POSTAL_POLYGONS_NO_PROGRESS") != "1"
        )
        self._label = label
        self._total = total_bytes or 0
        self._done = 0
        self._start = time.monotonic()
        self._last_print = 0.0
        self._lock = threading.Lock()

    def reset(self) -> None:
        if not self._enabled:
            return
        with self._lock:
            self._done = 0
            self._start = time.monotonic()
            self._last_print = 0.0

    def update(self, nbytes: int) -> None:
        if not self._enabled or nbytes <= 0:
            return
        with self._lock:
            self._done += nbytes
            now = time.monotonic()
            if now - self._last_print < 0.3 and self._done < self._total:
                return
            self._last_print = now
            self._write_line(final=False)

    def finish(self) -> None:
        if not self._enabled:
            return
        with self._lock:
            self._write_line(final=True)

    def _write_line(self, *, final: bool) -> None:
        elapsed = max(time.monotonic() - self._start, 1e-6)
        done_mb = self._done / (1024 * 1024)
        total_mb = self._total / (1024 * 1024)
        pct = min(100.0, (self._done / self._total) * 100.0) if self._total > 0 else 0.0
        rate = done_mb / elapsed
        end = "\n" if final else "\r"
        sys.stderr.write(
            f"[jp-postal-polygons] Downloading {self._label}: "
            f"{done_mb:.1f} / {total_mb:.1f} MB ({pct:.0f}%, {rate:.1f} MB/s){end}"
        )
        sys.stderr.flush()


def _parse_content_range(header: str | None) -> tuple[int, int, int] | None:
    """Parse 'bytes <start>-<end>/<total>' into (start, end, total)."""
    if not header:
        return None
    m = _CONTENT_RANGE_RE.match(header.strip())
    if not m:
        return None
    start = int(m.group(1))
    end = int(m.group(2))
    total_str = m.group(3)
    if total_str == "*":
        return None
    return start, end, int(total_str)


def _verify_and_raise(
    tmp_path: Path,
    url: str,
    total: int,
    digest: str,
    expected_size: int | None,
    expected_sha256: str | None,
) -> None:
    if expected_size is not None and total != expected_size:
        tmp_path.unlink(missing_ok=True)
        raise IntegrityError(
            f"Size mismatch for {url}: expected {expected_size} bytes, got {total}."
        )
    if expected_sha256 is not None and digest != expected_sha256.lower():
        tmp_path.unlink(missing_ok=True)
        raise IntegrityError(
            f"SHA-256 mismatch for {url}: expected {expected_sha256}, got {digest}."
        )


def _hash_file_sha256(path: Path) -> tuple[int, str]:
    hasher = hashlib.sha256()
    total = 0
    with path.open("rb") as f:
        while True:
            chunk = f.read(_CHUNK_SIZE)
            if not chunk:
                break
            hasher.update(chunk)
            total += len(chunk)
    return total, hasher.hexdigest().lower()


def _download_stream_to_temp(
    url: str,
    dest_dir: Path,
    *,
    expected_sha256: str | None,
    expected_size: int | None,
    timeout: float,
    max_retries: int,
    progress: _ProgressReporter,
) -> tuple[Path, int, str]:
    """Stream download with single-open file handle and Range resume on retry."""
    last_exc: Exception | None = None
    tmp_path = dest_dir / f".tmp.{os.getpid()}.{uuid.uuid4().hex}"
    hasher = hashlib.sha256()
    total = 0

    for attempt in range(max_retries):
        headers = {"User-Agent": USER_AGENT}
        if total > 0:
            headers["Range"] = f"bytes={total}-"
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                status = getattr(resp, "status", 200)
                cr = _parse_content_range(resp.headers.get("Content-Range"))
                resp_total: int | None = None
                if status == 206 and cr is not None:
                    resp_total = cr[2]
                elif status == 200:
                    cl = resp.headers.get("Content-Length")
                    if cl is not None and cl.isdigit():
                        resp_total = int(cl)
                target_size = expected_size if expected_size is not None else resp_total

                if total > 0 and status == 206 and cr is not None and cr[0] == total:
                    mode = "ab"
                else:
                    if total > 0:
                        hasher = hashlib.sha256()
                        total = 0
                        progress.reset()
                    mode = "wb"
                with tmp_path.open(mode) as f:
                    while True:
                        chunk = resp.read(_CHUNK_SIZE)
                        if not chunk:
                            break
                        f.write(chunk)
                        hasher.update(chunk)
                        total += len(chunk)
                        progress.update(len(chunk))
            if target_size is not None and total < target_size:
                raise OSError(f"Incomplete read for {url}: got {total} of {target_size} bytes.")
            progress.finish()
            digest = hasher.hexdigest().lower()
            _verify_and_raise(tmp_path, url, total, digest, expected_size, expected_sha256)
            return tmp_path, total, digest
        except IntegrityError:
            tmp_path.unlink(missing_ok=True)
            raise
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code not in _RETRYABLE_STATUS or attempt + 1 >= max_retries:
                break
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_exc = exc
            if attempt + 1 >= max_retries:
                break
        time.sleep(0.5 * (2**attempt))

    tmp_path.unlink(missing_ok=True)
    raise DatasetUnavailableError(f"Failed to download {url}: {last_exc}") from last_exc


def _download_parallel_to_temp(
    url: str,
    dest_dir: Path,
    *,
    expected_sha256: str | None,
    expected_size: int,
    timeout: float,
    max_retries: int,
    part_size: int,
    max_workers: int,
    progress: _ProgressReporter,
) -> tuple[Path, int, str]:
    """Download a known-size file using parallel HTTP Range requests."""
    tmp_path = dest_dir / f".tmp.{os.getpid()}.{uuid.uuid4().hex}"
    first_end = min(part_size - 1, expected_size - 1)
    last_exc: Exception | None = None

    try:
        # Probe Range support with the first part (0..first_end).
        first_data: bytes | None = None
        for attempt in range(max_retries):
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Range": f"bytes=0-{first_end}",
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    status = getattr(resp, "status", 200)
                    cr = _parse_content_range(resp.headers.get("Content-Range"))
                    if status == 200:
                        # Server ignored Range: stream the full body directly.
                        hasher = hashlib.sha256()
                        total = 0
                        with tmp_path.open("wb") as f:
                            while True:
                                chunk = resp.read(_CHUNK_SIZE)
                                if not chunk:
                                    break
                                f.write(chunk)
                                hasher.update(chunk)
                                total += len(chunk)
                                progress.update(len(chunk))
                        progress.finish()
                        digest = hasher.hexdigest().lower()
                        _verify_and_raise(
                            tmp_path, url, total, digest, expected_size, expected_sha256
                        )
                        return tmp_path, total, digest
                    if status == 206 and cr == (0, first_end, expected_size):
                        buf = bytearray()
                        while True:
                            chunk = resp.read(_CHUNK_SIZE)
                            if not chunk:
                                break
                            buf.extend(chunk)
                            progress.update(len(chunk))
                        if len(buf) != first_end + 1:
                            raise OSError(
                                f"Short read for range 0-{first_end}: got {len(buf)} bytes"
                            )
                        first_data = bytes(buf)
                        break
                    raise OSError(f"Unexpected Range response status={status} content-range={cr!r}")
            except IntegrityError:
                raise
            except urllib.error.HTTPError as exc:
                last_exc = exc
                if exc.code not in _RETRYABLE_STATUS or attempt + 1 >= max_retries:
                    break
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_exc = exc
                if attempt + 1 >= max_retries:
                    break
            time.sleep(0.5 * (2**attempt))

        if first_data is None:
            raise DatasetUnavailableError(f"Failed to download {url}: {last_exc}") from last_exc

        # Write part 0 and download remaining parts concurrently.
        parts: list[tuple[int, int]] = []
        offset = first_end + 1
        while offset < expected_size:
            end = min(offset + part_size - 1, expected_size - 1)
            parts.append((offset, end))
            offset = end + 1

        file_lock = threading.Lock()
        abort = threading.Event()
        with tmp_path.open("w+b") as fh:
            fh.write(first_data)

            def fetch_part(start: int, end: int) -> None:
                expected_len = end - start + 1
                part_exc: Exception | None = None
                for attempt in range(max_retries):
                    if abort.is_set():
                        return
                    req = urllib.request.Request(
                        url,
                        headers={
                            "User-Agent": USER_AGENT,
                            "Range": f"bytes={start}-{end}",
                        },
                    )
                    try:
                        with urllib.request.urlopen(req, timeout=timeout) as resp:
                            status = getattr(resp, "status", 200)
                            if status != 206:
                                raise OSError(f"Expected 206 for range {start}-{end}, got {status}")
                            buf = bytearray()
                            while True:
                                if abort.is_set():
                                    return
                                chunk = resp.read(_CHUNK_SIZE)
                                if not chunk:
                                    break
                                buf.extend(chunk)
                                progress.update(len(chunk))
                            if len(buf) != expected_len:
                                raise OSError(
                                    f"Short read for range {start}-{end}: "
                                    f"expected {expected_len}, got {len(buf)}"
                                )
                        with file_lock:
                            fh.seek(start)
                            fh.write(buf)
                        return
                    except urllib.error.HTTPError as exc:
                        part_exc = exc
                        if exc.code not in _RETRYABLE_STATUS or attempt + 1 >= max_retries:
                            break
                    except (urllib.error.URLError, TimeoutError, OSError) as exc:
                        part_exc = exc
                        if attempt + 1 >= max_retries:
                            break
                    if abort.is_set():
                        return
                    time.sleep(0.5 * (2**attempt))
                abort.set()
                raise DatasetUnavailableError(
                    f"Failed to download range {start}-{end} of {url}: {part_exc}"
                ) from part_exc

            if parts:
                workers = min(max_workers, len(parts))
                pool = concurrent.futures.ThreadPoolExecutor(max_workers=workers)
                try:
                    futures = [pool.submit(fetch_part, s, e) for s, e in parts]
                    for fut in concurrent.futures.as_completed(futures):
                        fut.result()
                except Exception:
                    abort.set()
                    raise
                finally:
                    pool.shutdown(wait=True, cancel_futures=True)

        progress.finish()
        total, digest = _hash_file_sha256(tmp_path)
        _verify_and_raise(tmp_path, url, total, digest, expected_size, expected_sha256)
        return tmp_path, total, digest
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _download_to_temp(
    url: str,
    dest_dir: Path,
    *,
    expected_sha256: str | None,
    expected_size: int | None,
    timeout: float = 30.0,
    max_retries: int = 3,
    label: str | None = None,
    parallel_threshold: int = _PARALLEL_THRESHOLD_BYTES,
    part_size: int = _RANGE_PART_SIZE,
    max_workers: int = _MAX_DOWNLOAD_WORKERS,
) -> tuple[Path, int, str]:
    """Download to a temp file in dest_dir, verifying SHA-256 and optional size."""
    display_label = label or url.rsplit("/", 1)[-1]
    progress = _ProgressReporter(display_label, expected_size)
    if expected_size is not None and expected_size >= parallel_threshold:
        return _download_parallel_to_temp(
            url,
            dest_dir,
            expected_sha256=expected_sha256,
            expected_size=expected_size,
            timeout=timeout,
            max_retries=max_retries,
            part_size=part_size,
            max_workers=max_workers,
            progress=progress,
        )
    return _download_stream_to_temp(
        url,
        dest_dir,
        expected_sha256=expected_sha256,
        expected_size=expected_size,
        timeout=timeout,
        max_retries=max_retries,
        progress=progress,
    )


class CacheManager:
    """Manages versioned local cache under <cache_dir>/versions/<version>/."""

    def __init__(
        self,
        cache_dir: Path | None = None,
        *,
        resolver: SourceResolver | None = None,
    ) -> None:
        self.cache_dir = cache_dir if cache_dir is not None else default_cache_dir()
        self.resolver = resolver if resolver is not None else SourceResolver()
        self._lock_path = self.cache_dir / ".lock"

    def _lock(self) -> FileLock:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        return FileLock(str(self._lock_path))

    def version_dir(self, version: str) -> Path:
        ver = validate_version_segment(version)
        return self.cache_dir / "versions" / ver

    def _latest_pointer_path(self) -> Path:
        return self.cache_dir / "latest.json"

    def read_latest_cached_version(self) -> str | None:
        ptr = self._latest_pointer_path()
        if not ptr.is_file():
            return None
        try:
            data = json.loads(ptr.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return None
        ver = data.get("dataset_version") if isinstance(data, dict) else None
        if isinstance(ver, str) and ver:
            return validate_version_segment(ver)
        return None

    def write_latest_cached_version(self, version: str) -> None:
        ver = validate_version_segment(version)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.cache_dir / f".latest.{os.getpid()}.{uuid.uuid4().hex}.tmp"
        tmp.write_text(json.dumps({"dataset_version": ver}, indent=2), encoding="utf-8")
        os.replace(tmp, self._latest_pointer_path())

    def _catalog_cache_path(self, version: str) -> Path:
        return self.version_dir(version) / "catalog.json"

    def _verified_state_path(self, version: str) -> Path:
        return self.version_dir(version) / "verified.json"

    def _read_verified_state(self, version: str) -> dict[str, dict[str, Any]]:
        path = self._verified_state_path(version)
        if not path.is_file():
            return {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            return {}

    def _write_verified_state(self, version: str, state: dict[str, dict[str, Any]]) -> None:
        vdir = self.version_dir(version)
        vdir.mkdir(parents=True, exist_ok=True)
        tmp = vdir / f".verified.{os.getpid()}.{uuid.uuid4().hex}.tmp"
        tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
        os.replace(tmp, self._verified_state_path(version))

    def _save_catalog(self, catalog: VersionCatalog) -> None:
        vdir = self.version_dir(catalog.dataset_version)
        vdir.mkdir(parents=True, exist_ok=True)
        payload = {
            "catalog_format_version": catalog.catalog_format_version,
            "dataset_version": catalog.dataset_version,
            "revision": catalog.revision,
            "schema_version": catalog.schema_version,
            "metadata": catalog.metadata,
            "files": {
                k: {
                    "logical_name": f.logical_name,
                    "filename": f.filename,
                    "remote_path": f.remote_path or f.filename,
                    "sha256": f.sha256,
                    "size": f.size,
                    "hf_url": f.hf_url,
                    "github_url": f.github_url,
                }
                for k, f in catalog.files.items()
            },
        }
        tmp = vdir / f".catalog.{os.getpid()}.{uuid.uuid4().hex}.tmp"
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, self._catalog_cache_path(catalog.dataset_version))

    def load_cached_catalog(self, version: str) -> VersionCatalog | None:
        path = self._catalog_cache_path(version)
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise DatasetUnavailableError(f"Corrupted cached catalog {path}: {exc}") from exc
        meta = data.get("metadata", {})
        schema_ver = _validate_schema_version(meta) if isinstance(meta, dict) else None
        if isinstance(meta, dict) and isinstance(meta.get("special"), dict):
            _validate_schema_version(meta["special"])
        raw_fmt = data.get("catalog_format_version", 1)
        fmt_ver = int(raw_fmt) if isinstance(raw_fmt, int) and not isinstance(raw_fmt, bool) else 1
        files: dict[str, FileSpec] = {}
        for k, raw in data.get("files", {}).items():
            files[k] = FileSpec(
                logical_name=raw["logical_name"],
                filename=raw["filename"],
                sha256=raw.get("sha256"),
                size=raw.get("size"),
                hf_url=raw.get("hf_url"),
                github_url=raw.get("github_url"),
                remote_path=raw.get("remote_path", raw["filename"]),
            )
        return VersionCatalog(
            dataset_version=data["dataset_version"],
            revision=data.get("revision", data["dataset_version"]),
            schema_version=schema_ver,
            metadata=meta,
            files=files,
            catalog_format_version=fmt_ver,
        )

    def refresh_catalog_if_stale(self, catalog: VersionCatalog, *, offline: bool) -> VersionCatalog:
        """Lazily upgrade a v0.1.0 (format < 2) cached catalog in online mode."""
        if catalog.catalog_format_version >= CATALOG_FORMAT_VERSION or offline:
            return catalog
        with self._lock():
            existing = self.load_cached_catalog(catalog.dataset_version)
            if existing is not None and existing.catalog_format_version >= CATALOG_FORMAT_VERSION:
                return existing
            refreshed = self.resolver.resolve_version_catalog(catalog.dataset_version)
            self._save_catalog(refreshed)
            verified = self._read_verified_state(refreshed.dataset_version)
            changed = False
            for ds_name in list(verified.keys()):
                spec = refreshed.files.get(ds_name)
                if (
                    spec is not None
                    and spec.sha256 is not None
                    and verified[ds_name].get("sha256") != spec.sha256
                ):
                    del verified[ds_name]
                    changed = True
            if changed:
                self._write_verified_state(refreshed.dataset_version, verified)
            return refreshed

    def get_or_resolve_catalog(self, version: str | None, *, offline: bool) -> VersionCatalog:
        """Resolve VersionCatalog for explicit or latest version."""
        with self._lock():
            if version is None:
                if offline:
                    cached_ver = self.read_latest_cached_version()
                    if cached_ver is None:
                        raise OfflineDataMissingError(
                            "No cached latest version found in offline mode. "
                            "Specify version=... or run online first."
                        )
                    cat = self.load_cached_catalog(cached_ver)
                    if cat is None:
                        raise OfflineDataMissingError(
                            f"Cached catalog missing for version {cached_ver!r} in offline mode."
                        )
                    return cat
                resolved_ver = self.resolver.resolve_latest_version()
                cat = self.load_cached_catalog(resolved_ver)
                if cat is None:
                    cat = self.resolver.resolve_version_catalog(resolved_ver)
                    self._save_catalog(cat)
                self.write_latest_cached_version(resolved_ver)
                return cat

            ver = validate_version_segment(version)
            cat = self.load_cached_catalog(ver)
            if cat is not None:
                return cat
            if offline:
                raise OfflineDataMissingError(f"Version {ver!r} is not cached and offline=True.")
            cat = self.resolver.resolve_version_catalog(ver)
            self._save_catalog(cat)
            return cat

    def ensure_dataset_file(
        self,
        catalog: VersionCatalog,
        dataset_name: str,
        *,
        offline: bool,
    ) -> Path:
        """Return local path to a verified dataset file, downloading if needed."""
        spec = catalog.files.get(dataset_name)
        if spec is None:
            if offline:
                raise OfflineDataMissingError(
                    f"Dataset {dataset_name!r} is not available in cached catalog "
                    f"for {catalog.dataset_version!r}."
                )
            raise DatasetUnavailableError(
                f"Dataset {dataset_name!r} is not available in {catalog.dataset_version!r}."
            )

        vdir = self.version_dir(catalog.dataset_version)
        dest_path = vdir / spec.filename

        with self._lock():
            verified = self._read_verified_state(catalog.dataset_version)
            if dest_path.is_file() and dataset_name in verified:
                return dest_path
            if offline:
                raise OfflineDataMissingError(
                    f"Cached file {spec.filename} for {catalog.dataset_version!r} is missing "
                    "and offline=True."
                )

            vdir.mkdir(parents=True, exist_ok=True)
            tmp_path: Path | None = None
            size = 0
            digest = ""
            if spec.hf_url is not None:
                try:
                    tmp_path, size, digest = _download_to_temp(
                        spec.hf_url,
                        vdir,
                        expected_sha256=spec.sha256,
                        expected_size=spec.size,
                        timeout=self.resolver.timeout,
                        label=spec.filename,
                    )
                except DatasetUnavailableError:
                    if spec.github_url is None:
                        raise
                    gh_sums = self.resolver.fetch_github_sha256sums(catalog.dataset_version)
                    expected_gh_hash = self.resolver.verify_cross_source_hash(
                        spec.filename, spec.sha256, gh_sums
                    )
                    tmp_path, size, digest = _download_to_temp(
                        spec.github_url,
                        vdir,
                        expected_sha256=expected_gh_hash,
                        expected_size=None,
                        timeout=self.resolver.timeout,
                        label=spec.filename,
                    )
            elif spec.github_url is not None:
                gh_sums = self.resolver.fetch_github_sha256sums(catalog.dataset_version)
                expected_gh_hash = self.resolver.verify_cross_source_hash(
                    spec.filename, spec.sha256, gh_sums
                )
                tmp_path, size, digest = _download_to_temp(
                    spec.github_url,
                    vdir,
                    expected_sha256=expected_gh_hash,
                    expected_size=None,
                    timeout=self.resolver.timeout,
                )
            else:
                raise DatasetUnavailableError(
                    f"No download URL available for {spec.filename} ({catalog.dataset_version})."
                )

            assert tmp_path is not None
            os.replace(tmp_path, dest_path)
            verified[dataset_name] = {"filename": spec.filename, "sha256": digest, "bytes": size}
            self._write_verified_state(catalog.dataset_version, verified)
            return dest_path

    def download_datasets(
        self,
        catalog: VersionCatalog,
        datasets: tuple[str, ...],
        *,
        offline: bool,
    ) -> DownloadResult:
        downloaded: list[str] = []
        already_cached: list[str] = []
        unavailable: list[str] = []
        total_bytes = 0

        for name in datasets:
            if name not in DATASET_FILENAMES:
                raise ValueError(f"Unknown dataset name {name!r}.")
            vdir = self.version_dir(catalog.dataset_version)
            spec = catalog.files.get(name)
            if spec is None:
                unavailable.append(name)
                continue
            dest = vdir / spec.filename
            verified = self._read_verified_state(catalog.dataset_version)
            if dest.is_file() and name in verified:
                already_cached.append(name)
                total_bytes += dest.stat().st_size
                continue
            path = self.ensure_dataset_file(catalog, name, offline=offline)
            downloaded.append(name)
            total_bytes += path.stat().st_size

        return DownloadResult(
            dataset_version=catalog.dataset_version,
            downloaded=tuple(downloaded),
            already_cached=tuple(already_cached),
            unavailable=tuple(unavailable),
            total_bytes=total_bytes,
            notes=("Nationwide Parquet files are cached per version.",),
        )

    def cached_datasets_for_version(self, version: str) -> tuple[str, ...]:
        vdir = self.version_dir(version)
        verified = self._read_verified_state(version)
        found: list[str] = []
        for name, filename in DATASET_FILENAMES.items():
            if (vdir / filename).is_file() and name in verified:
                found.append(name)
        return tuple(found)

    def cache_info(self) -> CacheInfo:
        versions_root = self.cache_dir / "versions"
        versions: list[CacheVersionInfo] = []
        total_all = 0
        if versions_root.is_dir():
            for child in sorted(versions_root.iterdir()):
                if not child.is_dir():
                    continue
                ver = child.name
                ds = self.cached_datasets_for_version(ver)
                size = sum(f.stat().st_size for f in child.rglob("*") if f.is_file())
                versions.append(CacheVersionInfo(version=ver, datasets=ds, total_bytes=size))
                total_all += size
        return CacheInfo(
            cache_dir=str(self.cache_dir),
            versions=tuple(versions),
            total_bytes=total_all,
        )

    def clear_cache(
        self,
        *,
        version: str | None = None,
        all: bool = False,
        data_dir: Path | None = None,
    ) -> None:
        if not all and version is None:
            raise ValueError("Specify version=... or all=True to clear cache.")
        if all and version is not None:
            raise ValueError("Specify either version=... or all=True, not both.")
        if data_dir is not None and _is_overlapping(self.cache_dir, data_dir):
            raise ValueError("Refusing to clear cache because cache_dir overlaps with data_dir.")

        with self._lock():
            if all:
                versions_root = self.cache_dir / "versions"
                if versions_root.exists():
                    shutil.rmtree(versions_root)
                self._latest_pointer_path().unlink(missing_ok=True)
            else:
                assert version is not None
                vdir = self.version_dir(version)
                if vdir.exists():
                    shutil.rmtree(vdir)
                if self.read_latest_cached_version() == version:
                    self._latest_pointer_path().unlink(missing_ok=True)
