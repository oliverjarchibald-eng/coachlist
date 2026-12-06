"""SQLite connections and transaction boundaries."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path

SCHEMA_VERSION = 1


class Database:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        with_connection = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        try:
            with_connection.row_factory = sqlite3.Row
            with_connection.execute("PRAGMA foreign_keys = ON")
            yield with_connection
        finally:
            with_connection.close()

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, SCHEMA_VERSION):
                raise RuntimeError(f"Unsupported database schema version {version}")
            connection.execute("PRAGMA journal_mode = WAL")
            if version == 0:
                schema = files("coachlist").joinpath("schema.sql").read_text(encoding="utf-8")
                connection.executescript(schema)

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        with self.connect() as connection:
            connection.execute("BEGIN IMMEDIATE")
            try:
                yield connection
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
