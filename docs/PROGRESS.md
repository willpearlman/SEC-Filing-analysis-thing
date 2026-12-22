# Progress

## Done
- **Phase 1, scaffold:** FastAPI `GET /health`, Postgres 17, four tables (migration `0001`), CI running ruff, the migration and pytest.
- **Phase 2, ingestion:** `ingest <ticker>` loads 10-K and 10-K/A filings and XBRL facts. 8 requests per second, 5 attempts with backoff, raw responses cached 24 hours in `backend/.cache/sec` (`--refresh` skips the cache).
- **Phase 3, statements:** `app/tag_map.py` lists the tags per line item; `app/statements.py` picks the values when read. AAPL, MSFT, WMT, KO and CAT are fully covered for 5 years, and every number used matches its 10-K document.

## Run it (PowerShell, from `backend/`)
1. Copy `.env.example` to `.env` in the repo root. Set a password in both places and `SEC_USER_AGENT`.
2. `docker compose up -d --wait`
3. `py -3.12 -m venv .venv; .venv\Scripts\pip install -e ".[dev]"`
4. Set `$env:DATABASE_URL` to the value in `.env`. Alembic, pytest and uvicorn do not load `.env`.
5. `.venv\Scripts\alembic upgrade head`, then `.venv\Scripts\pytest`
6. `.venv\Scripts\ingest AAPL`, then `.venv\Scripts\statement-coverage AAPL`. Both read `.env`.

## Decisions
- Filings are keyed by `(cik, accession_number)`: one combined 10-K can cover several companies.
- `filing_url` lives on filings. Every fact must link to a filing. `tag` includes its prefix, e.g. `us-gaap:Assets`.
- Fact uniqueness uses `NULLS NOT DISTINCT` (Postgres 15+), since point-in-time facts have no start date.
- A fact has either a value or a `missing_reason`. Conflicting values in one filing are stored as null with a reason.
- Re-runs insert new rows and update values the SEC corrected. All years are stored.
- Restated values are separate rows. Statements use the latest filing that reports the item, then tag order, and keep the original.
- Annual means 350-380 days ending on a 10-K's fiscal year-end. `fy` is never used.
- Total debt excludes finance leases (MSFT: $66.6B in FY2026) and notes when short-term debt is not reported.
- EBIT is reported operating income only. CAT capex excludes equipment bought to lease out, with a note.
- Banks, insurers and REITs are refused by SIC code (60xx, 63xx, 6712, 6798).
- Extra dependencies approved: psycopg, uvicorn, httpx. Use `127.0.0.1` in `DATABASE_URL`; `localhost` is slow on Windows.

## Known issues
- The SEC data omits company-specific tags. MSFT D&A is therefore depreciation + amortization, up to 5% off its cash flow line.
- Transition reports (10-KT) are not ingested.
- The rate limit is per process, so do not run several ingests at once.
- Database tests are skipped when `DATABASE_URL` is not set. CI always sets it.

## Next
- Phase 4, when given.
