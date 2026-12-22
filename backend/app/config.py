import os
from pathlib import Path

BACKEND_DIR = Path(__file__).parents[1]
ENV_FILE = BACKEND_DIR.parent / ".env"
SEC_CACHE_DIR = BACKEND_DIR / ".cache" / "sec"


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
