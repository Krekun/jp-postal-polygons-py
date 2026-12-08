# jp-postal-polygons

日本全国の7桁郵便番号エリアの推定境界・人口・世帯数をPythonから取得する軽量ライブラリ。

[jp-postal-polygons](https://github.com/Krekun/jp-postal-polygons) の公開データを利用し、必要なファイルをオンラインで取得・キャッシュします。APIキー不要。取得済みデータやローカルファイルを指定した完全オフライン利用にも対応します。


## インストール

```bash
pip install jp-postal-polygons
```

GeoPandas・Shapely は標準依存です。追加インストールなしでポリゴン取得・空間検索ができます。

## クイックスタート

> [!NOTE]
> 初回利用時は、1つの郵便番号のみを照会する場合（`get()` / `stats()` を含む）でも、全国の `japan_postal_areas.parquet`（約 273 MB）をキャッシュへダウンロードします。2回目以降はキャッシュから高速に読み込みます。

```python
import jp_postal_polygons as jpp

# 郵便番号の推定境界をGeoDataFrameとして取得
gdf = jpp.load(postal="450-0002")
print(gdf.geometry, gdf.crs)
```

### 属性と地域データの取得

```python
import jp_postal_polygons as jpp

# 郵便番号から属性を取得（ジオメトリなし）
area = jpp.get("450-0002")
print(area.status, area.records)
print(area.population_est, area.households_est)

# 愛知県の属性をPandas DataFrameで取得
stats = jpp.stats(pref="23")

# 愛知県の境界をGeoDataFrameで取得
gdf = jpp.load(pref="23")
gdf.plot(column="population_est", legend=True)

# 郵便番号の境界（自治体別Featureを保持）
features = jpp.geometry("4500002")
```

## 座標から推定郵便番号を検索

```python
result = jpp.locate(lat=35.1709, lon=136.8815)
print(result.status, result.matches)
```

境界上や重複領域では複数候補を返します。検索結果は推定区域に基づき、正式な配達先郵便番号を保証しません。

## データ分析

```python
# 市区町村・複数郵便番号で絞り込み
stats = jpp.stats(municipality="23105")
areas = jpp.load(postal=["4500002", "1000005"])

# 国勢調査小地域との面積按分対応表
cw = jpp.crosswalk(pref="23")
```

`areas` / `stats` の1行は `(municipality_code, postal_code)` の組み合わせです。郵便番号だけでは一意にならない場合があります（`crosswalk` は国勢調査小地域 `KEY_CODE` との対応を持ちます）。コードは必ず文字列として扱ってください。

## オフライン・バージョン固定

```python
client = jpp.Client(version="v2026.12.1")
client.download()  # 全国ファイルを一括取得（datasets=[...] で部分指定も可）

# 取得済みデータのみ使う
client = jpp.Client(version="v2026.12.1", offline=True)
gdf = client.load(pref="23")

# 展開済みのプロジェクト配布ファイルを利用する
client = jpp.Client(data_dir="./dist/v2026.12.1", offline=True)
gdf = client.load(pref="23")
```

オンライン利用時も検索する住所・座標を外部APIへ送信しません。静的ファイルの取得先には通常のHTTP接続情報が伝わります。

## API一覧

| API | 内容 | 返却型 |
|---|---|---|
| `get(postal, municipality=None)` | 郵便番号の属性・収録状態 | `PostalLookup` |
| `stats(...)` | ジオメトリなしの属性表 | pandas.DataFrame |
| `load(...)` | 推定境界付きデータ | geopandas.GeoDataFrame |
| `geometry(postal, municipality=None)` | 対象レコードの境界 | GeoJSON FeatureCollection |
| `locate(*, lat, lon, pref=None)` | 推定境界による包含検索 | `LocationResult` |
| `crosswalk(...)` | 国勢調査小地域との按分対応表 | pandas.DataFrame |
| `info()` | バージョン・データ時点・出典 | `DatasetInfo` |
| `download(datasets=None)` | オフライン用データ取得 | `DownloadResult` |
| `cache_info()` | キャッシュ状態 | `CacheInfo` |
| `clear_cache(*, version=None, all=False)` | 指定バージョンまたは全キャッシュ削除 | `None` |

## データ取得と依存関係

初回は必要なデータのみ Hugging Face から取得し、以後はバージョン別ローカルキャッシュを利用します。既定クライアントは初回利用時にデータ版を固定します。`offline=True` は通信を一切行いません。

- `get()` / `stats()`：キャッシュ済み `japan_postal_areas.parquet` から属性列のみを列射影で読み込み（ジオメトリはロードしません）。収録状態の判定には必要に応じて `postal_status.parquet` も使用します。
- `load()` / `geometry()` / `locate()`：`japan_postal_areas.parquet`（全国 GeoParquet）。
- `crosswalk()`：`postal_census_crosswalk.parquet`（国勢調査小地域との対応表）。

`pref` 等は全国ファイルの読み込みフィルタであり、初回の全国ファイル転送量は削減しません。バージョン解決には `metadata.json`、整合性検証には Hugging Face LFS SHA-256 / GitHub Releases `SHA256SUMS.txt` を利用します（GitHub Releases へのフォールバックは、版解決後の対応アセットの代替取得に限定されます）。Pandas・PyArrow・GeoPandas・Shapely はすべて標準依存です。GIS機能は追加インストールなしで利用できます。属性APIはジオメトリデータをロードしません。

## データについて

正本は [GitHub Releases](https://github.com/Krekun/jp-postal-polygons/releases)、分析用の配布先は [Hugging Face](https://huggingface.co/datasets/Krekun/jp-postal-polygons) です。[Web地図](https://postal-data.kuretan-lab.com/) でも確認できます。

元データの `confidence_level`、`quality_flags`、`is_partial`、データ時点などを保持します。人口・世帯数は2020年国勢調査を基にした推計であり、現在人口ではありません。主地図に未配分の人口があるため、単純合計は自治体総人口と一致しない場合があります。

商圏分析、地域統計、地図可視化などに利用できます。配達可否判定、登記、測量その他の公式な境界判定には利用できません。高層ビル階別番号・大口事業所個別番号などは収録対象外となる場合があります。

## ライセンス・出典

コード: MIT。データ: CC BY 4.0。元データの利用条件・出典は [SOURCES.md](https://github.com/Krekun/jp-postal-polygons/blob/main/docs/SOURCES.md) を参照してください。

出典：jp-postal-polygons（Kuretan, CC BY 4.0, https://postal-data.kuretan-lab.com/）
