"""Tests for source resolution, caching, offline mode, fallback, and locking."""

from __future__ import annotations

import concurrent.futures
from pathlib import Path

import pytest

from jp_postal_polygons import Client
from jp_postal_polygons.errors import (
    DatasetUnavailableError,
    IntegrityError,
    OfflineDataMissingError,
)
from jp_postal_polygons.source import SourceResolver


def _make_client(
    tmp_path: Path,
    hf_url: str,
    gh_url: str,
    *,
    version: str | None = None,
    offline: bool = False,
) -> Client:
    resolver = SourceResolver(hf_base_url=hf_url, github_base_url=gh_url, timeout=5.0)
    return Client(
        version=version,
        offline=offline,
        cache_dir=tmp_path / "cache",
        _resolver=resolver,
    )


def test_hf_outage_blocks_latest_resolution(tmp_path: Path, mock_remote: tuple) -> None:
    state, hf_url, gh_url = mock_remote
    state.hf_down = True
    client = _make_client(tmp_path, hf_url, gh_url, version=None)
    with pytest.raises(DatasetUnavailableError):
        client.get_metadata()


def test_hf_file_503_falls_back_to_github(tmp_path: Path, mock_remote: tuple) -> None:
    state, hf_url, gh_url = mock_remote
    state.hf_files_503 = True
    client = _make_client(tmp_path, hf_url, gh_url, version="v2026.12.1")
    df = client.get_statistics(prefecture="23")
    assert len(df) == 1
    assert df.iloc[0]["postal_code"] == "4500002"


def test_cross_source_hash_mismatch_raises_integrity_error(
    tmp_path: Path, mock_remote: tuple
) -> None:
    state, hf_url, gh_url = mock_remote
    state.hf_files_503 = True
    state.github_hash_mismatch = True
    client = _make_client(tmp_path, hf_url, gh_url, version="v2026.12.1")
    with pytest.raises(IntegrityError):
        client.get_statistics(prefecture="23")


def test_corrupted_hf_download_raises_integrity_error(tmp_path: Path, mock_remote: tuple) -> None:
    state, hf_url, gh_url = mock_remote
    state.corrupt_hf_file = "japan_postal_areas.parquet"
    client = _make_client(tmp_path, hf_url, gh_url, version="v2026.12.1")
    with pytest.raises(IntegrityError):
        client.get_geography(prefecture="23")


def test_cache_hit_and_offline_mode(tmp_path: Path, mock_remote: tuple) -> None:
    state, hf_url, gh_url = mock_remote
    client = _make_client(tmp_path, hf_url, gh_url)
    dl = client.download()
    assert dl.dataset_version == "v2026.12.1"
    assert set(dl.downloaded) == {"areas", "status", "crosswalk"}

    # Cache hit: explicit version offline client makes zero requests
    state.requests_log.clear()
    off_client = _make_client(tmp_path, hf_url, gh_url, version=None, offline=True)
    res = off_client.get_area("0600001")
    assert res.status == "found"
    assert state.requests_log == []


def test_offline_missing_raises(tmp_path: Path) -> None:
    client = Client(version=None, offline=True, cache_dir=tmp_path / "empty_cache")
    with pytest.raises(OfflineDataMissingError):
        client.get_metadata()


def test_data_dir_is_strictly_local_and_validates_version(
    tmp_path: Path, synthetic_data_dir: Path
) -> None:
    client = Client(data_dir=synthetic_data_dir, version="v2026.12.1", offline=False)
    info = client.get_metadata()
    assert info.source_mode == "data_dir"
    assert info.dataset_version == "v2026.12.1"

    with pytest.raises(ValueError):
        Client(data_dir=synthetic_data_dir, version="v9999.01.1").get_metadata()


def test_concurrent_downloads_and_clear_cache_safety(tmp_path: Path, mock_remote: tuple) -> None:
    _, hf_url, gh_url = mock_remote

    def worker() -> str:
        c = _make_client(tmp_path, hf_url, gh_url, version="v2026.12.1")
        return c.get_area("4500002").dataset_version

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: worker(), range(4)))
    assert results == ["v2026.12.1"] * 4

    c = _make_client(tmp_path, hf_url, gh_url, version="v2026.12.1")
    assert c.cache_info().total_bytes > 0
    with pytest.raises(ValueError):
        c.clear_cache()  # Must specify version or all=True

    c.clear_cache(version="v2026.12.1")
    assert c.cache_info().total_bytes == 0

    # Overlap guard with data_dir
    overlap_client = Client(cache_dir=tmp_path, data_dir=tmp_path / "sub")
    with pytest.raises(ValueError):
        overlap_client.clear_cache(all=True)


