from __future__ import annotations

import hashlib
import json
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from flask import current_app, request
from werkzeug.security import generate_password_hash


def data_dir():
    return Path(current_app.config.get("MES_DATA_DIR") or os.environ.get(
        "MES_DATA_DIR", str(Path.home() / ".damping-mes")
    ))


@contextmanager
def database():
    folder = data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(folder / "workspace.sqlite3", timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    try:
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


def initialize():
    with database() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('admin','user')),
            active INTEGER NOT NULL DEFAULT 1, must_change INTEGER NOT NULL DEFAULT 1,
            created_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            csrf TEXT NOT NULL, expires REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS audit (
            id INTEGER PRIMARY KEY, at REAL NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
            ip TEXT NOT NULL, user_agent TEXT NOT NULL, success INTEGER NOT NULL, detail TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS audit_login ON audit(action,at);
        CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS pipelines (
            id TEXT PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users(id),
            name TEXT NOT NULL, spec TEXT NOT NULL, revision INTEGER NOT NULL,
            validated_hash TEXT, updated_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS releases (
            id TEXT PRIMARY KEY, pipeline_id TEXT NOT NULL REFERENCES pipelines(id),
            version INTEGER NOT NULL, spec TEXT NOT NULL, digest TEXT NOT NULL,
            engine TEXT NOT NULL, published_by INTEGER NOT NULL REFERENCES users(id),
            published_at REAL NOT NULL, UNIQUE(pipeline_id,version));
        CREATE TABLE IF NOT EXISTS runs (
            id TEXT PRIMARY KEY, release_id TEXT REFERENCES releases(id),
            pipeline_id TEXT NOT NULL REFERENCES pipelines(id),
            actor INTEGER NOT NULL REFERENCES users(id), at REAL NOT NULL, result TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS conversations (
            id TEXT PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            pipeline_id TEXT NOT NULL REFERENCES pipelines(id), stage TEXT NOT NULL,
            endpoint TEXT NOT NULL, context_id TEXT, task_id TEXT,
            task_state TEXT, busy INTEGER NOT NULL DEFAULT 0,
            UNIQUE(owner,pipeline_id,stage));
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            role TEXT NOT NULL, content TEXT NOT NULL, at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS chat_threads (
            id TEXT PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            title TEXT NOT NULL, scope TEXT NOT NULL, auto_scope INTEGER NOT NULL DEFAULT 1,
            pipeline_id TEXT REFERENCES pipelines(id), endpoint TEXT,
            context_id TEXT, task_id TEXT, task_state TEXT, busy INTEGER NOT NULL DEFAULT 0,
            created_at REAL NOT NULL, updated_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS chat_messages (
            id INTEGER PRIMARY KEY, thread_id TEXT NOT NULL REFERENCES chat_threads(id) ON DELETE CASCADE,
            role TEXT NOT NULL, content TEXT NOT NULL, at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS chat_files (
            id TEXT PRIMARY KEY, thread_id TEXT NOT NULL REFERENCES chat_threads(id) ON DELETE CASCADE,
            name TEXT NOT NULL, mime TEXT NOT NULL, data BLOB NOT NULL, size INTEGER NOT NULL, at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS board_results (
            id TEXT PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            title TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL, at REAL NOT NULL);
        """)
        columns = {row[1] for row in db.execute("PRAGMA table_info(conversations)")}
        for name, definition in (("task_state", "TEXT"), ("busy", "INTEGER NOT NULL DEFAULT 0")):
            if name not in columns:
                db.execute(f"ALTER TABLE conversations ADD COLUMN {name} {definition}")
        db.execute("BEGIN IMMEDIATE")
        # Only an entirely new workspace receives the documented bootstrap account.
        if not db.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            password = os.environ.get("MES_BOOTSTRAP_PASSWORD", "admin123")
            db.execute(
                "INSERT INTO users(username,password_hash,role,created_at) VALUES (?,?,?,?)",
                ("admin", generate_password_hash(password), "admin", time.time()),
            )
        db.execute("INSERT OR IGNORE INTO settings VALUES (1,?)", (json.dumps({
            "schema": "GUOKUNCPS", "objects": [], "agents": {}
        }),))


def audit(db, actor, action, success=True, detail=""):
    db.execute(
        "INSERT INTO audit(at,actor,action,ip,user_agent,success,detail) VALUES (?,?,?,?,?,?,?)",
        (time.time(), str(actor)[:80], action, request.remote_addr or "",
         request.user_agent.string[:300], int(success), str(detail)[:500]),
    )


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def new_token():
    return secrets.token_urlsafe(32)


def settings():
    with database() as db:
        return json.loads(db.execute("SELECT value FROM settings WHERE id=1").fetchone()[0])
