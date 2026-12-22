from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import router
from app.config import WEB_DIR, load_env
from app.limits import RateLimiter, limit_requests


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    load_env()
    yield


app = FastAPI(title="SEC Filing Analysis Engine", lifespan=lifespan)
app.state.limiter = RateLimiter()
app.middleware("http")(limit_requests)
app.include_router(router)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# In production this server also serves the built page. In development, Vite does.
if WEB_DIR.exists():
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True))
