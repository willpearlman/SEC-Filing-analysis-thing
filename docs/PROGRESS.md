# Progress

## Done
**Phase 1: scaffold and data model**
- `backend/` (FastAPI, `GET /health`), empty `frontend/`, `docs/`, and Postgres 17 in `docker-compose.yml`.
- Tables: companies, filings, facts, llm_extractions. Migration `0001`.
- CI runs ruff, the migration on an empty database, and pytest.

## Run it (PowerShell, from `backend/`)
1. Copy `.env.example` to `.env` in the repo root and set a password in both places.
2. `docker compose up -d --wait`
3. `py -3.12 -m venv .venv; .venv\Scripts\pip install -e ".[dev]"`
4. Set `$env:DATABASE_URL` to the value in `.env`. The app does not load `.env` itself.
5. `.venv\Scripts\alembic upgrade head`, then `.venv\Scripts\pytest`

## Decisions
- Filings are keyed by `(cik, accession_number)` because one combined 10-K can cover several companies.
- `filing_url` lives on filings. Every fact must link to a filing.
- Restated values are separate rows. Pick the latest by `filing_date` when querying; no `is_latest` flag.
- Fact uniqueness uses `NULLS NOT DISTINCT` (Postgres 15+), since point-in-time facts have no start date.
- A fact has either a value or a `missing_reason`, never both. NaN and infinity are rejected.
- `tag` includes the taxonomy prefix, e.g. `us-gaap:Assets`.
- Extra dependencies approved: psycopg, uvicorn, httpx.
- Use `127.0.0.1`, not `localhost`, in `DATABASE_URL`: on Windows, `localhost` tries IPv6 first and is slow.

## Known issues
- Database tests are skipped when `DATABASE_URL` is not set. CI always sets it.
- FastAPI's test client warns that `httpx` is deprecated in favor of `httpx2`. Harmless for now.
- The CI workflow has not run on GitHub yet.

## Next
- Phase 2, when given.
