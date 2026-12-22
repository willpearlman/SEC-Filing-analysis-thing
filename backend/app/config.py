import os
from decimal import Decimal, InvalidOperation
from pathlib import Path

BACKEND_DIR = Path(__file__).parents[1]
ENV_FILE = BACKEND_DIR.parent / ".env"
SEC_CACHE_DIR = BACKEND_DIR / ".cache" / "sec"
PROMPTS_DIR = BACKEND_DIR.parent / "prompts"
DOCS_DIR = BACKEND_DIR.parent / "docs"
DATA_DIR = BACKEND_DIR.parent / "data"
WEB_DIR = BACKEND_DIR.parent / "frontend" / "dist"


def load_env(path: Path = ENV_FILE) -> None:
    """Load KEY=VALUE lines from .env. Variables that are already set win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        key, separator, value = line.strip().partition("=")
        if separator and not key.startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


def sec_user_agent() -> str:
    agent = os.environ.get("SEC_USER_AGENT", "")
    if "@" not in agent:
        raise RuntimeError("Set SEC_USER_AGENT in .env to your name and email; the SEC requires it")
    return agent


def anthropic_api_key() -> str:
    key = os.environ.get("ANTHROPIC_API_KEY", "")
    if not key:
        raise RuntimeError("Set ANTHROPIC_API_KEY in .env; create one at platform.claude.com")
    return key


def llm_model() -> str:
    return os.environ.get("LLM_MODEL") or "claude-haiku-5-5"


def llm_spend_cap() -> Decimal:
    raw = os.environ.get("LLM_SPEND_CAP_USD", "")
    try:
        cap = Decimal(raw)
    except InvalidOperation:
        cap = Decimal("NaN")
    if not cap.is_finite() or cap < 0:
        raise RuntimeError(f"Set LLM_SPEND_CAP_USD in .env to a dollar amount, got {raw!r}")
    return cap
