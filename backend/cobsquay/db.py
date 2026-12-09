"""SQLite 连接与迁移。"""

from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

DEFAULT_DB = "data/cobsquay.sqlite"


def db_path() -> str:
    return os.environ.get("COBSQUAY_DB", DEFAULT_DB)


def ensure_data_dir(path: str) -> None:
    parent = Path(path).parent
    parent.mkdir(parents=True, exist_ok=True)


def connect() -> sqlite3.Connection:
    path = db_path()
    ensure_data_dir(path)
    # busy timeout：左右两路并发写时后者排队而非立刻 database is locked。
    conn = sqlite3.connect(path, check_same_thread=False, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    conn = connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    display_name TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS frame_versions (
    id INTEGER PRIMARY KEY,
    magic_hex TEXT UNIQUE NOT NULL,
    label TEXT NOT NULL,
    registered INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS berths (
    id INTEGER PRIMARY KEY,
    code TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    lane TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS telemetry_feeds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    berth_id INTEGER NOT NULL REFERENCES berths(id),
    hoist_label TEXT NOT NULL,
    raw_hex TEXT NOT NULL,
    payload_preview TEXT NOT NULL,
    stuffed_hex TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS sandbox_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    feed_id INTEGER REFERENCES telemetry_feeds(id),
    frame_hex TEXT NOT NULL,
    decode_ok INTEGER NOT NULL,
    slip_error TEXT,
    cobs_error TEXT,
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS formal_hoist_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    feed_id INTEGER NOT NULL REFERENCES telemetry_feeds(id),
    berth_id INTEGER NOT NULL REFERENCES berths(id),
    hoist_label TEXT NOT NULL,
    sequence_no INTEGER NOT NULL,
    payload_hex TEXT NOT NULL,
    frame_version_id INTEGER REFERENCES frame_versions(id),
    committed_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(berth_id, sequence_no)
);

CREATE TABLE IF NOT EXISTS refuse_frames (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    frame_hex TEXT NOT NULL,
    reason_code TEXT NOT NULL,
    reason_text TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS lineperf_samples (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    berth_id INTEGER NOT NULL REFERENCES berths(id),
    bps REAL NOT NULL,
    budget_bps REAL NOT NULL,
    stable INTEGER NOT NULL,
    kit_green INTEGER NOT NULL DEFAULT 0,
    parse_ok INTEGER NOT NULL DEFAULT 1,
    sampled_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS hoist_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action TEXT NOT NULL,
    detail TEXT NOT NULL,
    actor TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 刀6 乙路径「一次写入」：同一投喂至多进册一行，并发双送也只能成一行。
CREATE UNIQUE INDEX IF NOT EXISTS ux_formal_feed ON formal_hoist_entries(feed_id);
"""


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, ddl: str) -> None:
    cols = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {ddl}")


def migrate(conn: sqlite3.Connection | None = None) -> None:
    own = conn is None
    if own:
        conn = connect()
    assert conn is not None
    conn.executescript(SCHEMA)
    # 老库就地补列：线速采样的判帧结论位（刀6 齐套灯面同源）。
    _ensure_column(conn, "lineperf_samples", "parse_ok", "parse_ok INTEGER NOT NULL DEFAULT 1")
    if own:
        conn.commit()
        conn.close()