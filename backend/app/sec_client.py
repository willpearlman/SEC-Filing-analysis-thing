"""HTTP client for the SEC's public JSON files: rate limited, retried and cached on disk."""

import json
import os
import time
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import httpx

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/{name}"
COMPANY_FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"

MIN_INTERVAL = 0.125  # seconds between requests: 8 per second, under the SEC's limit of 10
MAX_ATTEMPTS = 5
MAX_RETRY_AFTER = 60.0
CACHE_SECONDS = 24 * 60 * 60


class SecError(Exception):
    """A problem to show the user without a traceback."""


class SecNotFound(SecError):
    pass


class SecClient:
    def __init__(
        self,
        user_agent: str,
        cache_dir: Path,
        *,
        refresh: bool = False,
        transport: httpx.BaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._http = httpx.Client(
            headers={"User-Agent": user_agent}, timeout=30, transport=transport
        )
        self._cache_dir = cache_dir
        self._refresh = refresh
        self._clock = clock
        self._sleep = sleep
        self._last_request: float | None = None

    def __enter__(self) -> "SecClient":
        return self

    def __exit__(self, *_: object) -> None:
        self._http.close()

    def tickers(self) -> dict[str, Any]:
        return self._get_json(TICKERS_URL)

    def submissions(self, cik: str) -> dict[str, Any]:
        return self._get_json(SUBMISSIONS_URL.format(name=f"CIK{cik}.json"))

    def older_submissions(self, name: str) -> dict[str, Any]:
        return self._get_json(SUBMISSIONS_URL.format(name=name))

    def company_facts(self, cik: str) -> dict[str, Any]:
        return self._get_json(COMPANY_FACTS_URL.format(cik=cik))

    def filing_html(self, url: str) -> str:
        """Filings never change once published, so the cached copy never expires."""
        path = self._cache_path(url)
        if not path.exists():
            self._save(path, self._fetch(url))
        return path.read_text(encoding="utf-8", errors="replace")

    def _get_json(self, url: str) -> dict[str, Any]:
        path = self._cache_path(url)
        if not self._refresh and self._is_fresh(path):
            return _parse(path.read_bytes())
        body = self._fetch(url)
        data = _parse(body)  # parse first, so a broken response is never cached
        self._save(path, body)
        return data

    def _cache_path(self, url: str) -> Path:
        return cache_path(self._cache_dir, url)

    @staticmethod
    def _save(path: Path, body: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(path.name + ".partial")
        partial.write_bytes(body)
        _replace(partial, path)

    @staticmethod
    def _is_fresh(path: Path) -> bool:
        return path.exists() and time.time() - path.stat().st_mtime < CACHE_SECONDS

    def _fetch(self, url: str) -> bytes:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            self._wait_for_slot()
            delay = float(2 ** (attempt - 1))
            try:
                response = self._http.get(url)
            except httpx.TransportError as error:
                problem = type(error).__name__
            else:
                if response.status_code == 200:
                    return response.content
                if response.status_code == 404:
                    raise SecNotFound(f"SEC has no data at {url}")
                if response.status_code == 403:
                    raise SecError(
                        "SEC refused the request (403). Check SEC_USER_AGENT; if it is right, "
                        "you may be temporarily blocked, so wait 10 minutes."
                    )
                if response.status_code != 429 and response.status_code < 500:
                    raise SecError(f"SEC returned {response.status_code} for {url}")
                problem = f"HTTP {response.status_code}"
                retry_after = response.headers.get("Retry-After", "")
                if retry_after.isdigit():
                    delay = max(delay, float(retry_after))
            if delay > MAX_RETRY_AFTER:
                raise SecError(f"SEC asked us to wait {delay:.0f} seconds; try again later")
            if attempt < MAX_ATTEMPTS:
                self._sleep(delay)
        raise SecError(f"Gave up on {url} after {MAX_ATTEMPTS} attempts ({problem})")

    def _wait_for_slot(self) -> None:
        if self._last_request is not None:
            wait = self._last_request + MIN_INTERVAL - self._clock()
            if wait > 0:
                self._sleep(wait)
        self._last_request = self._clock()


def cache_path(cache_dir: Path, url: str) -> Path:
    return cache_dir / httpx.URL(url).path.lstrip("/")


def _replace(source: Path, target: Path) -> None:
    # On Windows, antivirus or indexing can briefly lock a file that was just written.
    for _ in range(20):
        try:
            return os.replace(source, target)
        except PermissionError:
            time.sleep(0.05)
    os.replace(source, target)


def _parse(body: bytes) -> dict[str, Any]:
    # Decimal keeps reported values exactly as filed.
    try:
        return json.loads(body, parse_float=Decimal)
    except ValueError as error:
        raise SecError("SEC returned a response that is not valid JSON") from error
