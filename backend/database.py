"""SQLite catalogue and anonymous workspace persistence."""
from __future__ import annotations

import hashlib
import math
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from flask import current_app, g

from .recommender import FIELDS, load_schemes

SCHEMA_VERSION = 1
STATUSES = ("saved", "researching", "ready", "applied")
RETENTION_DAYS = 30
DETAIL_FIELDS = tuple(field for field in FIELDS if field not in {"scheme_id", "category"})
SCHEME_COLUMNS = ", ".join(f"s.{field}" for field in ("scheme_id", *DETAIL_FIELDS))
SELECT_SCHEME = f"SELECT {SCHEME_COLUMNS}, s.category, s.active FROM schemes s"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


def initialize(db_path: str | Path, data_path: str | Path) -> None:
    """Atomically seed a validated catalogue, preserving saved entries across restarts."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = Path(data_path)
    catalogue = load_schemes(data)
    digest = hashlib.sha256(data.read_bytes()).hexdigest()
    with connect(path) as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("BEGIN IMMEDIATE")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version not in (0, SCHEMA_VERSION):
            raise RuntimeError(f"Unsupported database schema version {version}.")
        conn.execute("CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS categories (name TEXT PRIMARY KEY COLLATE NOCASE)")
        fields = ", ".join(f"{field} TEXT NOT NULL" for field in DETAIL_FIELDS)
        conn.execute(f"""CREATE TABLE IF NOT EXISTS schemes (
            scheme_id TEXT PRIMARY KEY,
            category TEXT NOT NULL REFERENCES categories(name),
            {fields},
            catalogue_order INTEGER NOT NULL,
            active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0, 1))
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS schemes_category_order_idx ON schemes(active, category, catalogue_order)")
        conn.execute("CREATE TABLE IF NOT EXISTS workspaces (id TEXT PRIMARY KEY, last_seen TEXT NOT NULL)")
        conn.execute(f"""CREATE TABLE IF NOT EXISTS saved_schemes (
            workspace_id TEXT NOT NULL REFERENCES workspaces(id) ON DELETE CASCADE,
            scheme_id TEXT NOT NULL REFERENCES schemes(scheme_id),
            status TEXT NOT NULL CHECK(status IN ({", ".join(repr(status) for status in STATUSES)})),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY(workspace_id, scheme_id)
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS saved_workspace_updated_idx ON saved_schemes(workspace_id, updated_at)")
        previous = conn.execute("SELECT value FROM metadata WHERE key='catalogue_sha256'").fetchone()
        if not previous or previous["value"] != digest:
            # Mark removed schemes as retired instead of breaking existing shortlist foreign keys.
            conn.execute("UPDATE schemes SET active=0")
            columns = ("scheme_id", "category", *DETAIL_FIELDS, "catalogue_order", "active")
            updates = ", ".join(f"{column}=excluded.{column}" for column in columns if column != "scheme_id")
            insert = (f"INSERT INTO schemes ({', '.join(columns)}) "
                      f"VALUES ({', '.join('?' for _ in columns)}) "
                      f"ON CONFLICT(scheme_id) DO UPDATE SET {updates}")
            for index, row in enumerate(catalogue):
                conn.execute("INSERT OR IGNORE INTO categories(name) VALUES (?)", (row["category"],))
                conn.execute(insert, (*[row[field] for field in columns[:-2]], index, 1))
            conn.execute("INSERT INTO metadata(key,value) VALUES('catalogue_sha256',?) "
                         "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (digest,))
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        prune(conn)
    conn.close()


def db() -> sqlite3.Connection:
    if "database" not in g:
        g.database = connect(current_app.config["DATABASE_PATH"])
    return g.database


def close_db(_error=None) -> None:
    conn = g.pop("database", None)
    if conn is not None:
        conn.close()


def scheme_dict(row: sqlite3.Row) -> dict:
    return {field: row[field] for field in FIELDS}


def all_schemes(conn: sqlite3.Connection) -> list[dict]:
    return [scheme_dict(row) for row in conn.execute(SELECT_SCHEME + " WHERE s.active=1 ORDER BY s.catalogue_order")]


def get_scheme(conn: sqlite3.Connection, scheme_id: str) -> dict | None:
    row = conn.execute(SELECT_SCHEME + " WHERE s.active=1 AND s.scheme_id=?", (scheme_id,)).fetchone()
    return scheme_dict(row) if row else None


def get_categories(conn: sqlite3.Connection) -> list[dict]:
    return [dict(row) for row in conn.execute(
        "SELECT category AS name, COUNT(*) AS count FROM schemes WHERE active=1 GROUP BY category ORDER BY category COLLATE NOCASE"
    )]


def browse(conn, query="", category="", sort="catalogue", page=None, limit=None):
    predicates = ["s.active=1"]
    params = []
    if category:
        predicates.append("s.category=? COLLATE NOCASE")
        params.append(category)
    if query:
        predicates.append("instr(lower(s.scheme_name || ' ' || s.category || ' ' || s.description || ' ' || s.government_department),lower(?))>0")
        params.append(query)
    where = " WHERE " + " AND ".join(predicates)
    total = conn.execute("SELECT COUNT(*) FROM schemes s" + where, params).fetchone()[0]
    order = {"catalogue": "s.catalogue_order", "name": "s.scheme_name COLLATE NOCASE, s.scheme_id"}[sort]
    sql = SELECT_SCHEME + where + " ORDER BY " + order
    if page is not None and limit is not None:
        sql += " LIMIT ? OFFSET ?"
        params.extend((limit, (page - 1) * limit))
    items = [scheme_dict(row) for row in conn.execute(sql, params)]
    return {"count": total, "schemes": items, "page": page or 1,
            "page_size": limit or len(items), "total_pages": math.ceil(total / limit) if limit else int(bool(total))}


def prune(conn: sqlite3.Connection) -> None:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)).isoformat(timespec="seconds")
    conn.execute("DELETE FROM workspaces WHERE last_seen < ?", (cutoff,))


def list_saved(conn, workspace_id):
    rows = conn.execute(
        f"""SELECT {SCHEME_COLUMNS}, s.category, s.active, w.status, w.created_at, w.updated_at
        FROM saved_schemes w JOIN schemes s ON s.scheme_id=w.scheme_id
        JOIN workspaces owner ON owner.id=w.workspace_id
        WHERE w.workspace_id=? AND owner.last_seen>=?
        ORDER BY w.created_at DESC, s.scheme_id""",
        (workspace_id, (datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)).isoformat(timespec="seconds"))
    )
    items = [{"scheme": scheme_dict(row), "available": bool(row["active"]), "status": row["status"],
              "created_at": row["created_at"], "updated_at": row["updated_at"]} for row in rows]
    counts = {status: sum(item["status"] == status for item in items) for status in STATUSES}
    return {"items": items, "counts": counts, "total": len(items), "retention_days": RETENTION_DAYS}


def save(conn, workspace_id, scheme_id):
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        prune(conn)
        if not get_scheme(conn, scheme_id):
            return False
        timestamp = now_iso()
        conn.execute("INSERT INTO workspaces(id,last_seen) VALUES(?,?) "
                     "ON CONFLICT(id) DO UPDATE SET last_seen=excluded.last_seen", (workspace_id, timestamp))
        # PUT is idempotent: saving an existing entry must not reset tracking progress.
        conn.execute("INSERT OR IGNORE INTO saved_schemes(workspace_id,scheme_id,status,created_at,updated_at) "
                     "VALUES(?,?,'saved',?,?)", (workspace_id, scheme_id, timestamp, timestamp))
    return True


def change_status(conn, workspace_id, scheme_id, status):
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        prune(conn)
        timestamp = now_iso()
        updated = conn.execute("UPDATE saved_schemes SET status=?,updated_at=? WHERE workspace_id=? AND scheme_id=?",
                               (status, timestamp, workspace_id, scheme_id)).rowcount
        if updated:
            conn.execute("UPDATE workspaces SET last_seen=? WHERE id=?", (timestamp, workspace_id))
    return bool(updated)


def remove(conn, workspace_id, scheme_id):
    with conn:
        conn.execute("BEGIN IMMEDIATE")
        prune(conn)
        conn.execute("DELETE FROM saved_schemes WHERE workspace_id=? AND scheme_id=?", (workspace_id, scheme_id))
        conn.execute("UPDATE workspaces SET last_seen=? WHERE id=?", (now_iso(), workspace_id))


def clear(conn, workspace_id):
    with conn:
        conn.execute("DELETE FROM workspaces WHERE id=?", (workspace_id,))
