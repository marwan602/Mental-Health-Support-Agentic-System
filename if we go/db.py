"""SQLite storage. One connection per thread, WAL mode, plain SQL."""
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from uuid import uuid4

from . import config

_local = threading.local()

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('patient','clinician')), age INTEGER, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS auth_sessions(
  token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS assignments(
  patient_id TEXT PRIMARY KEY REFERENCES users(id), clinician_id TEXT NOT NULL REFERENCES users(id));
CREATE TABLE IF NOT EXISTS assessments(
  id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES users(id),
  engine_mode TEXT NOT NULL, engine_ref TEXT NOT NULL,
  state TEXT NOT NULL, end_reason TEXT, engine_end_reason TEXT, accepted_replies INTEGER NOT NULL DEFAULT 0,
  current_question_id TEXT, reconnecting INTEGER NOT NULL DEFAULT 0, closing_text TEXT,
  handoff_json TEXT, stopped_early INTEGER NOT NULL DEFAULT 0, last_error TEXT,
  outcome TEXT, interpretation TEXT, info_request TEXT, reviewed_at TEXT,
  created_at TEXT NOT NULL, completed_at TEXT);
CREATE TABLE IF NOT EXISTS assessment_messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT, assessment_id TEXT NOT NULL REFERENCES assessments(id),
  seq INTEGER NOT NULL, speaker TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL,
  question_id TEXT, engine_ref TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS assessment_replies(
  id TEXT PRIMARY KEY, assessment_id TEXT NOT NULL REFERENCES assessments(id), question_id TEXT NOT NULL,
  idempotency_key TEXT, kind TEXT NOT NULL, text TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL,
  UNIQUE(assessment_id, question_id));
CREATE TABLE IF NOT EXISTS plans(
  id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES users(id), assessment_id TEXT NOT NULL REFERENCES assessments(id),
  status TEXT NOT NULL, mode TEXT NOT NULL, raw_text TEXT, error TEXT,
  decision TEXT NOT NULL DEFAULT 'pending', rationale TEXT, decided_by TEXT, decided_at TEXT,
  created_at TEXT NOT NULL, ready_at TEXT);
CREATE TABLE IF NOT EXISTS therapy_state(
  patient_id TEXT PRIMARY KEY REFERENCES users(id), state_json TEXT NOT NULL, sessions_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS therapy_sessions(
  id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES users(id), plan_id TEXT NOT NULL REFERENCES plans(id),
  number INTEGER NOT NULL, mode TEXT NOT NULL, engine_ref TEXT, state TEXT NOT NULL, reconnecting INTEGER NOT NULL DEFAULT 0,
  agenda_json TEXT, phase TEXT, practice_card TEXT, summary_json TEXT, archive_json TEXT, error TEXT,
  created_at TEXT NOT NULL, completed_at TEXT);
CREATE TABLE IF NOT EXISTS therapy_messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL REFERENCES therapy_sessions(id),
  seq INTEGER NOT NULL, speaker TEXT NOT NULL, text TEXT NOT NULL, turn_id TEXT, meta_json TEXT, created_at TEXT NOT NULL,
  UNIQUE(session_id, turn_id));
CREATE TABLE IF NOT EXISTS practices(
  id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES users(id), session_id TEXT, text TEXT NOT NULL,
  done INTEGER NOT NULL DEFAULT 0, from_session INTEGER, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS jobs(
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, ref TEXT NOT NULL, status TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0, error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS session_feedback(
  session_id TEXT PRIMARY KEY REFERENCES therapy_sessions(id), patient_id TEXT NOT NULL REFERENCES users(id),
  rating INTEGER NOT NULL, note TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS checkins(
  id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES users(id), week INTEGER NOT NULL, answers_json TEXT NOT NULL,
  total INTEGER NOT NULL, level INTEGER NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS safety_flags(
  id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES users(id), source TEXT NOT NULL, detail TEXT,
  created_at TEXT NOT NULL, handled_by TEXT, handled_at TEXT);
CREATE TABLE IF NOT EXISTS journal_entries(
  id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES users(id), title TEXT NOT NULL, body TEXT NOT NULL, tag TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS user_prefs(patient_id TEXT PRIMARY KEY REFERENCES users(id), prefs_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS trusted_contacts(patient_id TEXT PRIMARY KEY REFERENCES users(id), name TEXT NOT NULL, phone TEXT, note TEXT);
CREATE TABLE IF NOT EXISTS progress_reviews(
  id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES users(id), clinician_id TEXT NOT NULL REFERENCES users(id),
  decision TEXT NOT NULL, note TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS activity_logs(
  id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES users(id), activity_id TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS talk_messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id TEXT NOT NULL REFERENCES users(id), speaker TEXT NOT NULL, text TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS companion(
  patient_id TEXT PRIMARY KEY REFERENCES users(id),
  name TEXT NOT NULL DEFAULT 'Pip',
  last_interaction TEXT,
  last_action TEXT,
  interactions_count INTEGER NOT NULL DEFAULT 0,
  prefs_json TEXT NOT NULL DEFAULT '{}',
  updated_at TEXT NOT NULL);
DROP INDEX IF EXISTS one_open_assessment;
CREATE UNIQUE INDEX IF NOT EXISTS one_open_assessment ON assessments(patient_id) WHERE state IN ('awaiting_reply','processing','paused');
CREATE UNIQUE INDEX IF NOT EXISTS one_open_therapy_session ON therapy_sessions(patient_id) WHERE state IN ('preparing','awaiting_reply','processing');
CREATE TABLE IF NOT EXISTS monitoring_batches(
  id TEXT PRIMARY KEY,
  week_key TEXT NOT NULL,
  batch_job_name TEXT,
  state TEXT NOT NULL,
  session_count INTEGER NOT NULL DEFAULT 0,
  request_keys_json TEXT,
  error TEXT,
  created_at TEXT NOT NULL,
  completed_at TEXT);
CREATE TABLE IF NOT EXISTS monitoring_evaluations(
  id TEXT PRIMARY KEY,
  batch_id TEXT NOT NULL REFERENCES monitoring_batches(id),
  session_id TEXT NOT NULL UNIQUE REFERENCES therapy_sessions(id),
  patient_id TEXT NOT NULL REFERENCES users(id),
  week_key TEXT NOT NULL,
  modality TEXT NOT NULL,
  adherence_pct REAL NOT NULL,
  universal_avg REAL NOT NULL,
  scores_json TEXT NOT NULL,
  rationales_json TEXT NOT NULL,
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY AUTOINCREMENT, actor_id TEXT, action TEXT NOT NULL, target TEXT, at TEXT NOT NULL);
"""


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def new_id() -> str:
    return uuid4().hex


def conn() -> sqlite3.Connection:
    c = getattr(_local, "c", None)
    if c is None:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(config.DB_PATH, timeout=30, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA busy_timeout=30000")
        _local.c = c
    return c


def init() -> None:
    conn().executescript(SCHEMA)
    cols = {r["name"] for r in conn().execute("PRAGMA table_info(assessments)")}
    if "paused_at" not in cols:                           # added after the first release
        conn().execute("ALTER TABLE assessments ADD COLUMN paused_at TEXT")
    ccols = {r["name"] for r in conn().execute("PRAGMA table_info(companion)")}
    if "prefs_json" not in ccols:
        conn().execute("ALTER TABLE companion ADD COLUMN prefs_json TEXT NOT NULL DEFAULT '{}'")
    mb_cols = {r["name"] for r in conn().execute("PRAGMA table_info(monitoring_batches)")}
    if "request_keys_json" not in mb_cols:
        conn().execute("ALTER TABLE monitoring_batches ADD COLUMN request_keys_json TEXT")
    if "error" not in mb_cols:
        conn().execute("ALTER TABLE monitoring_batches ADD COLUMN error TEXT")


def q(sql: str, *args) -> list[sqlite3.Row]:
    return conn().execute(sql, args).fetchall()


def one(sql: str, *args) -> sqlite3.Row | None:
    return conn().execute(sql, args).fetchone()


def run(sql: str, *args) -> sqlite3.Cursor:
    return conn().execute(sql, args)


@contextmanager
def tx():
    c = conn()
    c.execute("BEGIN IMMEDIATE")
    try:
        yield c
        c.execute("COMMIT")
    except BaseException:
        c.execute("ROLLBACK")
        raise


def audit(actor_id: str | None, action: str, target: str | None = None) -> None:
    run("INSERT INTO audit(actor_id, action, target, at) VALUES(?,?,?,?)", actor_id, action, target, now())


def jdump(value) -> str:
    return json.dumps(value, ensure_ascii=False)


def jload(value, default=None):
    return json.loads(value) if value else default
