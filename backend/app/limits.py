"""Request limits for the public API, kept in memory. They assume a single server process."""

import os
import time
from collections import Counter
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse

PER_VISITOR = 120  # a minute; heavy DCF editing stays well under this
OVERALL = 300  # a minute, from everyone; holds even if a visitor fakes their address
MAX_BODY_BYTES = 10_000


class RateLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._minute = -1
        self._visitors: Counter[str] = Counter()
        self._total = 0

    def allow(self, visitor: str) -> bool:
        minute = int(self._clock() // 60)
        if minute != self._minute:
            self._minute, self._total = minute, 0
            self._visitors.clear()
        if self._total >= OVERALL or self._visitors[visitor] >= PER_VISITOR:
            return False
        self._total += 1
        self._visitors[visitor] += 1
        return True


def visitor_address(request: Request) -> str:
    # Behind a host's proxy every request comes from the proxy, so read the header it sets.
    header = os.environ.get("CLIENT_IP_HEADER")
    if header and (address := request.headers.get(header)):
        return address
    return request.client.host if request.client else "unknown"


async def limit_requests(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    if not request.url.path.startswith("/api/"):
        return await call_next(request)
    if not request.app.state.limiter.allow(visitor_address(request)):
        return JSONResponse(
            {"detail": "Too many requests. Wait a minute and try again."},
            status_code=429,
            headers={"Retry-After": "60"},
        )
    if request.method == "POST":
        length = request.headers.get("content-length", "")
        if not length.isdigit() or int(length) > MAX_BODY_BYTES:
            return JSONResponse({"detail": "The request is too large"}, status_code=413)
    return await call_next(request)
