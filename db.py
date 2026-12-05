"""SQLite state: which topics were used, and a log of every stage run."""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

import settings
from textutil import tokens

SCHEMA = """
CREATE TABLE IF NOT EXISTS topics(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_date TEXT NOT NULL,
  title TEXT NOT NULL,
  token_key TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'candidate',   -- candidate | selected | published | rejected
  score REAL DEFAULT 0,
  payload TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_topics_status ON topics(status);
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_date TEXT NOT NULL,
  stage TEXT NOT NULL,
  status TEXT NOT NULL,
  detail TEXT,
  created_at TEXT NOT NULL
);
"""


@contextmanager
def connect():
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def init_db():
    with connect() as c:
        c.executescript(SCHEMA)


def used_token_sets():
    """Token sets of topics already selected or published (used for de-duplication)."""
    with connect() as c:
        rows = c.execute("SELECT token_key FROM topics WHERE status IN ('selected','published')").fetchall()
    return [frozenset(r["token_key"].split()) for r in rows if r["token_key"]]


def save_candidates(run_date, candidates):
    """Replace today's un-actioned candidates with the fresh list."""
    with connect() as c:
        c.execute("DELETE FROM topics WHERE run_date=? AND status='candidate'", (run_date,))
        for cand in candidates:
            c.execute(
                "INSERT INTO topics(run_date,title,token_key,status,score,payload,created_at) VALUES(?,?,?,?,?,?,?)",
                (run_date, cand["topic"], " ".join(sorted(tokens(cand["topic"]))), "candidate",
                 cand.get("score", 0), json.dumps(cand, ensure_ascii=False), _now()),
            )


def set_status(run_date, title, status):
    with connect() as c:
        c.execute("UPDATE topics SET status=? WHERE run_date=? AND title=?", (status, run_date, title))


def log_stage(run_date, stage, status, detail=""):
    with connect() as c:
        c.execute("INSERT INTO runs(run_date,stage,status,detail,created_at) VALUES(?,?,?,?,?)",
                  (run_date, stage, status, detail[:500], _now()))
