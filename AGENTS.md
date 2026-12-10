# AGENTS.md

## Project Overview
- Repository: `Krekun/jp-postal-polygons-py`
- PyPI package: `jp-postal-polygons` / Python import: `jp_postal_polygons`
- Implementation plan & specification: `docs/IMPLEMENTATION_PLAN.md`

## Directory Structure
- `src/jp_postal_polygons/`: Library source (`client.py`, `source.py`, `cache.py`, `loader.py`, `spatial.py`, `normalize.py`, `models.py`, `errors.py`)
- `tests/`: Unit tests (synthetic fixtures + local HTTP mock) and `@pytest.mark.integration` tests
- `examples/`: Usage examples

## Toolchain & Verification
Always use `uv`:
- `uv sync --dev`
- `uv run ruff check .`
- `uv run ruff format --check .`
- `uv run ty check`
- `uv run pytest -m "not integration"`

## Guardrails
- Do not make network calls or disk writes on `import jp_postal_polygons` or `Client()` instantiation.
- Keep `offline=True` and `data_dir` strictly zero-network.
- Never load `geometry` column during `get_area()` or `get_statistics`/`get_population`/`get_households(geometry=False)`.
- Write GitHub Issues and Pull Requests in Japanese (overrides the global English default).
