"""The preloaded data, startup, request limits and what a public visitor can do."""

import gzip
import subprocess
import sys

import anthropic
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, inspect, select
from sqlalchemy.orm import Session

from app import api, limits, seed, start
from app.config import BACKEND_DIR, DATA_DIR
from app.db import database_url
from app.extraction import Insights, insight_problem
from app.filing_text import Sections
from app.limits import MAX_BODY_BYTES, OVERALL, PER_VISITOR, RateLimiter
from app.main import app
from app.models import Company, Fact, Filing, LlmExtraction

REPO = BACKEND_DIR.parent
TICKERS = ["AAPL", "CAT", "HD", "KO", "MCD", "MSFT", "NVDA", "PG", "UPS", "WMT"]


@pytest.fixture
def client():
    original = app.state.limiter
    app.state.limiter = RateLimiter()
    yield TestClient(app)
    app.state.limiter = original


# Database address


@pytest.mark.parametrize("scheme", ["postgres", "postgresql", "postgresql+psycopg"])
def test_database_address_from_any_host_works(monkeypatch, scheme):
    monkeypatch.setenv("DATABASE_URL", f"{scheme}://u:p@host/db?sslmode=require")
    assert database_url() == "postgresql+psycopg://u:p@host/db?sslmode=require"


# Preloaded data


def test_startup_fills_an_empty_database_once(empty_db):
    assert inspect(empty_db).get_table_names() == []
    start.prepare_database()
    with Session(empty_db) as session:
        tickers = session.scalars(select(Company.ticker).order_by(Company.ticker)).all()
        counts = [session.scalar(select(func.count()).select_from(m)) for m in (Filing, Fact)]
        assert tickers == TICKERS
        assert counts[1] > 100_000

        # Every company has saved insights, and every shown quote is really in its filing text.
        rows = session.scalars(select(LlmExtraction)).all()
        assert len(rows) == len(TICKERS)
        for row in rows:
            path = seed.filing_text_path(row.accession_number, DATA_DIR)
            source = gzip.decompress(path.read_bytes()).decode()
            items = Insights.model_validate(row.output).items
            assert any(insight_problem(item, source) is None for item in items)

        start.prepare_database()  # a restart changes nothing
        again = [session.scalar(select(func.count()).select_from(m)) for m in (Filing, Fact)]
        assert again == counts


def test_load_leaves_existing_data_alone(migrated_db):
    with Session(migrated_db) as session:
        session.add(Company(cik="0000000001", ticker="MINE", name="Already here"))
        session.commit()
        assert seed.load(migrated_db, DATA_DIR) is False
        assert session.scalars(select(Company.ticker)).all() == ["MINE"]


def test_saving_gives_back_the_same_files(migrated_db, tmp_path, monkeypatch):
    seed.load(migrated_db, DATA_DIR)
    # The original HTML is not in the repo, so check the tables only.
    monkeypatch.setattr(seed, "html_to_text", lambda _html: "")
    monkeypatch.setattr(seed, "select_sections", lambda _text: Sections("", "", "", ""))
    monkeypatch.setattr(seed, "cache_path", lambda *_: tmp_path / "empty")
    (tmp_path / "empty").touch()
    seed.save(migrated_db, tmp_path, tmp_path)
    for model in seed.TABLES:
        saved = gzip.decompress(seed._file(model, tmp_path).read_bytes())
        assert saved == gzip.decompress(seed._file(model, DATA_DIR).read_bytes())


# Visitors cannot spend money


def test_no_endpoint_can_call_the_llm(client, migrated_db, monkeypatch):
    seed.load(migrated_db, DATA_DIR)

    def refuse(*_args, **_kwargs):
        raise AssertionError("an endpoint tried to use the Anthropic API")

    monkeypatch.setattr(anthropic.Anthropic, "__init__", refuse)
    monkeypatch.setattr(api, "_engine", lambda _url: migrated_db)
    routes = {
        (method.upper(), path)
        for path, methods in app.openapi()["paths"].items()
        if path.startswith("/api/")
        for method in methods
    }
    assert len(routes) == 4
    for method, path in routes:
        body = {"json": {}} if method == "POST" else {}
        response = client.request(method, path.replace("{ticker}", "AAPL"), **body)
        assert response.status_code == 200, path


def test_server_does_not_even_load_the_llm_code():
    code = "import sys, app.start; sys.exit('anthropic' in sys.modules or 'app.llm' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 0


def test_deployment_files_never_pass_the_api_key():
    for name in ("docker-compose.yml", "render.yaml", "Dockerfile"):
        lines = (REPO / name).read_text(encoding="utf-8").splitlines()
        settings = [line for line in lines if not line.strip().startswith("#")]
        assert not any("ANTHROPIC" in line for line in settings), name


# Request limits


def test_limits_reset_each_minute():
    now = [0.0]
    limiter = RateLimiter(clock=lambda: now[0])
    assert all(limiter.allow("a") for _ in range(PER_VISITOR))
    assert not limiter.allow("a")
    assert limiter.allow("b")
    now[0] = 60
    assert limiter.allow("a")


def test_overall_limit_holds_when_addresses_are_faked():
    limiter = RateLimiter(clock=lambda: 0)
    assert sum(limiter.allow(f"fake-{n}") for n in range(OVERALL * 3)) == OVERALL


def test_visitor_over_the_limit_gets_a_clear_message(client, monkeypatch):
    monkeypatch.setattr(limits, "PER_VISITOR", 2)
    monkeypatch.setenv("CLIENT_IP_HEADER", "CF-Connecting-IP")

    def status(address):
        # An unknown path still counts, and needs no database.
        return client.get("/api/x", headers={"CF-Connecting-IP": address})

    assert [status("1.1.1.1").status_code for _ in range(3)] == [404, 404, 429]
    blocked = status("1.1.1.1")
    assert blocked.json() == {"detail": "Too many requests. Wait a minute and try again."}
    assert blocked.headers["Retry-After"] == "60"
    assert status("2.2.2.2").status_code == 404
    assert client.get("/health").status_code == 200


def test_address_header_is_ignored_unless_configured(client, monkeypatch):
    monkeypatch.setattr(limits, "PER_VISITOR", 1)
    monkeypatch.delenv("CLIENT_IP_HEADER", raising=False)
    codes = [
        client.get("/api/x", headers={"CF-Connecting-IP": str(n)}).status_code for n in range(2)
    ]
    assert codes == [404, 429]


def test_large_or_unsized_bodies_are_refused(client):
    url = "/api/companies/AAPL/dcf"
    assert client.post(url, content=b"x" * (MAX_BODY_BYTES + 1)).status_code == 413
    assert client.post(url, content=iter([b"{}"])).status_code == 413


@pytest.mark.parametrize("number", ["1e99999999", "-1e19", "1e-99999999"])
def test_extreme_numbers_are_refused_before_any_math(number):
    with pytest.raises(ValueError, match="too large or too small"):
        api.Overrides(wacc=number)
    assert api.Overrides(wacc="0", cash="36305000000", tax_rate="-0.05")


def test_extreme_number_gets_an_error_not_a_crash(client, migrated_db, monkeypatch):
    seed.load(migrated_db, DATA_DIR)
    monkeypatch.setattr(api, "_engine", lambda _url: migrated_db)
    response = client.post("/api/companies/AAPL/dcf", json={"terminal_growth": "1e99999999"})
    assert response.status_code == 422
