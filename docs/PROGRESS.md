# Progress

## Done
**Phase 1: scaffold and data model**
- `backend/` (FastAPI, `GET /health`), empty `frontend/`, `docs/`, and Postgres 17 in `docker-compose.yml`.
- Tables: companies, filings, facts, llm_extractions. Migration `0001`.
- CI runs ruff, the migration on an empty database, and pytest on every push. Passing on GitHub.
**Phase 2: SEC ingestion**
- `ingest <ticker>` loads 10-K and 10-K/A filings and their XBRL facts. `--refresh` skips the cache.
- SEC client: 8 requests per second, 5 attempts with backoff, raw responses cached 24 hours in `backend/.cache/sec`.

## Run it (PowerShell, from `backend/`)
1. Copy `.env.example` to `.env` in the repo root and set a password in both places.
2. `docker compose up -d --wait`
3. `py -3.12 -m venv .venv; .venv\Scripts\pip install -e ".[dev]"`
4. Set `$env:DATABASE_URL` to the value in `.env`. Alembic, pytest and uvicorn do not load `.env`.
5. `.venv\Scripts\alembic upgrade head`, then `.venv\Scripts\pytest`
6. Set `SEC_USER_AGENT` in `.env`, then `.venv\Scripts\ingest AAPL`. This command does read `.env`.

## Decisions
- Filings are keyed by `(cik, accession_number)` because one combined 10-K can cover several companies.
- `filing_url` lives on filings. Every fact must link to a filing.
- Restated values are separate rows. Pick the latest by `filing_date` when querying; no `is_latest` flag.
- Fact uniqueness uses `NULLS NOT DISTINCT` (Postgres 15+), since point-in-time facts have no start date.
- A fact has either a value or a `missing_reason`, never both. NaN and infinity are rejected.
- `tag` includes the taxonomy prefix, e.g. `us-gaap:Assets`.
- Extra dependencies approved: psycopg, uvicorn, httpx.
- Use `127.0.0.1`, not `localhost`, in `DATABASE_URL`: on Windows, `localhost` tries IPv6 first and is slow.
- Re-runs insert new rows and update values the SEC corrected; conflicting values for one fact in one filing are stored as null with a reason.
- All years are stored. Limiting to 5 years happens when querying.
- Banks, insurers and REITs are refused by SIC code (60xx, 63xx, 6712, 6798).

## Known issues
- Transition reports (10-KT) are not ingested.
- The rate limit is per process, so do not run several ingests at once.
- Database tests are skipped when `DATABASE_URL` is not set. CI always sets it.

## Next
- Phase 3, when given.
