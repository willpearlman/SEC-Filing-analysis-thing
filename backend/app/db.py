import os
import re


def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set; see .env.example")
    # Hosts hand out postgres:// or postgresql://, which SQLAlchemy would open with another driver.
    return re.sub(r"^postgres(ql)?://", "postgresql+psycopg://", url)
