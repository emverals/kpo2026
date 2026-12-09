"""Доступ к SQLite Gateway: схема реестра сдач и контекстный менеджер транзакции."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS submissions (
    id            TEXT PRIMARY KEY,
    student       TEXT NOT NULL,
    assignment    TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    filename      TEXT NOT NULL,
    artifact_id   TEXT,
    report_id     TEXT,
    status        TEXT NOT NULL,
    success       INTEGER,
    error_code    TEXT,
    error_message TEXT
);
CREATE INDEX IF NOT EXISTS idx_submissions_assignment ON submissions (assignment);
CREATE INDEX IF NOT EXISTS idx_submissions_status ON submissions (status);
"""


def init_db(db_path: Path) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(_connect(db_path)) as conn:
        conn.executescript(SCHEMA)
        conn.commit()


def _connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def transaction(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Открывает соединение, фиксирует изменения при успехе и откатывает при ошибке."""
    conn = _connect(db_path)
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()
