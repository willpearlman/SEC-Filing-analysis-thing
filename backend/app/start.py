"""Start the server: bring the database up to date, load the data if it is empty, then serve.

This is one process so that waking from sleep on a small server stays quick.
"""

import os

import uvicorn
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine

from app.config import BACKEND_DIR, DATA_DIR, load_env
from app.db import database_url
from app.main import app
from app.seed import load


def prepare_database() -> None:
    command.upgrade(Config(BACKEND_DIR / "alembic.ini"), "head")
    engine = create_engine(database_url())
    if load(engine, DATA_DIR):
        print("Loaded the preloaded companies", flush=True)
    engine.dispose()


def main() -> None:
    load_env()
    prepare_database()
    uvicorn.run(
        app, host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 8010))
    )


if __name__ == "__main__":
    main()
