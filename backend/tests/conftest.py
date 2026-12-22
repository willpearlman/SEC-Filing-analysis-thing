import os
import uuid
from pathlib import Path

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, make_url, text

from app.db import database_url
from app.sec_client import SecClient

ALEMBIC_INI = Path(__file__).parents[1] / "alembic.ini"
SEC_FIXTURES = Path(__file__).parent / "fixtures" / "sec"


@pytest.fixture
def empty_db(monkeypatch):
    """Create a throwaway database so the developer's own data is never touched."""
    if "DATABASE_URL" not in os.environ:
        pytest.skip("DATABASE_URL is not set")
    url = make_url(database_url())
    name = f"test_{uuid.uuid4().hex}"
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f"CREATE DATABASE {name}"))
    test_url = url.set(database=name)
    monkeypatch.setenv("DATABASE_URL", test_url.render_as_string(hide_password=False))
    engine = create_engine(test_url)
    yield engine
    engine.dispose()
    with admin.connect() as conn:
        conn.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
    admin.dispose()


@pytest.fixture
def migrated_db(empty_db):
    command.upgrade(Config(ALEMBIC_INI), "head")
    return empty_db


class FakeSec:
    """Answers from saved fixtures, or from queued responses first. Time is simulated."""

    def __init__(self, cache_dir):
        self.cache_dir = cache_dir
        self.queued = []
        self.requests = []
        self.request_times = []
        self.now = 0.0

    def handle(self, request):
        self.requests.append(request)
        self.request_times.append(self.now)
        if self.queued:
            answer = self.queued.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        path = SEC_FIXTURES / request.url.path.lstrip("/")
        return (
            httpx.Response(200, content=path.read_bytes())
            if path.exists()
            else (httpx.Response(404))
        )

    def sleep(self, seconds):
        self.now += seconds

    def client(self, **options):
        return SecClient(
            "Test Suite test@example.test",
            self.cache_dir,
            transport=httpx.MockTransport(self.handle),
            clock=lambda: self.now,
            sleep=self.sleep,
            **options,
        )


@pytest.fixture
def sec(tmp_path):
    return FakeSec(tmp_path / "cache")
