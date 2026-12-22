"""Preloaded data: save it from this database to data/, or load it into an empty one.

Loading needs no SEC downloads and no API key.
"""

import argparse
import gzip
import sys
from pathlib import Path

from sqlalchemy import Connection, Engine, create_engine, select, text

from app.config import DATA_DIR, SEC_CACHE_DIR, load_env
from app.db import database_url
from app.extraction import PROMPT_VERSION
from app.filing_text import html_to_text, select_sections
from app.models import Company, Fact, Filing, LlmExtraction
from app.sec_client import cache_path

# One saved v2 answer per filing: the newest first run, which is the one the page shows.
SAVED_INSIGHTS = f"""
    SELECT DISTINCT ON (cik, accession_number) id FROM llm_extractions
    WHERE kind = 'insights' AND prompt_version = '{PROMPT_VERSION}' AND run = 1
      AND output IS NOT NULL
    ORDER BY cik, accession_number, id DESC
"""
# In the order the foreign keys need.
TABLES = {
    Company: "SELECT {columns} FROM companies ORDER BY cik",
    Filing: "SELECT {columns} FROM filings ORDER BY cik, accession_number",
    Fact: "SELECT {columns} FROM facts "
    "ORDER BY cik, accession_number, tag, unit, period_end, period_start",
    LlmExtraction: "SELECT {columns} FROM llm_extractions "
    f"WHERE id IN ({SAVED_INSIGHTS}) ORDER BY cik, accession_number",
}
LOCK_ID = 7203  # any fixed number: stops two starting servers from loading at once


def _columns(model: type) -> str:
    return ", ".join(c.name for c in model.__table__.columns if c.name != "id")


def _file(model: type, data_dir: Path) -> Path:
    return data_dir / "tables" / f"{model.__tablename__}.csv.gz"


def filing_text_path(accession_number: str, data_dir: Path) -> Path:
    return data_dir / "filing_text" / f"{accession_number}.txt.gz"


def _write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(content, mtime=0))  # the same data gives the same file


def save(engine: Engine, data_dir: Path, sec_cache: Path) -> None:
    with engine.connect() as conn:
        for model, query in TABLES.items():
            query = query.format(columns=_columns(model))
            with (
                conn.connection.cursor() as cursor,
                cursor.copy(f"COPY ({query}) TO STDOUT WITH (FORMAT csv, HEADER)") as copy,
            ):
                _write(_file(model, data_dir), b"".join(copy))
        filings = conn.execute(
            select(Filing.accession_number, Filing.filing_url)
            .join(LlmExtraction, LlmExtraction.accession_number == Filing.accession_number)
            .where(LlmExtraction.kind == "insights")
            .distinct()
        ).all()
    for accession_number, url in filings:
        html = cache_path(sec_cache, url).read_text(encoding="utf-8", errors="replace")
        narrative = select_sections(html_to_text(html)).narrative
        _write(filing_text_path(accession_number, data_dir), narrative.encode())


def load(engine: Engine, data_dir: Path) -> bool:
    """Fill an empty database. Returns False, changing nothing, if it already has companies."""
    with engine.begin() as conn:
        conn.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": LOCK_ID})
        if conn.scalar(select(Company.cik).limit(1)) is not None:
            return False
        for model in TABLES:
            _copy_in(conn, model, data_dir)
    return True


def _copy_in(conn: Connection, model: type, data_dir: Path) -> None:
    statement = (
        f"COPY {model.__tablename__} ({_columns(model)}) FROM STDIN WITH (FORMAT csv, HEADER)"
    )
    with (
        gzip.open(_file(model, data_dir)) as file,
        conn.connection.cursor() as cursor,
        cursor.copy(statement) as copy,
    ):
        while chunk := file.read(1 << 16):
            copy.write(chunk)


def main() -> None:
    parser = argparse.ArgumentParser(prog="seed", description=__doc__)
    parser.add_argument("action", choices=("save", "load"))
    action = parser.parse_args().action
    load_env()
    try:
        engine = create_engine(database_url())
        if action == "save":
            save(engine, DATA_DIR, SEC_CACHE_DIR)
            print(f"Saved to {DATA_DIR}")
        elif load(engine, DATA_DIR):
            print("Loaded the preloaded companies")
        else:
            print("Nothing loaded: the database already has companies")
    except RuntimeError as error:
        sys.exit(f"Error: {error}")
