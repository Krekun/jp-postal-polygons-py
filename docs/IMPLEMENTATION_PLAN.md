# `jp-postal-polygons` (v0.1.0) 実装計画・要件仕様

## 1. 目的・範囲・確定事項

既存の日本郵便番号推定ポリゴンデータ（[jp-postal-polygons](https://github.com/Krekun/jp-postal-polygons)）を、Python から短いコードで取得・検索・分析できるようにする軽量ライブラリを実装する。**上流リポジトリの変更は一切不要**とし、現行公開版（`v2026.12.1`）の配布物・API そのままに動作する設計とする。

- **対象環境**: Python 3.11 以上、Windows / macOS / Linux
- **公開リポジトリ**: `Krekun/jp-postal-polygons-py`（最初から Public）
- **PyPI 配布名**: `jp-postal-polygons`（公開前に空きを確認）
- **Python import 名**: `jp_postal_polygons`（`src/jp_postal_polygons/`、既存 builder と共存可能）
- **ライセンス**: コード MIT / データ CC BY 4.0
- **対象外**: データの生成、住所正規化、独自 GIS 演算、地図描画、独自 API サーバー、JS SDK 実装（将来の JS SDK とは配布仕様と検索結果の意味を共有する）

---

## 2. 上流 `v2026.12.1` そのまま対応のデータソース・カタログ設計

### 2.1 現行上流アセット（`v2026.12.1`）

- **オンライン優先配布元**: Hugging Face Datasets（`Krekun/jp-postal-polygons`）
- **補助フォールバック**: GitHub Releases（`Krekun/jp-postal-polygons`）
- 現行 `v2026.12.1` に含まれる主要ファイル:
  - `japan_postal_areas.parquet`（`areas`: 約 272.9MB、28列、EPSG:4326 / OGC:CRS84）
  - `postal_census_crosswalk.parquet`（`crosswalk`: 約 5.6MB）
  - `postal_status.parquet`（`status`: HF 直下 約 1.4MB / GitHub Releases は `extras_v2026.12.1.zip` 内）
  - `metadata.json`（HF `main` およびタグ直下に配置。`dataset_version`, `schema_version`, `license`, `sources.*` 等を保持）
  - `SHA256SUMS.txt`（GitHub Releases に配置。`japan_postal_areas.parquet` と `postal_census_crosswalk.parquet` の SHA-256 を記載し、HF の `lfs.oid` と一致）

### 2.2 バージョン解決・ファイルカタログ・整合性検証

`manifest.json` や `latest.json` は要求せず、既存のエンドポイントとファイルのみで構成する。

- **最新版解決**: `version=None`（オンライン）は HF `resolve/main/metadata.json` を取得し、`dataset_version`（例: `"v2026.12.1"`）を読み取る。HF が全面停止している場合は明示的に失敗する。`version=None, offline=True` はキャッシュに保存された直近の解決済み版（`<cache_dir>/latest.json`）を使用し、記録がなければ `OfflineDataMissingError` を送出する。
- **HF リビジョン固定・ページネーション**: 可能であればタグをコミット SHA に解決し、`metadata.json`・Tree API・ファイル本体を同一リビジョンから取得する。Tree API はページネーションを最後まで辿り、`lfs.oid` が存在する場合のみ SHA-256 として採用する（通常の Git `oid` を SHA-256 として流用しない）。
- **Fallback (GitHub Releases)**: **版解決後の対応アセット（`areas` / `crosswalk`）の代替取得**に限定する。HF でのファイル取得失敗時のみ `releases/download/<version>/SHA256SUMS.txt` を取得し、SHA-256（および HF 側で `lfs.oid` を取得済みの場合はその一致）を検証できたファイルのみダウンロードする。両配布元の期待ハッシュが食い違った場合は `IntegrityError` を送出する。
- **整合性検証**: SHA-256 検証は必須とし、バイト数検証は信頼できる期待サイズがある場合（HF Tree 経由）に実施する。
- **`postal_status.parquet` の扱い**: `v2026.12.1` では HF に単体配置されているが GitHub Releases 単体アセットには含まれない。`status` が配布対象外／未収録の場合は `unknown` として扱う（`not_found` と断定しない）。ただし要求した `status` の通信失敗は `DatasetUnavailableError`、破損は `IntegrityError`、オフライン未取得は `OfflineDataMissingError` とする。
- **ローカル `data_dir`**: そのディレクトリのみを参照する（`offline=False` でも通信ゼロ）。`version` 併記時は `data_dir/metadata.json` が存在し `dataset_version` が一致することを検証する（欠落・不一致時はエラー）。`version` 未指定かつ `metadata.json` 不在時は実スキーマを検査して `dataset_version="unknown"` とする。

### 2.3 属性クエリ（`get()` / `stats()`）と将来拡張性

- **Parquet 列射影**: `get()` と `stats()` はキャッシュ済み `japan_postal_areas.parquet` を PyArrow の列射影（`geometry` 列を除外した属性列のみ）＋フィルタプッシュダウンで読み込み、ジオメトリをメモリにロードしない。`stats(columns=["geometry"])` や未知列指定は `ValueError` とし、フィルタ列（`pref_code` 等）は返却列 `columns` から独立して扱う。`load(columns=...)` で `geometry` が省略された場合は一度だけ自動付与する。
- **将来の軽量化への追従**: v0.1 では `stats.parquet` への自動切替は行わず、`japan_postal_areas.parquet` の列射影に一本化する。将来上流で `japan_postal_areas.parquet` が軽量化されればそのまま恩恵を受ける。
- `load()` / `geometry()` / `locate()` は `japan_postal_areas.parquet` を遅延取得する。`pref` 指定は読み込みフィルタであり、初回の全国ファイル転送量は削減しない。
- `crosswalk()` は `postal_census_crosswalk.parquet` を必要時のみ取得する。

---

## 3. キャッシュ・バージョン・オフライン仕様

- **`Client(version=None, offline=False, cache_dir=None, data_dir=None)`**
  - `import` 時および `Client()` 生成時にネットワーク通信・ディスク書き込み・大規模ロードを行わない。
  - `version=None` は初回使用時に HF `main/metadata.json` から最新版を解決し、そのクライアントの寿命中は版を固定する。モジュール関数は遅延生成した既定クライアントを利用する。
- **`offline=True`**: ネットワーク呼び出しゼロ。キャッシュ欠落時は `OfflineDataMissingError`。
- **`data_dir` 指定時**: `offline=False` でも一切通信を行わないローカル専用モードとする。`version` 併記時は `data_dir/metadata.json`（存在する場合）と一致検証する。不足ファイルを無断取得しない。
- **キャッシュ配置**: `platformdirs.user_cache_dir("jp-postal-polygons")` 配下に版別に分離（`cache_dir` で上書き可能）。
- **ダウンロード安全性とロック**: キャッシュ全体で1つのプロセス間ロック `<cache_dir>/.lock`（削除対象ディレクトリ外）を `filelock.FileLock` で保持し、取得・検証・公開・読み取り・削除を保護する。`urllib.request` によるタイムアウト・限定リトライ、一時ファイル書き込み＋逐次 SHA-256／バイト数検証＋`os.replace()` による atomic rename を行い、データセット単位で検証済み状態を記録する。
- **`download(datasets=None)`**: `datasets=None` の場合は主要データセット（`("areas", "status", "crosswalk")`）を一括取得する（`datasets=[...]` での部分指定も可）。全国ファイル方式のため `pref` 引数は設けず、各データセットの取得結果を `DownloadResult` に記録する。
- **`clear_cache(*, version=None, all=False)`**: 誤削除防止のため `version`（単一安全パス要素として検証）または `all=True` の明示指定を必須とし、`cache_dir` と `data_dir` の重複・包含を事前検査した上でライブラリ所有パス（`versions/`, `latest.json`）のみを削除する。

---

## 4. API・データモデル・例外設計

### 4.1 入力正規化（`normalize.py`）

- 郵便番号: 文字列7桁を正規形とする。半角・全角数字と一般的なハイフン付き形式を受理し、整数（`int`）入力は先頭ゼロ消失防止のため `ValueError` で拒否する。
- 都道府県コード: 2桁文字列（`"01"`〜`"47"`）。市区町村コード: 5桁文字列。
- 複数フィルタは AND、同一フィルタのリストは OR、指定なしは全国。不正入力は `ValueError`。フィルタ結果ゼロは型・列を保持した空の表を返す。

### 4.2 API 一覧（P0）

| API | 要件 | 返却型 |
|---|---|---|
| `get(postal, municipality=None)` | 属性のみ取得。全自治体別レコードと検索状態を返す | `PostalLookup` |
| `stats(pref=None, municipality=None, postal=None, columns=None)` | ジオメトリなし属性表。複合キーの行を維持 | `pandas.DataFrame` |
| `load(pref=None, municipality=None, postal=None, columns=None)` | 推定境界付きデータ。`geometry` と CRS を維持 | `geopandas.GeoDataFrame` |
| `geometry(postal, municipality=None)` | 対象レコードの境界。無断 union しない | `dict` (GeoJSON FeatureCollection) |
| `locate(*, lat, lon, pref=None)` | キーワード専用 `lat`/`lon`、`STRtree` + `covers` 包含判定 | `LocationResult` |
| `crosswalk(pref=None, municipality=None, postal=None, include_unallocated=True)` | 既存按分表を読み込む。未配分 NULL 行を既定で保持 | `pandas.DataFrame` |
| `info()` | データ版、時点、出典、ライセンス、キャッシュ状況 | `DatasetInfo` |
| `download(datasets=None)` | 事前取得（既定は `("areas", "status", "crosswalk")`） | `DownloadResult` |
| `cache_info()` | キャッシュ状態 | `CacheInfo` |
| `clear_cache(*, version=None, all=False)` | 指定版または全キャッシュ削除 | `None` |

### 4.3 返却モデルと欠損・状態判定

- **`PostalLookup`**: `postal_code`, `status`, `records` (`tuple[PostalRecord, ...]`), `population_est`, `households_est`, `is_partial`, `dataset_version`, `quality_flags`, `population_complete`, `households_complete`, `search_scope`, `warnings`。
  - 返却行が0件（自治体フィルタで0件を含む）の場合、`records=()`、`population_est=None`、`households_est=None`、`population_complete=False`、`households_complete=False` とし、空集合の `sum()` や `all()` を返さない。
  - 返却行の人口・世帯数は指標ごとに独立して集計し、1件でも欠損（NULL / NaN）がある指標はトップレベル値を `None`、`*_complete=False` とする。`is_partial`（区域の収録完全性）と数値列の欠損有無は別々に扱う。
  - 収録状態は `found` / `partial` / `deferred` / `excluded` / `not_found` / `unknown`。主地図に存在しないだけで `not_found` とせず、状態表が検索範囲を網羅する根拠がない場合も `unknown` とする。
- **`LocationResult`**: `status` (`found` / `ambiguous` / `no_match`), `matches`, `dataset_version`, `search_scope`, `warnings`。
  - `lat` / `lon` は有限値・範囲検証（`bool` 拒否）。CRS は OGC:CRS84 相当の経度・緯度順（`Point(lon, lat)`）。
  - `STRtree` は `Client` インスタンス内でスコープ（全国 / `pref`）ごとにメモリキャッシュし、`tree.query(point, predicate="covered_by")`（または候補抽出＋`polygon.covers(point)`）で包含判定する。位置インデックスはフィルタ後の配列と厳密に対応付ける。
  - 境界上・重複は複数候補（`(municipality_code, postal_code)` で決定的ソート）、範囲外は `no_match`（最近傍への自動補完なし、隔離領域等のため「郵便番号なし」と断定しない注記を付与）。
- **`crosswalk`**: `postal` 明示指定時は該当番号のみを返し、NULL 行を無関係な郵便番号へ割り当てない。

### 4.4 例外クラス（`errors.py`）

- `PostalPolygonsError`（基底）
- `OfflineDataMissingError`
- `DatasetUnavailableError`
- `IntegrityError`
- `UnsupportedSchemaError`

---

## 5. パッケージ構成・技術スタック

- ビルド: Hatchling / ツールチェーン: `uv`, `ruff`, `ty`, `pytest`
- 必須依存: `pyarrow`, `pandas`, `geopandas`, `shapely>=2.0`, `platformdirs`, `filelock`（`geo` extra は設けない）

```text
src/jp_postal_polygons/
  __init__.py
  client.py
  models.py
  normalize.py
  source.py
  cache.py
  loader.py
  spatial.py
  errors.py
tests/
examples/
docs/IMPLEMENTATION_PLAN.md
pyproject.toml
README.md
LICENSE
AGENTS.md
```

---

## 6. テスト・検証計画

- **単体テスト（合成フィクスチャ + ローカル HTTP モックサーバー）**:
  - `v2026.12.1` 実スキーマ（28列）準拠の合成 Parquet を使用。
  - 先頭ゼロ（`0600001`）・全角・ハイフン・整数拒否・無効入力。
  - 複数自治体跨ぎ（`6180000`）の複合キー維持、欠損混在時の `None` 集計、状態分類、`stats` と `load` の属性一致。
  - `stats` / `get` で `geometry` 列をロードしないこと。
  - Point-in-Polygon（MultiPolygon、穴、境界上、重複、範囲外、座標順誤り、`STRtree` キャッシュ）。
  - `crosswalk` の NULL 行保持・`include_unallocated=False`・`postal` 明示指定時の NULL 除外。
  - キャッシュヒット時無通信、`offline=True` ネットワーク遮断、`data_dir` ローカル専用、SHA-256 破損検出、並行取得ロック、フォールバック一致検証、`clear_cache` 安全性。
- **実データ統合テスト**: `@pytest.mark.integration` として分離し、`v2026.12.1` の実 URL に対して即座に検証可能にする。
- **検証コマンド**:
  1. `uv sync --dev`
  2. `uv run ruff check .`
  3. `uv run ruff format --check .`
  4. `uv run ty check`
  5. `uv run pytest`
  6. `uv build` および生成 wheel のクリーン環境インストール動作確認
