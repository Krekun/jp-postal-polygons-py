# jp-postal-polygons

日本全国の7桁郵便番号エリアの推定境界・人口・世帯数を Python から取得する軽量ライブラリ。

[jp-postal-polygons](https://github.com/Krekun/jp-postal-polygons) の公開データを利用し、必要なファイルをオンラインで取得・キャッシュします。API キー不要。取得済みデータやローカルファイルを指定した完全オフライン利用にも対応します。

## インストール

```bash
pip install jp-postal-polygons
# または uv を利用する場合
uv add jp-postal-polygons
```

GeoPandas・Shapely は標準依存です。追加インストールなしでポリゴン取得・空間検索ができます。

## クイックスタート

> **Note:** 初回利用時は、1つの郵便番号のみを照会する場合（`get_area()` / `get_population()` 等を含む）でも、全国の `japan_postal_areas.parquet`（約 273 MB）をキャッシュへダウンロードします。2回目以降はキャッシュから高速に読み込みます。

```python
import jp_postal_polygons as jpp

# 郵便番号の推定境界を GeoDataFrame として取得
gdf = jpp.get_geography(postal_code="450-0002")
print(gdf.geometry, gdf.crs)
```

### 人口・世帯数・統計と境界の取得

```python
import jp_postal_polygons as jpp

# 1つの郵便番号の詳細属性・収録状態を取得（ジオメトリなし）
area = jpp.get_area("450-0002")
print(area.status, area.population_est, area.households_est)

# 愛知県の推計人口を DataFrame で取得（軽量・ジオメトリをロードしない）
pop_df = jpp.get_population(prefecture="23")

# geometry=True を指定すると、境界ポリゴン付きの GeoDataFrame を返す
pop_gdf = jpp.get_population(prefecture="23", geometry=True)
pop_gdf.plot(column="population_est", legend=True)

# 世帯数や任意の統計項目を指定して取得
hh_df = jpp.get_households(prefecture="23")
stats_df = jpp.get_statistics(
    prefecture="23",
    variables=["postal_code", "population_est", "households_est", "area_m2"],
)

# 郵便番号の GeoJSON FeatureCollection（自治体別 Feature を無断 union せず保持）
fc = jpp.get_geojson("450-0002")
```

## 座標から推定郵便番号を検索

```python
result = jpp.locate(lat=35.1709, lon=136.8815)
print(result.status, result.matches)
```

境界上や重複領域では複数候補（`status="ambiguous"`）を返します。検索結果は推定区域に基づき、正式な配達先郵便番号を保証しません。

## 特殊郵便番号（高層ビル階層別・大口事業所・私書箱）

データセット `v2026.12.3` 以降では、2D 町域ポリゴンに含まれない **高層ビル階層別（`building_floor`）**・**大口事業所個別番号（`large_office`）**・**私書箱（`po_box`）** を代表点データとして取得できます（約 2 MB、人口・世帯数・面積列なし）。

```python
import jp_postal_polygons as jpp

# 特殊郵便番号を一覧取得（geometry=False は軽量な DataFrame）
df = jpp.get_special_postcodes(prefecture="13", kind="building_floor")

# geometry=True で代表点（Point, OGC:CRS84）付きの GeoDataFrame を取得
gdf = jpp.get_special_postcodes(postal_code="060-8406", geometry=True)

# get_area() に include_special=True を指定すると、特殊郵便番号も解決して special_records に格納
area = jpp.get_area("980-6001", include_special=True)
print(area.status, area.special_records[0].building_name, area.special_records[0].floor_label)
```

- 座標は街区・町字・親郵便番号面・自治体面の代表点であり、測量実測座標ではありません。
- `get_area(..., include_special=True)` で親町域ポリゴン（例: `980-0021`）を照会した場合、高層ビル階層別郵便番号を内包していれば `warnings` に件数が通知されます。

## 面積按分と国勢調査ウェイト表（`get_census_weights`）とは？

### なぜ「面積按分」が必要なのか
日本の**郵便番号エリア**と**国勢調査の小地域（町丁・字等）**は、境界線が1対1で一致しません。1つの小地域が複数の郵便番号にまたがったり、逆に1つの郵便番号が複数の小地域にまたがったりします。

そこで、小地域ポリゴンと郵便番号ポリゴンが**重なり合う面積の割合（`area_weight`）**に応じて、国勢調査の統計値（人口・世帯数など）を郵便番号側へ比例配分する手法を**面積按分（area-weighted apportionment）**と呼びます。

```text
[国勢調査 小地域 (census_key)] ──(重なり面積の割合 area_weight)──▶ [郵便番号 (postal_code)]
   例: 65歳以上人口 = 100人        area_weight = 0.60             ▶ 60人 を配分
                                   area_weight = 0.40             ▶ 40人 を配分
```

### 独自の国勢調査データを郵便番号単位へ集計する例
`get_census_weights()` を使うと、本ライブラリに収録されている総人口・世帯数以外の**任意の国勢調査小地域データ**（例：年齢別人口、就業者数など）も郵便番号単位へ変換できます。

```python
import jp_postal_polygons as jpp

# 愛知県の面積按分ウェイト表を取得
weights = jpp.get_census_weights(prefecture="23")

# 例: 手元の国勢調査小地域データ (census_key, elderly_pop) を結合して郵便番号別に集計
merged = weights.merge(census_df, on="census_key", how="left")
merged["elderly_est"] = merged["elderly_pop"] * merged["area_weight"]
by_postal = merged.groupby("postal_code", dropna=False)["elderly_est"].sum()
```

- 既定（`include_unallocated=True`）では、主地図の郵便番号に割り当てられなかった小地域行（`postal_code` が `NULL`）も保持します。これにより、市区町村単位の合計値が元の国勢調査と一致します（`postal_code` を明示指定した場合は `NULL` 行を含みません）。
- コード類（`prefecture` / `municipality` / `postal_code`）は先頭ゼロ保持のため**必ず文字列**で指定してください（`int` は `ValueError` になります）。

## オフライン・バージョン固定

```python
client = jpp.Client(version="v2026.12.1")
client.download()  # 全国ファイルを一括取得（datasets=[...] で部分指定も可）

# 取得済みデータのみ使う（完全ゼロ通信）
client = jpp.Client(version="v2026.12.1", offline=True)
gdf = client.get_geography(prefecture="23")

# 展開済みのローカルディレクトリを利用する（完全ゼロ通信）
client = jpp.Client(data_dir="./dist/v2026.12.1", offline=True)
gdf = client.get_geography(prefecture="23")
```

オンライン利用時も検索する住所・座標を外部 API へ送信しません。静的ファイルの取得先には通常の HTTP 接続情報が伝わります。

## API 一覧

| API | 内容 | 返却型 |
|---|---|---|
| `get_geography(...)` | 推定境界ポリゴン | `geopandas.GeoDataFrame` |
| `get_statistics(..., geometry=False)` | 統計・属性表（`geometry=True` で境界付き） | `DataFrame` / `GeoDataFrame` |
| `get_population(..., geometry=False)` | 推計人口・人口密度 | `DataFrame` / `GeoDataFrame` |
| `get_households(..., geometry=False)` | 推計世帯数・世帯密度 | `DataFrame` / `GeoDataFrame` |
| `get_area(postal_code, municipality=None, *, include_special=False)` | 単一郵便番号の詳細属性・収録状態（`include_special=True` で特殊系も照会） | `PostalLookup` |
| `get_special_postcodes(..., geometry=False)` | 特殊郵便番号（高層ビル階層別・大口事業所・私書箱） | `DataFrame` / `GeoDataFrame` |
| `get_geojson(postal_code, municipality=None)` | 対象レコードの境界（無断 union なし） | GeoJSON `FeatureCollection` |
| `locate(*, lat, lon, prefecture=None)` | 推定境界による包含検索 | `LocationResult` |
| `get_census_weights(...)` | 国勢調査小地域との面積按分ウェイト表 | `pandas.DataFrame` |
| `get_metadata()` | バージョン・データ時点・出典 | `DatasetInfo` |
| `download(datasets=None)` | オフライン用データ取得 | `DownloadResult` |
| `cache_info()` | キャッシュ状態 | `CacheInfo` |
| `clear_cache(*, version=None, all=False)` | 指定バージョンまたは全キャッシュ削除 | `None` |

## データ取得と依存関係

初回は必要なデータのみ Hugging Face から取得し、以後はバージョン別ローカルキャッシュを利用します。既定クライアントは初回利用時にデータ版を固定します。`offline=True` は通信を一切行いません。

- `get_area()` / `get_statistics(geometry=False)` / `get_population(geometry=False)` / `get_households(geometry=False)`：キャッシュ済み `japan_postal_areas.parquet` から属性列のみを列射影で読み込み（ジオメトリはロードしません）。収録状態の判定には必要に応じて `postal_status.parquet` も使用します。
- `get_geography()` / `get_geojson()` / `locate()` / `*(geometry=True)`：`japan_postal_areas.parquet`（全国 GeoParquet）。
- `get_census_weights()`：`postal_census_crosswalk.parquet`（国勢調査小地域との面積按分対応表）。
- `get_special_postcodes()` / `get_area(..., include_special=True)`：`special/special_postcodes.parquet`（約 2 MB、`v2026.12.3` 以降。`geometry=False` や `get_area()` ではジオメトリ列を読み込みません）。

`prefecture` 等は全国ファイルの読み込みフィルタであり、初回の全国ファイル転送量は削減しません。バージョン解決には `metadata.json`、整合性検証には Hugging Face LFS SHA-256 / GitHub Releases `SHA256SUMS.txt` を利用します。

## データについて

データソースは [GitHub Releases](https://github.com/Krekun/jp-postal-polygons/releases)、分析用の配布先は [Hugging Face](https://huggingface.co/datasets/Krekun/jp-postal-polygons) です。[Web地図](https://postal-data.kuretan-lab.com/) でも確認できます。

元データの `confidence_level`、`quality_flags`、`is_partial`、データ時点などを保持します。人口・世帯数は 2020 年国勢調査を基にした推計であり、現在人口ではありません。主地図に未配分の人口があるため、単純合計は自治体総人口と一致しない場合があります。

商圏分析、地域統計、地図可視化などに利用できます。配達可否判定、登記、測量その他の公式な境界判定には利用できません。高層ビル階層別・大口事業所個別番号・私書箱は 2D 町域ポリゴン（`japan_postal_areas.parquet`）の対象外ですが、`v2026.12.3` 以降は `get_special_postcodes()` / `get_area(..., include_special=True)` から代表点データとして参照できます。

## ライセンス・出典

コード: MIT。データ: CC BY 4.0。元データの利用条件・出典は [SOURCES.md](https://github.com/Krekun/jp-postal-polygons/blob/main/docs/SOURCES.md) を参照してください。

出典：jp-postal-polygons（Kuretan, CC BY 4.0, https://postal-data.kuretan-lab.com/）
