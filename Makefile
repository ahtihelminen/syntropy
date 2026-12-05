.PHONY: check
check:
	uv run --frozen ruff check .
	uv run --frozen pytest -q
