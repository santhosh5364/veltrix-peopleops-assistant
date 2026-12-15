from __future__ import annotations

import sqlite3
from pathlib import Path


def get_connection(db_path: Path | str) -> sqlite3.Connection:
    connection = sqlite3.connect(str(db_path), check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def init_extra_tables(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS holidays (
            region TEXT NOT NULL,
            holiday_date TEXT NOT NULL,
            name TEXT NOT NULL,
            source_doc_id TEXT NOT NULL,
            PRIMARY KEY (region, holiday_date)
        );

        CREATE TABLE IF NOT EXISTS ingestion_meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        """
    )
    connection.commit()