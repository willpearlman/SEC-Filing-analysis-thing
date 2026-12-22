import itertools
import os

import httpx
import pytest

from app.config import load_env, sec_user_agent
from app.sec_client import CACHE_SECONDS, MAX_ATTEMPTS, SecError, SecNotFound


def test_sends_user_agent(sec):
    sec.client().tickers()
    assert sec.requests[0].headers["User-Agent"] == "Test Suite test@example.test"


def test_stays_under_ten_requests_per_second(sec):
    client = sec.client(refresh=True)
    for _ in range(30):
        client.tickers()
    gaps = [later - earlier for earlier, later in itertools.pairwise(sec.request_times)]
    assert min(gaps) > 0.1


@pytest.mark.parametrize(
    "failure", [httpx.Response(429), httpx.Response(503), httpx.ConnectTimeout("slow")]
)
def test_retries_with_growing_delay(sec, failure):
    sec.queued = [failure] * 3
    assert sec.client().tickers()["0"]["ticker"] == "EXMP"
    assert sec.request_times == [0, 1, 3, 7]


def test_honors_retry_after(sec):
    sec.queued = [httpx.Response(429, headers={"Retry-After": "20"})]
    sec.client().tickers()
    assert sec.request_times == [0, 20]


def test_gives_up_when_still_rate_limited(sec):
    sec.queued = [httpx.Response(429)] * MAX_ATTEMPTS
    with pytest.raises(SecError, match="HTTP 429"):
        sec.client().tickers()
    assert len(sec.requests) == MAX_ATTEMPTS
    assert not sec.cache_dir.exists()


@pytest.mark.parametrize(("status", "error"), [(403, SecError), (404, SecNotFound)])
def test_does_not_retry_refusals(sec, status, error):
    sec.queued = [httpx.Response(status)]
    with pytest.raises(error):
        sec.client().tickers()
    assert len(sec.requests) == 1


def test_cache_is_raw_reused_and_expires(sec):
    sec.client().tickers()
    sec.client().tickers()
    assert len(sec.requests) == 1
    [cached] = [path for path in sec.cache_dir.rglob("*") if path.is_file()]
    assert cached.read_bytes() == sec.handle(sec.requests[0]).content

    old = cached.stat().st_mtime - CACHE_SECONDS - 1
    os.utime(cached, (old, old))
    before = len(sec.requests)
    sec.client().tickers()
    assert len(sec.requests) == before + 1


def test_cache_survives_a_briefly_locked_file(sec, monkeypatch):
    real_replace = os.replace
    failures = [PermissionError(), PermissionError()]

    def flaky_replace(source, target):
        if failures:
            raise failures.pop()
        real_replace(source, target)

    monkeypatch.setattr(os, "replace", flaky_replace)
    sec.client().tickers()
    sec.client().tickers()
    assert len(sec.requests) == 1


def test_invalid_json_is_not_cached(sec):
    sec.queued = [httpx.Response(200, text="<html>")]
    with pytest.raises(SecError, match="not valid JSON"):
        sec.client().tickers()
    assert not sec.cache_dir.exists()


def test_user_agent_comes_from_env_file(tmp_path, monkeypatch):
    monkeypatch.setattr(os, "environ", {"DATABASE_URL": "already set"})
    env = tmp_path / ".env"
    env.write_text("# comment=1\nSEC_USER_AGENT=\nDATABASE_URL=ignored\n")
    load_env(env)
    with pytest.raises(RuntimeError, match="SEC_USER_AGENT"):
        sec_user_agent()
    os.environ.pop("SEC_USER_AGENT")
    env.write_text("SEC_USER_AGENT=Jane jane@example.test\n")
    load_env(env)
    assert sec_user_agent() == "Jane jane@example.test"
    assert os.environ["DATABASE_URL"] == "already set"