def test_parallel_range_download_and_fallback(tmp_path: Path, mock_remote: tuple) -> None:
    import hashlib

    from jp_postal_polygons.cache import _download_to_temp

    state, hf_url, _ = mock_remote
    areas_p = state.data_dir / "japan_postal_areas.parquet"
    expected_bytes = areas_p.read_bytes()
    expected_sha = hashlib.sha256(expected_bytes).hexdigest()
    url = (
        f"{hf_url}/datasets/Krekun/jp-postal-polygons/resolve/"
        f"{state.commit_sha}/japan_postal_areas.parquet"
    )

    # Parallel Range download with small part_size
    state.requests_log.clear()
    dest_dir = tmp_path / "dl1"
    dest_dir.mkdir()
    tmp_file, total, digest = _download_to_temp(
        url,
        dest_dir,
        expected_sha256=expected_sha,
        expected_size=len(expected_bytes),
        parallel_threshold=1024,
        part_size=2048,
        max_workers=3,
    )
    assert total == len(expected_bytes)
    assert digest == expected_sha
    assert tmp_file.read_bytes() == expected_bytes
    assert len(state.requests_log) > 1

    # Server ignores Range (200 OK fallback)
    state.support_range = False
    state.requests_log.clear()
    dest_dir2 = tmp_path / "dl2"
    dest_dir2.mkdir()
    tmp_file2, total2, digest2 = _download_to_temp(
        url,
        dest_dir2,
        expected_sha256=expected_sha,
        expected_size=len(expected_bytes),
        parallel_threshold=1024,
        part_size=2048,
        max_workers=3,
    )
    assert total2 == len(expected_bytes)
    assert digest2 == expected_sha
    assert tmp_file2.read_bytes() == expected_bytes
    assert len(state.requests_log) == 1

    # Corrupted parallel download raises IntegrityError and cleans up temp files
    state.support_range = True
    state.corrupt_hf_file = "japan_postal_areas.parquet"
    dest_dir3 = tmp_path / "dl3"
    dest_dir3.mkdir()
    with pytest.raises(IntegrityError):
        _download_to_temp(
            url,
            dest_dir3,
            expected_sha256=expected_sha,
            expected_size=len(expected_bytes),
            parallel_threshold=1024,
            part_size=2048,
            max_workers=3,
        )
    assert list(dest_dir3.glob(".tmp.*")) == []


def test_stream_resume_after_partial_drop(tmp_path: Path) -> None:
    import hashlib
    import http.server
    import threading

    from jp_postal_polygons.cache import _download_to_temp

    payload = b"0123456789abcdef" * 512  # 8192 bytes
    expected_sha = hashlib.sha256(payload).hexdigest()
    attempts = {"count": 0}

    class DropHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            attempts["count"] += 1
            if attempts["count"] == 1:
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload[:3000])
                self.wfile.flush()
                self.connection.close()
                return
            range_hdr = self.headers.get("Range", "")
            assert range_hdr == "bytes=3000-"
            rest = payload[3000:]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes 3000-{len(payload) - 1}/{len(payload)}")
            self.send_header("Content-Length", str(len(rest)))
            self.end_headers()
            self.wfile.write(rest)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), DropHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        dest_dir = tmp_path / "resume_dl"
        dest_dir.mkdir()
        tmp_file, total, digest = _download_to_temp(
            f"http://127.0.0.1:{port}/file.bin",
            dest_dir,
            expected_sha256=expected_sha,
            expected_size=len(payload),
            parallel_threshold=10**9,
        )
        assert attempts["count"] == 2
        assert total == len(payload)
        assert digest == expected_sha
        assert tmp_file.read_bytes() == payload
    finally:
        server.shutdown()
        server.server_close()


def test_parallel_download_aborts_on_part_failure(tmp_path: Path) -> None:
    import http.server
    import threading

    from jp_postal_polygons.cache import _download_to_temp

    total_size = 10240
    part_size = 1024  # 10 parts
    req_count = {"n": 0}
    lock = threading.Lock()

    class FailPartHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            with lock:
                req_count["n"] += 1
            range_hdr = self.headers.get("Range", "")
            spec = range_hdr[len("bytes=") :]
            start_s, _, end_s = spec.partition("-")
            start, end = int(start_s), int(end_s)
            if start >= part_size:
                self.send_response(500)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body = b"a" * (end - start + 1)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{total_size}")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), FailPartHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        dest_dir = tmp_path / "abort_dl"
        dest_dir.mkdir()
        with pytest.raises(DatasetUnavailableError):
            _download_to_temp(
                f"http://127.0.0.1:{port}/file.bin",
                dest_dir,
                expected_sha256="0" * 64,
                expected_size=total_size,
                max_retries=2,
                parallel_threshold=512,
                part_size=part_size,
                max_workers=2,
            )
        assert list(dest_dir.glob(".tmp.*")) == []
        # 1st part + 2 retries for failing part(s), well below 1 + 9*2 = 19
        assert req_count["n"] < 15
    finally:
        server.shutdown()
        server.server_close()


def test_stream_resume_when_expected_size_is_none(tmp_path: Path) -> None:
    import hashlib
    import http.server
    import threading

    from jp_postal_polygons.cache import _download_to_temp

    payload = b"xyz98765" * 1024  # 8192 bytes
    expected_sha = hashlib.sha256(payload).hexdigest()
    attempts = {"count": 0}

    class DropWithContentLengthHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            attempts["count"] += 1
            if attempts["count"] == 1:
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload[:2500])
                self.wfile.flush()
                self.connection.close()
                return
            assert self.headers.get("Range") == "bytes=2500-"
            rest = payload[2500:]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes 2500-{len(payload) - 1}/{len(payload)}")
            self.send_header("Content-Length", str(len(rest)))
            self.end_headers()
            self.wfile.write(rest)

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), DropWithContentLengthHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        dest_dir = tmp_path / "resume_none"
        dest_dir.mkdir()
        tmp_file, total, digest = _download_to_temp(
            f"http://127.0.0.1:{port}/file.bin",
            dest_dir,
            expected_sha256=expected_sha,
            expected_size=None,
            parallel_threshold=10**9,
        )
        assert attempts["count"] == 2
        assert total == len(payload)
        assert digest == expected_sha
        assert tmp_file.read_bytes() == payload
    finally:
        server.shutdown()
        server.server_close()
