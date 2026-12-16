"""
Local storage for one PondSentinel installation. One SQLite file, no server.

Raw audio is never written into this database. The data charter says pond
audio stays where it was recorded, because it carries conversation from the
bank, so what is stored is the nine features, a checksum used to recognise a
recording submitted twice, and the local path if the file is kept.
"""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from typing import Iterator

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE ponds (
    id          TEXT PRIMARY KEY,
    species     TEXT NOT NULL,
    language    TEXT NOT NULL,
    phone       TEXT,
    start_date  TEXT NOT NULL,
    learn_days  INTEGER NOT NULL,
    simulated   INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);
CREATE TABLE observations (
    id            INTEGER PRIMARY KEY,
    pond_id       TEXT NOT NULL REFERENCES ponds(id),
    recorded_at   TEXT NOT NULL,
    day           INTEGER NOT NULL,
    hour          INTEGER NOT NULL,
    source        TEXT NOT NULL CHECK (source IN ('recording', 'simulated')),
    audio_path    TEXT,
    audio_sha256  TEXT,
    duration_s    REAL NOT NULL,
    do_mg_l       REAL,
    temp_c        REAL,
    ph            REAL,
    tan_mg_l      REAL,
    nh3_mg_l      REAL,
    water_status  TEXT NOT NULL,
    score         REAL NOT NULL,
    ready         INTEGER NOT NULL,
    learning      INTEGER NOT NULL,
    level         TEXT NOT NULL,
    label         TEXT NOT NULL,
    driver        TEXT,
    reasons       TEXT NOT NULL,
    action        TEXT NOT NULL,
    features      TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    UNIQUE (pond_id, recorded_at),
    UNIQUE (pond_id, audio_sha256)
);
CREATE TABLE alerts (
    id              INTEGER PRIMARY KEY,
    observation_id  INTEGER NOT NULL UNIQUE REFERENCES observations(id),
    pond_id         TEXT NOT NULL REFERENCES ponds(id),
    level           TEXT NOT NULL,
    label           TEXT NOT NULL,
    question        TEXT,
    notified        INTEGER NOT NULL,
    sms_en          TEXT NOT NULL,
    sms_pcm         TEXT NOT NULL,
    sms_yo          TEXT NOT NULL,
    created_at      TEXT NOT NULL
);
CREATE TABLE messages (
    id          INTEGER PRIMARY KEY,
    alert_id    INTEGER NOT NULL REFERENCES alerts(id),
    pond_id     TEXT NOT NULL REFERENCES ponds(id),
    phone       TEXT,
    language    TEXT NOT NULL,
    body        TEXT NOT NULL,
    segments    INTEGER NOT NULL,
    status      TEXT NOT NULL,
    detail      TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE TABLE replies (
    id           INTEGER PRIMARY KEY,
    pond_id      TEXT NOT NULL REFERENCES ponds(id),
    alert_id     INTEGER REFERENCES alerts(id),
    body         TEXT NOT NULL,
    answer       TEXT CHECK (answer IN ('yes', 'no')),
    received_at  TEXT NOT NULL
);
CREATE TABLE monitor_state (
    pond_id         TEXT PRIMARY KEY REFERENCES ponds(id),
    state           TEXT NOT NULL,
    engine_version  TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
CREATE INDEX idx_alerts_pond ON alerts (pond_id, id);
CREATE INDEX idx_messages_phone ON messages (phone, id);
CREATE INDEX idx_replies_alert ON replies (alert_id);
"""


class Store:
    """Thin wrapper over one SQLite connection. Use one per thread."""

    def __init__(self, path: str):
        self.path = path
        if path != ":memory:":
            os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        # isolation_level=None: transactions are opened explicitly below, so
        # that reading the monitor state and writing it back is one unit even
        # when the dashboard and the command line are both running.
        self.db = sqlite3.connect(path, timeout=30, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys = ON")
        self._migrate()

    def _migrate(self) -> None:
        if self._version() == SCHEMA_VERSION:
            return
        with self.transaction():
            version = self._version()   # another process may have just done it
            if version == 0:
                for statement in SCHEMA.split(";"):
                    if statement.strip():
                        self.db.execute(statement)
                self.db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            elif version != SCHEMA_VERSION:
                raise RuntimeError(
                    f"{self.path} uses database version {version}; this "
                    f"PondSentinel understands version {SCHEMA_VERSION}"
                )

    def _version(self) -> int:
        return self.db.execute("PRAGMA user_version").fetchone()[0]

    def close(self) -> None:
        self.db.close()

    def __enter__(self) -> "Store":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    @contextmanager
    def transaction(self) -> Iterator[None]:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    # --- generic helpers; column names come from this package, never from users

    def insert(self, table: str, **values) -> int:
        cols = ", ".join(values)
        marks = ", ".join("?" for _ in values)
        cur = self.db.execute(
            f"INSERT INTO {table} ({cols}) VALUES ({marks})", tuple(values.values())
        )
        return int(cur.lastrowid)

    def one(self, sql: str, *params) -> dict | None:
        row = self.db.execute(sql, params).fetchone()
        return dict(row) if row is not None else None

    def all(self, sql: str, *params) -> list[dict]:
        return [dict(r) for r in self.db.execute(sql, params).fetchall()]

    # --- ponds

    def pond(self, pond_id: str) -> dict | None:
        return self.one("SELECT * FROM ponds WHERE id = ?", pond_id)

    def ponds(self) -> list[dict]:
        return self.all("SELECT * FROM ponds ORDER BY id")

    # --- engine state

    def load_state(self, pond_id: str) -> dict | None:
        row = self.one("SELECT state FROM monitor_state WHERE pond_id = ?", pond_id)
        return json.loads(row["state"]) if row else None

    def save_state(self, pond_id: str, state: dict, engine_version: str, now: str) -> None:
        self.db.execute(
            "INSERT INTO monitor_state (pond_id, state, engine_version, updated_at) "
            "VALUES (?, ?, ?, ?) ON CONFLICT (pond_id) DO UPDATE SET "
            "state = excluded.state, engine_version = excluded.engine_version, "
            "updated_at = excluded.updated_at",
            (pond_id, json.dumps(state, allow_nan=False), engine_version, now),
        )

    # --- observations, alerts, messages, replies

    def latest_observation(self, pond_id: str) -> dict | None:
        return self.one(
            "SELECT * FROM observations WHERE pond_id = ? "
            "ORDER BY recorded_at DESC LIMIT 1", pond_id)

    def observations(self, pond_id: str, limit: int = 400) -> list[dict]:
        """Most recent observations, oldest first."""
        rows = self.all(
            "SELECT * FROM observations WHERE pond_id = ? "
            "ORDER BY recorded_at DESC LIMIT ?", pond_id, limit)
        return rows[::-1]

    def alerts(self, pond_id: str, limit: int = 100) -> list[dict]:
        """Most recent alerts first, with the observation each came from."""
        return self.all(
            "SELECT a.*, o.recorded_at, o.score, o.reasons, o.action, "
            "m.status AS sms_status, m.language AS sms_language, m.segments "
            "FROM alerts a JOIN observations o ON o.id = a.observation_id "
            "LEFT JOIN messages m ON m.alert_id = a.id "
            "WHERE a.pond_id = ? ORDER BY a.id DESC LIMIT ?", pond_id, limit)

    def latest_notified_alert(self, pond_id: str) -> dict | None:
        return self.one(
            "SELECT * FROM alerts WHERE pond_id = ? AND notified = 1 "
            "ORDER BY id DESC LIMIT 1", pond_id)

    def latest_message_to(self, phone: str) -> dict | None:
        return self.one(
            "SELECT * FROM messages WHERE phone = ? ORDER BY id DESC LIMIT 1", phone)

    def replies(self, pond_id: str) -> list[dict]:
        return self.all(
            "SELECT * FROM replies WHERE pond_id = ? ORDER BY id DESC", pond_id)
