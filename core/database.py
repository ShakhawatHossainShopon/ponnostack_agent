import sqlite3
from contextlib import contextmanager
from typing import Iterator
from core.config import settings


def init_db() -> None:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    with get_connection() as conn:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS agent_meta (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                version TEXT NOT NULL,
                ai_connected INTEGER NOT NULL DEFAULT 0,
                ai_model TEXT,
                last_ai_error TEXT,
                updated_at TEXT NOT NULL
            )
            """
        )


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(settings.DB_PATH), timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()
