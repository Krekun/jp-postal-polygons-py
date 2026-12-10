"""Tests for special postcodes (building_floor, large_office, po_box) support."""

from __future__ import annotations

import http.server
import json
import threading
import warnings
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import geopandas as gpd
import pyarrow.parquet as pq
import pytest
from shapely.geometry import Point

import jp_postal_polygons as jpp
from conftest import build_synthetic_dataset, sha256_file
from jp_postal_polygons.errors import (
    DatasetUnavailableError,
    OfflineDataMissingError,
    UnsupportedSchemaError,
)
from jp_postal_polygons.source import CATALOG_FORMAT_VERSION, SourceResolver


def build_special_parquet(
    path: Path,
    *,
    unified_col_names: bool = False,
    include_overlap_0600001: bool = False,
) -> Path:
    """Create a synthetic special_postcodes.parquet covering all 3 kinds and edge cases."""
    path.parent.mkdir(parents=True, exist_ok=True)
    postal_col = "postal_code" if unified_col_names else "postcode"
    parent_col = "parent_postal_code" if unified_col_names else "parent_postcode"

    rows: list[dict[str, Any]] = [
        {
            "source": "utf_ken_all",
            "source_version": "2026.12",
            "source_sha256": "a" * 64,
            "source_row": 1,
            "kind": "building_floor",
            postal_col: "1006090",
            "municipality_code": "13101",
            "pref_code": "13",
            "pref_raw": "東京都",
            "city_raw": "千代田区",
            "town_raw": "霞が関ビル（地階・階層不明）",
            "address_detail_raw": None,
            "office_kana_raw": None,
            "office_name_raw": None,
            "is_pobox": False,
            "building_id": "13101:霞が関:霞が関ビル",
            "building_name": "霞が関ビル",
            "floor_label": "地階・階層不明",
            "floor_number": None,
            parent_col: "4500002",
            "location_precision": "postal_area",
            "geocode_method": "parent_polygon_surface",
            "geocode_reason": "matched",
            "geometry": Point(139.748, 35.672),
        },
        {
            "source": "jigyosyo",
            "source_version": "2026.12",
            "source_sha256": "b" * 64,
            "source_row": 10,
            "kind": "large_office",
            postal_col: "0608406",
            "municipality_code": "01101",
            "pref_code": "01",
            "pref_raw": "北海道",
            "city_raw": "札幌市中央区",
            "town_raw": "北１条西",
            "address_detail_raw": "１丁目６番地",
            "office_kana_raw": "ﾎｯｶｲﾄﾞｳﾃﾚﾋﾞ",
            "office_name_raw": "北海道テレビ放送　株式会社",
            "is_pobox": False,
            "building_id": None,
            "building_name": None,
            "floor_label": None,
            "floor_number": None,
            parent_col: None,
            "location_precision": "municipality",
            "geocode_method": "municipality_surface",
            "geocode_reason": "no_match",
            "geometry": Point(141.354, 43.062),
        },
        {
            "source": "jigyosyo",
            "source_version": "2026.12",
            "source_sha256": "b" * 64,
            "source_row": 20,
            "kind": "po_box",
            postal_col: "0608651",
            "municipality_code": "01101",
            "pref_code": "01",
            "pref_raw": "北海道",
            "city_raw": "札幌市中央区",
            "town_raw": "北四条西",
            "address_detail_raw": "１丁目３（札幌中央郵便局私書箱第１６７号）",
            "office_kana_raw": "ﾎｸﾚﾝ",
            "office_name_raw": "ホクレン　農業協同組合連合会",
            "is_pobox": True,
            "building_id": None,
            "building_name": None,
            "floor_label": None,
            "floor_number": None,
            parent_col: None,
            "location_precision": "block",
            "geocode_method": "mlit_20_0a_block",
            "geocode_reason": "matched",
            "geometry": Point(141.351, 43.065),
        },
        # Multi-row postcode intentionally out of sort order, with one null geometry
        {
            "source": "jigyosyo",
            "source_version": "2026.12",
            "source_sha256": "b" * 64,
            "source_row": 31,
            "kind": "large_office",
            postal_col: "1008370",
            "municipality_code": "13101",
            "pref_code": "13",
            "pref_raw": "東京都",
            "city_raw": "千代田区",
            "town_raw": "丸の内",
            "address_detail_raw": "２丁目",
            "office_kana_raw": "ﾋﾞｰｼｬ",
            "office_name_raw": "B株式会社",
            "is_pobox": False,
            "building_id": None,
            "building_name": None,
            "floor_label": None,
            "floor_number": None,
            parent_col: None,
            "location_precision": "town",
            "geocode_method": "mlit_19_0b_oaza",
            "geocode_reason": "ambiguous",
            "geometry": None,
        },
        {
            "source": "jigyosyo",
            "source_version": "2026.12",
            "source_sha256": "b" * 64,
            "source_row": 30,
            "kind": "large_office",
            postal_col: "1008370",
            "municipality_code": "13101",
            "pref_code": "13",
            "pref_raw": "東京都",
            "city_raw": "千代田区",
            "town_raw": "丸の内",
            "address_detail_raw": "１丁目",
            "office_kana_raw": "ｴｰｼｬ",
            "office_name_raw": "A株式会社",
            "is_pobox": False,
            "building_id": None,
            "building_name": None,
            "floor_label": None,
            "floor_number": None,
            parent_col: None,
            "location_precision": "block",
            "geocode_method": "mlit_20_0a_block",
            "geocode_reason": "matched",
            "geometry": Point(139.766, 35.681),
        },
    ]

    if include_overlap_0600001:
        rows.append(
            {
                "source": "jigyosyo",
                "source_version": "2026.12",
                "source_sha256": "b" * 64,
                "source_row": 99,
                "kind": "large_office",
                postal_col: "0600001",
                "municipality_code": "01101",
                "pref_code": "01",
                "pref_raw": "北海道",
                "city_raw": "札幌市中央区",
                "town_raw": "北一条西",
                "address_detail_raw": "１丁目",
                "office_kana_raw": "ｵｰﾊﾞｰﾗｯﾌﾟ",
                "office_name_raw": "重複テスト株式会社",
                "is_pobox": False,
                "building_id": None,
                "building_name": None,
                "floor_label": None,
                "floor_number": None,
                parent_col: None,
                "location_precision": "block",
                "geocode_method": "mlit_20_0a_block",
                "geocode_reason": "matched",
                "geometry": Point(141.35, 43.06),
            }
        )

    gdf = gpd.GeoDataFrame(rows, geometry="geometry", crs="OGC:CRS84")
    gdf["floor_number"] = gdf["floor_number"].astype("Int16")
    gdf.to_parquet(path)
    return path


