"""Small SQLite helpers. Every query uses ? parameters (no string-built values)."""
import os
import sqlite3

from flask import current_app, g


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"], timeout=10)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def query(sql, args=()):
    return get_db().execute(sql, args).fetchall()


def one(sql, args=()):
    return get_db().execute(sql, args).fetchone()


def execute(sql, args=()):
    conn = get_db()
    cursor = conn.execute(sql, args)
    conn.commit()
    return cursor


def save(table, data, key=None, value=None):
    """Insert a row, or update the row where key = value.
    Table and column names only ever come from our own code."""
    columns = list(data)
    if key is None:
        marks = ",".join("?" * len(columns))
        sql = f"INSERT INTO {table} ({','.join(columns)}) VALUES ({marks})"
        return execute(sql, list(data.values())).lastrowid
    sets = ",".join(f"{c}=?" for c in columns)
    execute(f"UPDATE {table} SET {sets} WHERE {key}=?", [*data.values(), value])
    return value


def close_db(_error=None):
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


# Columns added after the first release.
NEW_COLUMNS = {"providers": ["cell"], "businesses": ["cell"], "jobs": ["sector", "cell"]}
# Tables whose allowed values changed: {table: a word the new definition contains}
REBUILD = {"applications": "'hired'", "reports": "'message'"}


def init_db():
    """Create missing tables and upgrade old ones. Safe to run on every start."""
    conn = get_db()
    old = []
    for table, marker in REBUILD.items():
        row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
        if row and marker not in row["sql"]:
            conn.execute(f"ALTER TABLE {table} RENAME TO {table}_old")
            old.append(table)
    with open(os.path.join(current_app.root_path, "schema.sql"), encoding="utf-8") as handle:
        conn.executescript(handle.read())
    # A leftover _old table (interrupted upgrade) is finished here too.
    for table in REBUILD:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name=?", (f"{table}_old",)).fetchone():
            names = ",".join(r["name"] for r in conn.execute(f"PRAGMA table_info({table}_old)"))
            conn.executescript(f"BEGIN; INSERT OR IGNORE INTO {table} ({names}) SELECT {names} FROM {table}_old; "
                               f"DROP TABLE {table}_old; COMMIT;")
    if old:  # dropping the old tables also dropped their indexes
        with open(os.path.join(current_app.root_path, "schema.sql"), encoding="utf-8") as handle:
            conn.executescript(handle.read())
    for table, columns in NEW_COLUMNS.items():
        have = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        for column in columns:
            if column not in have:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT")
    conn.commit()
    conn.execute("PRAGMA journal_mode = WAL")


def init_app(app):
    app.teardown_appcontext(close_db)
