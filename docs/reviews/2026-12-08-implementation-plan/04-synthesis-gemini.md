# GPT-6.2-Astra レビュー統合サマリー

- **ドラフト**: [00-draft-gemini.md](./00-draft-gemini.md)
- **Codex (GPT-6.2-Astra) レビュー原文**: [02-review-codex.md](./02-review-codex.md)

## 1. 最優先で反映すべき指摘（Top 3）

1. **版の解決とファイル取得の分離・GitHub フォールバック範囲の明確化**
   - `version=None` の最新版解決は HF `main/metadata.json` が必要（HF 全面停止時は失敗）。GitHub Releases フォールバックは「版解決後の対応アセット（`areas` / `crosswalk`）の代替取得」に限定する。
   - HF は可能ならタグをコミット SHA に解決して同一リビジョンから取得し、Tree API はページネーションを考慮、`lfs.oid` 欠落時に Git `oid` を SHA-256 として使わない。
2. **キャッシュの排他制御（`clear_cache()` と読者・取得の競合）**
   - ロックファイルを削除対象ディレクトリ内に置かない（キャッシュ全体で1つのプロセス間ロックを削除対象外に配置）。
   - `cache_dir` と `data_dir` の重複・包含チェックを `clear_cache` 前に実施する。
3. **`get()` の収録状態・検索範囲・欠損集計の決定表化**
   - 返却行が0件（自治体フィルタで0件など）の場合、`population_est` / `households_est` は `None`、`population_complete` / `households_complete` は `False`（空集合の `sum()`=`0` や `all()`=`True` を返さない）。
   - `is_partial`（区域の収録完全性）と数値列の欠損有無を分離。

## 2. 設計の盲点・修正すべき仕様

- **`STRtree` の述語方向**: `tree.query(point, predicate="covers")` は「点がポリゴンを覆うか」になり内部点を取り逃がすため、**`predicate="covered_by"`**（または候補取得後に `polygon.covers(point)`）に修正する。また Shapely 2 の戻り値インデックスは構築配列の位置であるため、フィルタ後の配列と位置で対応付ける。
- **Parquet 列射影**: `stats(columns=["geometry"])` は `ValueError`、フィルタ列（`pref_code` 等）は返却列 `columns` から独立して読み込む。
- **将来の `stats.parquet` 自動切替**: v0.1 では自動切替を入れず、`japan_postal_areas.parquet` の列射影に一本化する方が安全。
- **`download(pref=...)` と README**: 転送量が変わらないなら `pref` 引数は外すか、README のクイックスタート直前に「初回は全国 `areas` 約 273MB を取得する」旨を明記する。

## 3. 次のアクション

上記指摘を [docs/IMPLEMENTATION_PLAN.md](../../IMPLEMENTATION_PLAN.md) と [README.md](../../README.md) に反映した上で、実装フェーズへ進む。