def build_synthetic_dataset_with_special(
    target_dir: Path,
    *,
    version: str = "v2026.12.3",
    special_schema_version: str = "1.0.0",
    unified_col_names: bool = False,
    include_overlap_0600001: bool = False,
) -> Path:
    build_synthetic_dataset(target_dir, version=version)
    special_dir = target_dir / "special"
    build_special_parquet(
        special_dir / "special_postcodes.parquet",
        unified_col_names=unified_col_names,
        include_overlap_0600001=include_overlap_0600001,
    )
    special_meta = {
        "dataset_version": version,
        "schema_version": special_schema_version,
        "postal_version": "2026.12",
        "sources": ["building-floor", "jigyosyo"],
    }
    (special_dir / "metadata.json").write_text(json.dumps(special_meta, indent=2), encoding="utf-8")
    return target_dir


@dataclass
class SpecialMockState:
    data_dir: Path
    version: str = "v2026.12.3"
    commit_sha: str = "deadbeef1234"
    hf_down: bool = False
    special_subtree_503: bool = False
    expose_special: bool = True
    areas_sha_override: str | None = None
    requests_log: list[str] = field(default_factory=list)


@pytest.fixture()
def special_mock_remote(tmp_path: Path) -> Iterator[tuple[SpecialMockState, str]]:
    data_dir = build_synthetic_dataset_with_special(tmp_path / "remote_v2026_12_3")
    state = SpecialMockState(data_dir=data_dir)
    areas_p = data_dir / "japan_postal_areas.parquet"
    status_p = data_dir / "postal_status.parquet"
    cw_p = data_dir / "postal_census_crosswalk.parquet"
    sp_p = data_dir / "special" / "special_postcodes.parquet"
    sp_meta_p = data_dir / "special" / "metadata.json"

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            state.requests_log.append(self.path)
            if state.hf_down:
                self._send(503, b"HF down", "text/plain")
                return

            if self.path == "/api/datasets/Krekun/jp-postal-polygons/refs":
                payload = {"tags": [{"name": state.version, "targetCommit": state.commit_sha}]}
                self._send(200, json.dumps(payload).encode("utf-8"))
                return

            tree_base = f"/api/datasets/Krekun/jp-postal-polygons/tree/{state.commit_sha}"
            if self.path == f"{tree_base}/special":
                if state.special_subtree_503:
                    self._send(503, b"subtree 503", "text/plain")
                    return
                items = [
                    {
                        "type": "file",
                        "path": "special/metadata.json",
                        "size": sp_meta_p.stat().st_size,
                    },
                    {
                        "type": "file",
                        "path": "special/special_postcodes.parquet",
                        "size": sp_p.stat().st_size,
                        "lfs": {"oid": sha256_file(sp_p)},
                    },
                ]
                self._send(200, json.dumps(items).encode("utf-8"))
                return

            if self.path == tree_base:
                areas_sha = state.areas_sha_override or sha256_file(areas_p)
                items: list[dict[str, Any]] = [
                    {
                        "type": "file",
                        "path": "japan_postal_areas.parquet",
                        "size": areas_p.stat().st_size,
                        "lfs": {"oid": areas_sha},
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
                if state.expose_special:
                    items.append({"type": "directory", "path": "special", "size": 0})
                self._send(200, json.dumps(items).encode("utf-8"))
                return

            for rev in ("main", state.version, state.commit_sha):
                res_prefix = f"/datasets/Krekun/jp-postal-polygons/resolve/{rev}/"
                if self.path.startswith(res_prefix):
                    rel = self.path[len(res_prefix) :]
                    fpath = data_dir / rel
                    if fpath.is_file():
                        self._send(200, fpath.read_bytes(), "application/octet-stream")
                        return
            self._send(404, b"not found", "text/plain")

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    try:
        yield state, base_url
    finally:
        server.shutdown()
        server.server_close()


def test_get_special_postcodes_filters_aliases_and_null_geometry(tmp_path: Path) -> None:
    data_dir = build_synthetic_dataset_with_special(tmp_path / "data")
    client = jpp.Client(data_dir=data_dir)

    all_df = client.get_special_postcodes()
    assert not isinstance(all_df, gpd.GeoDataFrame)
    assert len(all_df) == 5
    assert "postal_code" in all_df.columns
    assert "parent_postal_code" in all_df.columns
    assert "geometry" not in all_df.columns

    # Filter by kind (single & sequence), prefecture, postal_code with hyphen/full-width
    bf_df = client.get_special_postcodes(kind="building_floor")
    assert list(bf_df["postal_code"]) == ["1006090"]
    assert list(bf_df["parent_postal_code"]) == ["4500002"]

    office_pobox = client.get_special_postcodes(prefecture="01", kind=["large_office", "po_box"])
    assert set(office_pobox["postal_code"]) == {"0608406", "0608651"}

    hyphen_df = client.get_special_postcodes(postal_code="０６０－８４０６")
    assert list(hyphen_df["postal_code"]) == ["0608406"]

    # variables= accepts canonical names and raw aliases
    alias_df = client.get_special_postcodes(
        postal_code="100-6090",
        variables=["postcode", "parent_postcode", "kind"],
    )
    assert list(alias_df.columns) == ["postal_code", "parent_postal_code", "kind"]

    bad_kind: Any = "invalid_kind"
    with pytest.raises(ValueError, match="Invalid kind"):
        client.get_special_postcodes(kind=bad_kind)

    # geometry=True preserves null Point geometry without error
    gdf = client.get_special_postcodes(postal_code="100-8370", geometry=True)
    assert isinstance(gdf, gpd.GeoDataFrame)
    assert gdf.crs is not None
    assert len(gdf) == 2
    assert int(gdf.geometry.isna().sum()) == 1
    assert int(gdf.geometry.notna().sum()) == 1


def test_special_postcodes_unified_schema_compatibility(tmp_path: Path) -> None:
    data_dir = build_synthetic_dataset_with_special(tmp_path / "unified", unified_col_names=True)
    client = jpp.Client(data_dir=data_dir)

    df = client.get_special_postcodes(postal_code="100-6090")
    assert list(df["postal_code"]) == ["1006090"]
    assert list(df["parent_postal_code"]) == ["4500002"]


def test_geometry_never_loaded_in_get_area_and_non_geo_special(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = build_synthetic_dataset_with_special(tmp_path / "data")
    client = jpp.Client(data_dir=data_dir)

    orig_read_table = pq.read_table
    read_columns_log: list[list[str] | None] = []

    def spy_read_table(*args: Any, **kwargs: Any) -> Any:
        read_columns_log.append(kwargs.get("columns"))
        return orig_read_table(*args, **kwargs)

    monkeypatch.setattr(pq, "read_table", spy_read_table)

    res = client.get_area("100-6090", include_special=True)
    assert res.status == "special"
    df = client.get_special_postcodes(prefecture="13", geometry=False)
    assert len(df) == 3

    assert read_columns_log
    for cols in read_columns_log:
        if cols is not None:
            assert "geometry" not in cols


def test_get_area_include_special_semantics_and_precedence(tmp_path: Path) -> None:
    data_dir = build_synthetic_dataset_with_special(tmp_path / "data", include_overlap_0600001=True)
    client = jpp.Client(data_dir=data_dir)

    # include_special=False: backwards-compatible, plus hint warning on building_floor_excluded
    excl = client.get_area("100-6090", include_special=False)
    assert excl.status == "excluded"
    assert excl.special_records == ()
    assert any("include_special=True" in w for w in excl.warnings)

    # include_special=True: building_floor -> status="special"
    bf = client.get_area("100-6090", include_special=True)
    assert bf.status == "special"
    assert bf.records == ()
    assert len(bf.special_records) == 1
    assert bf.special_records[0].kind == "building_floor"
    assert bf.special_records[0].parent_postal_code == "4500002"
    assert bf.population_est is None
    assert bf.population_complete is False

    # large_office & po_box -> status="special"
    lo = client.get_area("060-8406", include_special=True)
    assert lo.status == "special"
    assert lo.special_records[0].kind == "large_office"

    pb = client.get_area("060-8651", include_special=True)
    assert pb.status == "special"
    assert pb.special_records[0].kind == "po_box"
    assert pb.special_records[0].is_pobox is True

    # Multi-row deterministic ordering (A株式会社 before B株式会社)
    multi = client.get_area("100-8370", include_special=True)
    assert multi.status == "special"
    assert [r.office_name_raw for r in multi.special_records] == ["A株式会社", "B株式会社"]

    # municipality narrowing applies to special_records
    narrowed = client.get_area("100-8370", municipality="01101", include_special=True)
    assert narrowed.status == "not_found"
    assert narrowed.special_records == ()

    # Parent polygon (4500002) -> status="found" + warning about contained building_floor
    parent = client.get_area("450-0002", include_special=True)
    assert parent.status == "found"
    assert parent.population_est == pytest.approx(1240.0)
    assert any("building-floor special postcode" in w for w in parent.warnings)

    # Primary found + overlapping special row -> primary status wins, special_records populated
    overlap = client.get_area("060-0001", include_special=True)
    assert overlap.status == "found"
    assert len(overlap.records) == 1
    assert len(overlap.special_records) == 1
    assert overlap.special_records[0].office_name_raw == "重複テスト株式会社"

    # Deferred with no special match stays deferred
    deferred = client.get_area("100-0099", include_special=True)
    assert deferred.status == "deferred"
    assert deferred.special_records == ()


def test_get_area_special_when_postal_status_missing(tmp_path: Path) -> None:
    data_dir = build_synthetic_dataset_with_special(tmp_path / "no_status")
    (data_dir / "postal_status.parquet").unlink()
    client = jpp.Client(data_dir=data_dir)

    res = client.get_area("060-8406", include_special=True)
    assert res.status == "special"
    assert len(res.special_records) == 1
    assert any("postal_status.parquet is unavailable" in w for w in res.warnings)


def test_v010_catalog_lazy_upgrade_and_zero_extra_requests(
    special_mock_remote: tuple[SpecialMockState, str],
    tmp_path: Path,
) -> None:
    state, base_url = special_mock_remote
    cache_dir = tmp_path / "cache"
    resolver = SourceResolver(hf_base_url=base_url, github_base_url=base_url)

    # Seed a v0.1.0 format-1 cache (areas + status cached, no catalog_format_version, no special)
    vdir = cache_dir / "versions" / state.version
    vdir.mkdir(parents=True, exist_ok=True)
    for fname in ("japan_postal_areas.parquet", "postal_status.parquet"):
        (vdir / fname).write_bytes((state.data_dir / fname).read_bytes())

    v1_catalog = {
        "dataset_version": state.version,
        "revision": state.commit_sha,
        "schema_version": "1.0.0",
        "metadata": json.loads((state.data_dir / "metadata.json").read_text(encoding="utf-8")),
        "files": {
            "areas": {
                "logical_name": "areas",
                "filename": "japan_postal_areas.parquet",
                "sha256": sha256_file(state.data_dir / "japan_postal_areas.parquet"),
                "size": (state.data_dir / "japan_postal_areas.parquet").stat().st_size,
                "hf_url": (
                    f"{base_url}/datasets/Krekun/jp-postal-polygons/resolve/"
                    f"{state.commit_sha}/japan_postal_areas.parquet"
                ),
                "github_url": None,
            },
            "status": {
                "logical_name": "status",
                "filename": "postal_status.parquet",
                "sha256": sha256_file(state.data_dir / "postal_status.parquet"),
                "size": (state.data_dir / "postal_status.parquet").stat().st_size,
                "hf_url": (
                    f"{base_url}/datasets/Krekun/jp-postal-polygons/resolve/"
                    f"{state.commit_sha}/postal_status.parquet"
                ),
                "github_url": None,
            },
        },
    }
    (vdir / "catalog.json").write_text(json.dumps(v1_catalog), encoding="utf-8")
    (vdir / "verified.json").write_text(
        json.dumps(
            {
                "areas": {
                    "filename": "japan_postal_areas.parquet",
                    "sha256": "0" * 64,  # Stale hash to test invalidation on refresh
                    "bytes": (vdir / "japan_postal_areas.parquet").stat().st_size,
                },
                "status": {
                    "filename": "postal_status.parquet",
                    "sha256": sha256_file(state.data_dir / "postal_status.parquet"),
                    "bytes": (vdir / "postal_status.parquet").stat().st_size,
                },
            }
        ),
        encoding="utf-8",
    )

    # 1. Existing workflows make ZERO HTTP requests against v0.1.0 cache
    c1 = jpp.Client(version=state.version, cache_dir=cache_dir, _resolver=resolver)
    df = c1.get_statistics(postal_code="450-0002")
    assert len(df) == 1
    area = c1.get_area("450-0002", include_special=False)
    assert area.status == "found"
    assert state.requests_log == []

    # 2. Offline mode with v0.1.0 catalog: get_area(include_special=True) warns & falls back;
    #    get_special_postcodes() raises OfflineDataMissingError
    c_off = jpp.Client(version=state.version, offline=True, cache_dir=cache_dir, _resolver=resolver)
    fb = c_off.get_area("100-6090", include_special=True)
    assert fb.status == "excluded"
    assert any("special_postcodes.parquet is unavailable" in w for w in fb.warnings)
    with pytest.raises(OfflineDataMissingError):
        c_off.get_special_postcodes()

    # 3. Online mode with HF down: get_area(include_special=True) falls back gracefully with warning
    state.hf_down = True
    c_down = jpp.Client(version=state.version, cache_dir=cache_dir, _resolver=resolver)
    fb_down = c_down.get_area("100-6090", include_special=True)
    assert fb_down.status == "excluded"
    assert any("Failed to refresh cached catalog" in w for w in fb_down.warnings)

    # 4. Online mode with HF up: requesting special lazily upgrades catalog to format 2
    #    and invalidates stale verified.json entry for areas
    state.hf_down = False
    c_up = jpp.Client(version=state.version, cache_dir=cache_dir, _resolver=resolver)
    sp_df = c_up.get_special_postcodes(postal_code="100-6090")
    assert len(sp_df) == 1

    saved_cat = json.loads((vdir / "catalog.json").read_text(encoding="utf-8"))
    assert saved_cat["catalog_format_version"] == CATALOG_FORMAT_VERSION
    assert "special" in saved_cat["files"]
    assert saved_cat["files"]["special"]["remote_path"] == "special/special_postcodes.parquet"

    verified = json.loads((vdir / "verified.json").read_text(encoding="utf-8"))
    assert "areas" not in verified  # Stale SHA-256 entry was invalidated
    assert "status" in verified
    assert "special" in verified


def test_subtree_fetch_failure_not_cached(
    special_mock_remote: tuple[SpecialMockState, str],
    tmp_path: Path,
) -> None:
    state, base_url = special_mock_remote
    state.special_subtree_503 = True
    cache_dir = tmp_path / "cache"
    resolver = SourceResolver(hf_base_url=base_url, github_base_url=base_url)

    client = jpp.Client(version=state.version, cache_dir=cache_dir, _resolver=resolver)
    with pytest.raises(DatasetUnavailableError):
        client.get_metadata()

    assert not (cache_dir / "versions" / state.version / "catalog.json").exists()


def test_pre_v2026_12_3_without_special_and_offline_uncached(
    special_mock_remote: tuple[SpecialMockState, str],
    tmp_path: Path,
) -> None:
    state, base_url = special_mock_remote
    state.expose_special = False
    cache_dir = tmp_path / "cache_no_special"
    resolver = SourceResolver(hf_base_url=base_url, github_base_url=base_url)

    client = jpp.Client(version=state.version, cache_dir=cache_dir, _resolver=resolver)
    dl = client.download()
    assert "special" in dl.unavailable
    assert "areas" in dl.downloaded

    res = client.get_area("100-6090", include_special=True)
    assert res.status == "excluded"
    assert any("special_postcodes.parquet is unavailable" in w for w in res.warnings)

    with pytest.raises(DatasetUnavailableError):
        client.get_special_postcodes()

    # Now test format-2 catalog WITH special, but offline and uncached -> OfflineDataMissingError
    state.expose_special = True
    cache_dir2 = tmp_path / "cache_with_special"
    c_online = jpp.Client(version=state.version, cache_dir=cache_dir2, _resolver=resolver)
    c_online.download(datasets=["areas", "status"])

    c_offline = jpp.Client(
        version=state.version, offline=True, cache_dir=cache_dir2, _resolver=resolver
    )
    with pytest.raises(OfflineDataMissingError):
        c_offline.get_area("100-6090", include_special=True)


def test_data_dir_layouts_and_special_schema_validation(tmp_path: Path) -> None:
    # 1. Flat layout
    flat_dir = tmp_path / "flat"
    build_synthetic_dataset(flat_dir, version="v2026.12.3")
    build_special_parquet(flat_dir / "special_postcodes.parquet")
    c_flat = jpp.Client(data_dir=flat_dir)
    assert len(c_flat.get_special_postcodes()) == 5

    # 2. Both nested and flat -> prefers nested with UserWarning
    both_dir = build_synthetic_dataset_with_special(tmp_path / "both")
    build_special_parquet(both_dir / "special_postcodes.parquet")
    c_both = jpp.Client(data_dir=both_dir)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        meta = c_both.get_metadata()
    assert "special" in meta.available_datasets
    assert any(issubclass(w.category, UserWarning) for w in caught)

    # 3. Incompatible special/metadata.json schema_version raises UnsupportedSchemaError
    bad_dir = build_synthetic_dataset_with_special(
        tmp_path / "bad_schema", special_schema_version="2.0.0"
    )
    c_bad = jpp.Client(data_dir=bad_dir)
    with pytest.raises(UnsupportedSchemaError):
        c_bad.get_metadata()
