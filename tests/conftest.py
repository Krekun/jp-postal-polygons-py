"""Shared pytest fixtures: synthetic v2026.12.1 Parquets and local HTTP mock server."""

from __future__ import annotations

import hashlib
import http.server
import json
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from shapely.geometry import MultiPolygon, Polygon


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_synthetic_dataset(target_dir: Path, *, version: str = "v2026.12.1") -> Path:
    """Create synthetic Parquet files matching the real v2026.12.1 schemas."""
    target_dir.mkdir(parents=True, exist_ok=True)

    # Geometries:
    # 1. 0600001 (pref=01, muni=01101): Polygon with a hole (outer [0,0]-[4,4], hole [1,1]-[2,2])
    poly_with_hole = Polygon(
        [(141.0, 43.0), (141.4, 43.0), (141.4, 43.4), (141.0, 43.4), (141.0, 43.0)],
        [[(141.1, 43.1), (141.2, 43.1), (141.2, 43.2), (141.1, 43.2), (141.1, 43.1)]],
    )
    # 2. 6180000 (pref=26, muni=26303): MultiPolygon
    multi_poly = MultiPolygon(
        [
            Polygon([(135.6, 34.8), (135.7, 34.8), (135.7, 34.9), (135.6, 34.9)]),
            Polygon([(135.8, 34.8), (135.9, 34.8), (135.9, 34.9), (135.8, 34.9)]),
        ]
    )
    # 3. 6180000 (pref=27, muni=27210): Shares edge at lon=135.7 with 26303
    shared_edge_poly = Polygon([(135.7, 34.8), (135.8, 34.8), (135.8, 34.9), (135.7, 34.9)])
    # 4. 4500002 (pref=23, muni=23105): Simple polygon around Nagoya Station
    nagoya_poly = Polygon([(136.87, 35.16), (136.90, 35.16), (136.90, 35.18), (136.87, 35.18)])

    rows = [
        {
            "postal_code": "0600001",
            "pref_code": "01",
            "municipality_code": "01101",
            "ward_name": "札幌市中央区",
            "postal_town": "北一条西",
            "is_partial": False,
            "area_m2": 1000.0,
            "centroid_lon": 141.2,
            "centroid_lat": 43.2,
            "repr_lon": 141.2,
            "repr_lat": 43.2,
            "population_est": 500.0,
            "households_est": 250.0,
            "population_density_km2": 500.0,
            "household_density_km2": 250.0,
            "census_year": 2020,
            "boundary_year": 2020,
            "postal_version": "2026.12",
            "dataset_version": version,
            "match_method": "direct",
            "geometry_method": "direct",
            "allocation_method": "direct",
            "confidence_level": "high",
            "quality_flags": "",
            "reference_point_count": 10,
            "source_area_count": 1,
            "geometry": poly_with_hole,
        },
        {
            "postal_code": "6180000",
            "pref_code": "26",
            "municipality_code": "26303",
            "ward_name": "乙訓郡大山崎町",
            "postal_town": "以下に掲載がない場合",
            "is_partial": False,
            "area_m2": 2000.0,
            "centroid_lon": 135.65,
            "centroid_lat": 34.85,
            "repr_lon": 135.65,
            "repr_lat": 34.85,
            "population_est": 100.0,
            "households_est": 40.0,
            "population_density_km2": 50.0,
            "household_density_km2": 20.0,
            "census_year": 2020,
            "boundary_year": 2020,
            "postal_version": "2026.12",
            "dataset_version": version,
            "match_method": "direct",
            "geometry_method": "direct",
            "allocation_method": "direct",
            "confidence_level": "high",
            "quality_flags": "cross_muni",
            "reference_point_count": 5,
            "source_area_count": 2,
            "geometry": multi_poly,
        },
        {
            "postal_code": "6180000",
            "pref_code": "27",
            "municipality_code": "27210",
            "ward_name": "三島郡島本町",
            "postal_town": "以下に掲載がない場合",
            "is_partial": True,
            "area_m2": 1500.0,
            "centroid_lon": 135.75,
            "centroid_lat": 34.85,
            "repr_lon": 135.75,
            "repr_lat": 34.85,
            "population_est": None,  # Missing population!
            "households_est": 60.0,
            "population_density_km2": None,
            "household_density_km2": 40.0,
            "census_year": 2020,
            "boundary_year": 2020,
            "postal_version": "2026.12",
            "dataset_version": version,
            "match_method": "partial",
            "geometry_method": "partial",
            "allocation_method": "area",
            "confidence_level": "medium",
            "quality_flags": "partial_pop_missing",
            "reference_point_count": 3,
            "source_area_count": 1,
            "geometry": shared_edge_poly,
        },
        {
            "postal_code": "4500002",
            "pref_code": "23",
            "municipality_code": "23105",
            "ward_name": "名古屋市中村区",
            "postal_town": "名駅",
            "is_partial": False,
            "area_m2": 3000.0,
            "centroid_lon": 136.885,
            "centroid_lat": 35.17,
            "repr_lon": 136.885,
            "repr_lat": 35.17,
            "population_est": 1240.0,
            "households_est": 700.0,
            "population_density_km2": 413.3,
            "household_density_km2": 233.3,
            "census_year": 2020,
            "boundary_year": 2020,
            "postal_version": "2026.12",
            "dataset_version": version,
            "match_method": "direct",
            "geometry_method": "direct",
            "allocation_method": "direct",
            "confidence_level": "high",
            "quality_flags": "",
            "reference_point_count": 20,
            "source_area_count": 2,
            "geometry": nagoya_poly,
        },
    ]
    gdf = gpd.GeoDataFrame(rows, geometry="geometry", crs="OGC:CRS84")
    gdf.to_parquet(target_dir / "japan_postal_areas.parquet")

    status_df = pd.DataFrame(
        [
            {
                "municipality": "01101",
                "ward_name": "札幌市中央区",
                "postcode": "0600001",
                "town_raw": "北一条西",
                "category": "chome_only",
                "paren_detail": "",
                "matched_polygon_count": 1,
                "match_tiers": "tier2",
                "status": "matched",
            },
            {
                "municipality": "26303",
                "ward_name": "乙訓郡大山崎町",
                "postcode": "6180000",
                "town_raw": "以下に掲載がない場合",
                "category": "remainder",
                "paren_detail": "",
                "matched_polygon_count": 1,
                "match_tiers": "tier3",
                "status": "matched",
            },
            {
                "municipality": "27210",
                "ward_name": "三島郡島本町",
                "postcode": "6180000",
                "town_raw": "以下に掲載がない場合",
                "category": "remainder",
                "paren_detail": "",
                "matched_polygon_count": 1,
                "match_tiers": "tier3",
                "status": "partial_banchi_split",
            },
            {
                "municipality": "13101",
                "ward_name": "千代田区",
                "postcode": "1006090",
                "town_raw": "霞が関ビル",
                "category": "building_floor",
                "paren_detail": "",
                "matched_polygon_count": 0,
                "match_tiers": "",
                "status": "building_floor_excluded",
            },
            {
                "municipality": "13101",
                "ward_name": "千代田区",
                "postcode": "1000099",
                "town_raw": "保留町域",
                "category": "banchi_split",
                "paren_detail": "",
                "matched_polygon_count": 0,
                "match_tiers": "",
                "status": "banchi_split_deferred",
            },
        ]
    )
    pq.write_table(
        pa.Table.from_pandas(status_df, preserve_index=False),
        target_dir / "postal_status.parquet",
    )

    cw_df = pd.DataFrame(
        [
            {
                "postal_code": "4500002",
                "census_key": "231050010",
                "census_year": 2020,
                "postal_version": "2026.12",
                "dataset_version": version,
                "municipality_code": "23105",
                "source_municipality_code": "23105",
                "source_area_m2": 3000.0,
                "intersection_area_m2": 3000.0,
                "area_weight": 1.0,
                "allocation_method": "direct",
                "geometry_method": "direct",
                "quality_flags": "",
            },
            {
                "postal_code": None,
                "census_key": "231050099",
                "census_year": 2020,
                "postal_version": "2026.12",
                "dataset_version": version,
                "municipality_code": "23105",
                "source_municipality_code": "23105",
                "source_area_m2": 500.0,
                "intersection_area_m2": 500.0,
                "area_weight": 1.0,
                "allocation_method": "unallocated",
                "geometry_method": "deferred",
                "quality_flags": "",
            },
        ]
    )
    pq.write_table(
        pa.Table.from_pandas(cw_df, preserve_index=False),
        target_dir / "postal_census_crosswalk.parquet",
    )

    metadata = {
        "dataset_version": version,
        "schema_version": "1.0.0",
        "sources": {
            "estat_year": 2020,
            "postal_version": "2026.12",
        },
        "license": {
            "name": "CC BY 4.0",
            "attribution": "Kuretan",
        },
    }
    (target_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    return target_dir


@dataclass
class MockRemoteState:
    data_dir: Path
    version: str = "v2026.12.1"
    commit_sha: str = "abc123def456"
    hf_down: bool = False
    hf_files_503: bool = False
    paginate_tree: bool = True
    github_hash_mismatch: bool = False
    corrupt_hf_file: str | None = None
    support_range: bool = True
    requests_log: list[str] = field(default_factory=list)


@pytest.fixture()
def synthetic_data_dir(tmp_path: Path) -> Path:
    return build_synthetic_dataset(tmp_path / "synthetic_v2026_12_1")


@pytest.fixture()
def mock_remote(synthetic_data_dir: Path) -> Iterator[tuple[MockRemoteState, str, str]]:
    state = MockRemoteState(data_dir=synthetic_data_dir)
    areas_p = synthetic_data_dir / "japan_postal_areas.parquet"
    status_p = synthetic_data_dir / "postal_status.parquet"
    cw_p = synthetic_data_dir / "postal_census_crosswalk.parquet"

    tree_items = [
        {
            "type": "file",
            "path": "japan_postal_areas.parquet",
            "size": areas_p.stat().st_size,
            "lfs": {"oid": sha256_file(areas_p)},
        },
        {
            "type": "file",
            "path": "postal_census_crosswalk.parquet",
            "size": cw_p.stat().st_size,
            "lfs": {"oid": sha256_file(cw_p)},
        },
        {
            "type": "file",
            "path": "postal_status.parquet",
            "size": status_p.stat().st_size,
            "lfs": {"oid": sha256_file(status_p)},
        },
    ]

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_bytes(self, body: bytes, ctype: str = "application/octet-stream") -> None:
            range_hdr = self.headers.get("Range") if state.support_range else None
            if range_hdr and range_hdr.startswith("bytes="):
                spec = range_hdr[len("bytes=") :].split(",", 1)[0].strip()
                start_s, _, end_s = spec.partition("-")
                total = len(body)
                start = int(start_s) if start_s else 0
                end = int(end_s) if end_s else total - 1
                end = min(end, total - 1)
                if start < 0 or start >= total or end < start:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{total}")
                    self.end_headers()
                    return
                slice_bytes = body[start : end + 1]
                self.send_response(206)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
                self.send_header("Content-Length", str(len(slice_bytes)))
                self.end_headers()
                self.wfile.write(slice_bytes)
                return
            self._send(200, body, ctype)

        def do_GET(self) -> None:  # noqa: N802
            state.requests_log.append(self.path)

            # GitHub Releases endpoints
            gh_prefix = f"/Krekun/jp-postal-polygons/releases/download/{state.version}/"
            if self.path.startswith(gh_prefix):
                fname = self.path[len(gh_prefix) :]
                if fname == "SHA256SUMS.txt":
                    a_hash = "0" * 64 if state.github_hash_mismatch else sha256_file(areas_p)
                    c_hash = sha256_file(cw_p)
                    txt = (
                        f"{a_hash}  japan_postal_areas.parquet\n"
                        f"{c_hash}  postal_census_crosswalk.parquet\n"
                    )
                    self._send(200, txt.encode("utf-8"), "text/plain")
                    return
                fpath = synthetic_data_dir / fname
                if fpath.is_file():
                    self._send(200, fpath.read_bytes(), "application/octet-stream")
                    return
                self._send(404, b"not found", "text/plain")
                return

            # Hugging Face endpoints
            if state.hf_down:
                self._send(503, b"HF down", "text/plain")
                return

            if self.path == "/api/datasets/Krekun/jp-postal-polygons/refs":
                payload = {"tags": [{"name": state.version, "targetCommit": state.commit_sha}]}
                self._send(200, json.dumps(payload).encode("utf-8"))
                return

            tree_prefix = f"/api/datasets/Krekun/jp-postal-polygons/tree/{state.commit_sha}"
            if self.path.startswith(tree_prefix):
                if state.paginate_tree:
                    if "cursor=page2" in self.path:
                        payload = {"items": tree_items[2:]}
                    else:
                        payload = {"items": tree_items[:2], "nextCursor": "page2"}
                    self._send(200, json.dumps(payload).encode("utf-8"))
                else:
                    self._send(200, json.dumps(tree_items).encode("utf-8"))
                return

            for rev in ("main", state.version, state.commit_sha):
                res_prefix = f"/datasets/Krekun/jp-postal-polygons/resolve/{rev}/"
                if self.path.startswith(res_prefix):
                    fname = self.path[len(res_prefix) :]
                    if fname != "metadata.json" and state.hf_files_503:
                        self._send(503, b"HF file 503", "text/plain")
                        return
                    fpath = synthetic_data_dir / fname
                    if fpath.is_file():
                        data = fpath.read_bytes()
                        if state.corrupt_hf_file == fname:
                            data = b"corrupted!" + data[10:]
                        self._send_bytes(data, "application/octet-stream")
                        return
            self._send(404, b"not found", "text/plain")

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    try:
        yield state, base_url, base_url
    finally:
        server.shutdown()
        server.server_close()
