"""Database storage supporting Supabase PostgreSQL (via DATABASE_URL) and local SQLite fallback."""
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import uuid4

from . import config

try:
    import psycopg2
    import psycopg2.extras
    import psycopg2.pool
except ImportError:  # pragma: no cover - optional when running SQLite-only
    psycopg2 = None  # type: ignore[assignment]

IntegrityError: tuple[type[BaseException], ...] = (
    (sqlite3.IntegrityError, psycopg2.IntegrityError)
    if psycopg2 is not None
    else (sqlite3.IntegrityError,)
)

_local = threading.local()
_pool = None
_pool_lock = threading.Lock()
_pool_url = ""

SQLITE_SCHEMA = """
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
  outcome TEXT, interpretation TEXT, info_request TEXT, reviewed_at TEXT, paused_at TEXT,
  clinician_intervening INTEGER NOT NULL DEFAULT 0, intervening_clinician_id TEXT, intervened_at TEXT,
  created_at TEXT NOT NULL, completed_at TEXT);
CREATE TABLE IF NOT EXISTS assessment_messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT, assessment_id TEXT NOT NULL REFERENCES assessments(id),
  seq INTEGER NOT NULL, speaker TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL,
  question_id TEXT, engine_ref TEXT, reasoning_json TEXT, created_at TEXT NOT NULL);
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
  clinician_intervening INTEGER NOT NULL DEFAULT 0, intervening_clinician_id TEXT, intervened_at TEXT,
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
CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY AUTOINCREMENT, actor_id TEXT, action TEXT NOT NULL, target TEXT, at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS monitoring_batches(
  id TEXT PRIMARY KEY,
  week_key TEXT NOT NULL,
  batch_job_name TEXT,
  state TEXT NOT NULL,
  trigger_type TEXT NOT NULL DEFAULT 'manual',
  clinician_id TEXT,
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
CREATE INDEX IF NOT EXISTS idx_monitoring_batches_week_key ON monitoring_batches(week_key);
CREATE INDEX IF NOT EXISTS idx_monitoring_batches_state_created ON monitoring_batches(state, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_monitoring_evaluations_batch_id ON monitoring_evaluations(batch_id);
CREATE INDEX IF NOT EXISTS idx_monitoring_evaluations_patient_week ON monitoring_evaluations(patient_id, week_key);
CREATE INDEX IF NOT EXISTS idx_monitoring_evaluations_created ON monitoring_evaluations(created_at DESC);
"""

# Kept as alias for any tooling referencing db.SCHEMA
SCHEMA = SQLITE_SCHEMA

POSTGRES_SCHEMA = """
CREATE TABLE IF NOT EXISTS public.users (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('patient','clinician')), age INTEGER, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS public.auth_sessions (
  token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES public.users(id), expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS public.assignments (
  patient_id TEXT PRIMARY KEY REFERENCES public.users(id), clinician_id TEXT NOT NULL REFERENCES public.users(id)
);
CREATE TABLE IF NOT EXISTS public.assessments (
  id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES public.users(id),
  engine_mode TEXT NOT NULL, engine_ref TEXT NOT NULL,
  state TEXT NOT NULL, end_reason TEXT, engine_end_reason TEXT, accepted_replies INTEGER NOT NULL DEFAULT 0,
  current_question_id TEXT, reconnecting INTEGER NOT NULL DEFAULT 0, closing_text TEXT,
  handoff_json TEXT, stopped_early INTEGER NOT NULL DEFAULT 0, last_error TEXT,
  outcome TEXT, interpretation TEXT, info_request TEXT, reviewed_at TEXT, paused_at TEXT,
  clinician_intervening INTEGER NOT NULL DEFAULT 0, intervening_clinician_id TEXT, intervened_at TEXT,
  created_at TEXT NOT NULL, completed_at TEXT
);
CREATE TABLE IF NOT EXISTS public.assessment_messages (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  assessment_id TEXT NOT NULL REFERENCES public.assessments(id),
  seq INTEGER NOT NULL, speaker TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL,
  question_id TEXT, engine_ref TEXT, reasoning_json TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS public.assessment_replies (
  id TEXT PRIMARY KEY, assessment_id TEXT NOT NULL REFERENCES public.assessments(id), question_id TEXT NOT NULL,
  idempotency_key TEXT, kind TEXT NOT NULL, text TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL,
  UNIQUE(assessment_id, question_id)
);
CREATE TABLE IF NOT EXISTS public.plans (
  id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES public.users(id),
  assessment_id TEXT NOT NULL REFERENCES public.assessments(id),
  status TEXT NOT NULL, mode TEXT NOT NULL, raw_text TEXT, error TEXT,
  decision TEXT NOT NULL DEFAULT 'pending', rationale TEXT, decided_by TEXT, decided_at TEXT,
  created_at TEXT NOT NULL, ready_at TEXT
);
CREATE TABLE IF NOT EXISTS public.therapy_state (
  patient_id TEXT PRIMARY KEY REFERENCES public.users(id), state_json TEXT NOT NULL, sessions_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS public.therapy_sessions (
  id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES public.users(id),
  plan_id TEXT NOT NULL REFERENCES public.plans(id),
  number INTEGER NOT NULL, mode TEXT NOT NULL, engine_ref TEXT, state TEXT NOT NULL, reconnecting INTEGER NOT NULL DEFAULT 0,
  agenda_json TEXT, phase TEXT, practice_card TEXT, summary_json TEXT, archive_json TEXT, error TEXT,
  clinician_intervening INTEGER NOT NULL DEFAULT 0, intervening_clinician_id TEXT, intervened_at TEXT,
  created_at TEXT NOT NULL, completed_at TEXT
);
CREATE TABLE IF NOT EXISTS public.therapy_messages (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES public.therapy_sessions(id),
  seq INTEGER NOT NULL, speaker TEXT NOT NULL, text TEXT NOT NULL, turn_id TEXT, meta_json TEXT, created_at TEXT NOT NULL,
  UNIQUE(session_id, turn_id)
);
CREATE TABLE IF NOT EXISTS public.practices (
  id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES public.users(id), session_id TEXT, text TEXT NOT NULL,
  done INTEGER NOT NULL DEFAULT 0, from_session INTEGER, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS public.jobs (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, ref TEXT NOT NULL, status TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0, error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS public.session_feedback (
  session_id TEXT PRIMARY KEY REFERENCES public.therapy_sessions(id),
  patient_id TEXT NOT NULL REFERENCES public.users(id),
  rating INTEGER NOT NULL, note TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS public.checkins (
  id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES public.users(id),
  week INTEGER NOT NULL, answers_json TEXT NOT NULL,
  total INTEGER NOT NULL, level INTEGER NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS public.safety_flags (
  id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES public.users(id),
  source TEXT NOT NULL, detail TEXT,
  created_at TEXT NOT NULL, handled_by TEXT, handled_at TEXT
);
CREATE TABLE IF NOT EXISTS public.journal_entries (
  id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES public.users(id),
  title TEXT NOT NULL, body TEXT NOT NULL, tag TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS public.user_prefs (
  patient_id TEXT PRIMARY KEY REFERENCES public.users(id), prefs_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS public.trusted_contacts (
  patient_id TEXT PRIMARY KEY REFERENCES public.users(id), name TEXT NOT NULL, phone TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS public.progress_reviews (
  id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES public.users(id),
  clinician_id TEXT NOT NULL REFERENCES public.users(id),
  decision TEXT NOT NULL, note TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS public.activity_logs (
  id TEXT PRIMARY KEY, patient_id TEXT NOT NULL REFERENCES public.users(id),
  activity_id TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS public.talk_messages (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  patient_id TEXT NOT NULL REFERENCES public.users(id), speaker TEXT NOT NULL, text TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS public.companion (
  patient_id TEXT PRIMARY KEY REFERENCES public.users(id),
  name TEXT NOT NULL DEFAULT 'Pip',
  last_interaction TEXT,
  last_action TEXT,
  interactions_count INTEGER NOT NULL DEFAULT 0,
  prefs_json TEXT NOT NULL DEFAULT '{}',
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS public.audit (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  actor_id TEXT, action TEXT NOT NULL, target TEXT, at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS public.monitoring_batches (
  id TEXT PRIMARY KEY,
  week_key TEXT NOT NULL,
  batch_job_name TEXT,
  state TEXT NOT NULL,
  trigger_type TEXT NOT NULL DEFAULT 'manual',
  clinician_id TEXT,
  session_count INTEGER NOT NULL DEFAULT 0,
  request_keys_json TEXT,
  error TEXT,
  created_at TEXT NOT NULL,
  completed_at TEXT
);
CREATE TABLE IF NOT EXISTS public.monitoring_evaluations (
  id TEXT PRIMARY KEY,
  batch_id TEXT NOT NULL REFERENCES public.monitoring_batches(id),
  session_id TEXT NOT NULL UNIQUE REFERENCES public.therapy_sessions(id),
  patient_id TEXT NOT NULL REFERENCES public.users(id),
  week_key TEXT NOT NULL,
  modality TEXT NOT NULL,
  adherence_pct DOUBLE PRECISION NOT NULL,
  universal_avg DOUBLE PRECISION NOT NULL,
  scores_json TEXT NOT NULL,
  rationales_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS one_open_assessment
  ON public.assessments(patient_id) WHERE state IN ('awaiting_reply','processing','paused');
CREATE UNIQUE INDEX IF NOT EXISTS one_open_therapy_session
  ON public.therapy_sessions(patient_id) WHERE state IN ('preparing','awaiting_reply','processing');

CREATE INDEX IF NOT EXISTS idx_auth_sessions_user_id ON public.auth_sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_assignments_clinician_id ON public.assignments(clinician_id);
CREATE INDEX IF NOT EXISTS idx_assessments_patient_created ON public.assessments(patient_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_assessment_messages_assessment_seq ON public.assessment_messages(assessment_id, seq);
CREATE INDEX IF NOT EXISTS idx_assessment_replies_assessment_id ON public.assessment_replies(assessment_id);
CREATE INDEX IF NOT EXISTS idx_plans_patient_created ON public.plans(patient_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_plans_assessment_id ON public.plans(assessment_id);
CREATE INDEX IF NOT EXISTS idx_therapy_sessions_patient_number ON public.therapy_sessions(patient_id, number);
CREATE INDEX IF NOT EXISTS idx_therapy_sessions_plan_id ON public.therapy_sessions(plan_id);
CREATE INDEX IF NOT EXISTS idx_therapy_messages_session_seq ON public.therapy_messages(session_id, seq);
CREATE INDEX IF NOT EXISTS idx_practices_patient_created ON public.practices(patient_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_jobs_status_created ON public.jobs(status, created_at);
CREATE INDEX IF NOT EXISTS idx_session_feedback_patient_id ON public.session_feedback(patient_id);
CREATE INDEX IF NOT EXISTS idx_checkins_patient_created ON public.checkins(patient_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_safety_flags_patient_created ON public.safety_flags(patient_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_journal_entries_patient_created ON public.journal_entries(patient_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_progress_reviews_patient_created ON public.progress_reviews(patient_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_progress_reviews_clinician_id ON public.progress_reviews(clinician_id);
CREATE INDEX IF NOT EXISTS idx_activity_logs_patient_created ON public.activity_logs(patient_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_talk_messages_patient_id ON public.talk_messages(patient_id, id);
CREATE INDEX IF NOT EXISTS idx_audit_actor_at ON public.audit(actor_id, at DESC);
CREATE INDEX IF NOT EXISTS idx_monitoring_batches_week_key ON public.monitoring_batches(week_key);
CREATE INDEX IF NOT EXISTS idx_monitoring_batches_state_created ON public.monitoring_batches(state, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_monitoring_evaluations_batch_id ON public.monitoring_evaluations(batch_id);
CREATE INDEX IF NOT EXISTS idx_monitoring_evaluations_patient_week ON public.monitoring_evaluations(patient_id, week_key);
CREATE INDEX IF NOT EXISTS idx_monitoring_evaluations_created ON public.monitoring_evaluations(created_at DESC);

ALTER TABLE public.users ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.auth_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.assignments ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.assessments ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.assessment_messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.assessment_replies ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.plans ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.therapy_state ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.therapy_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.therapy_messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.practices ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.session_feedback ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.checkins ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.safety_flags ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.journal_entries ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.user_prefs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.trusted_contacts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.progress_reviews ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.activity_logs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.talk_messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.companion ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.audit ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.monitoring_batches ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.monitoring_evaluations ENABLE ROW LEVEL SECURITY;
"""


@dataclass
class _Result:
    rowcount: int


def is_postgres() -> bool:
    return config.DB_BACKEND == "postgres"


def backend() -> str:
    return config.DB_BACKEND


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def new_id() -> str:
    return uuid4().hex


def _normalize_database_url(raw_url: str) -> str:
    url = raw_url.strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host and host not in ("localhost", "127.0.0.1", "::1"):
        query_items = dict(parse_qsl(parts.query, keep_blank_values=True))
        query_items.setdefault("sslmode", "require")
        url = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query_items), parts.fragment))
    return url


def _translate_sql(sql: str) -> str:
    """Convert SQLite '?' placeholders to psycopg2 '%s' while escaping literal '%' outside/inside quotes."""
    out: list[str] = []
    in_single_quote = False
    index = 0
    length = len(sql)
    while index < length:
        char = sql[index]
        if char == "'":
            out.append("'")
            if in_single_quote and index + 1 < length and sql[index + 1] == "'":
                out.append("'")
                index += 2
                continue
            in_single_quote = not in_single_quote
        elif char == "%":
            out.append("%%")
        elif char == "?" and not in_single_quote:
            out.append("%s")
        else:
            out.append(char)
        index += 1
    return "".join(out)


def _get_pool():
    global _pool, _pool_url
    if psycopg2 is None:
        raise RuntimeError("psycopg2 is required when DATABASE_URL points to PostgreSQL.")
    dsn = _normalize_database_url(config.DATABASE_URL)
    with _pool_lock:
        if _pool is None or _pool_url != dsn:
            if _pool is not None:
                _pool.closeall()
            _pool = psycopg2.pool.ThreadedConnectionPool(
                minconn=3,
                maxconn=10,
                dsn=dsn,
                connect_timeout=10,
                keepalives=1,
                keepalives_idle=30,
                keepalives_interval=10,
                keepalives_count=5,
            )
            _pool_url = dsn
        return _pool


def close_pool() -> None:
    global _pool, _pool_url
    with _pool_lock:
        if _pool is not None:
            _pool.closeall()
            _pool = None
            _pool_url = ""


def _sqlite_conn() -> sqlite3.Connection:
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


def conn():
    """Return active SQLite connection (legacy callers). For Postgres, returns current tx connection if inside tx()."""
    if is_postgres():
        tx_conn = getattr(_local, "tx_conn", None)
        if tx_conn is not None:
            return tx_conn
        raise RuntimeError("Direct db.conn() outside tx() is only supported for SQLite.")
    return _sqlite_conn()


def init() -> None:
    if is_postgres():
        pool = _get_pool()
        pg_conn = pool.getconn()
        try:
            pg_conn.autocommit = True
            with pg_conn.cursor() as cur:
                cur.execute(POSTGRES_SCHEMA)
                cur.execute("ALTER TABLE public.assessments ADD COLUMN IF NOT EXISTS paused_at TEXT")
                cur.execute("ALTER TABLE public.assessments ADD COLUMN IF NOT EXISTS clinician_intervening INTEGER NOT NULL DEFAULT 0")
                cur.execute("ALTER TABLE public.assessments ADD COLUMN IF NOT EXISTS intervening_clinician_id TEXT")
                cur.execute("ALTER TABLE public.assessments ADD COLUMN IF NOT EXISTS intervened_at TEXT")
                cur.execute("ALTER TABLE public.assessment_messages ADD COLUMN IF NOT EXISTS reasoning_json TEXT")
                cur.execute("ALTER TABLE public.therapy_sessions ADD COLUMN IF NOT EXISTS clinician_intervening INTEGER NOT NULL DEFAULT 0")
                cur.execute("ALTER TABLE public.therapy_sessions ADD COLUMN IF NOT EXISTS intervening_clinician_id TEXT")
                cur.execute("ALTER TABLE public.therapy_sessions ADD COLUMN IF NOT EXISTS intervened_at TEXT")
                cur.execute("ALTER TABLE public.companion ADD COLUMN IF NOT EXISTS prefs_json TEXT NOT NULL DEFAULT '{}'")
                cur.execute("ALTER TABLE public.monitoring_batches ADD COLUMN IF NOT EXISTS trigger_type TEXT NOT NULL DEFAULT 'manual'")
                cur.execute("ALTER TABLE public.monitoring_batches ADD COLUMN IF NOT EXISTS clinician_id TEXT")
        finally:
            pool.putconn(pg_conn)
        return

    c = _sqlite_conn()
    c.executescript(SQLITE_SCHEMA)
    cols = {r["name"] for r in c.execute("PRAGMA table_info(assessments)")}
    if "paused_at" not in cols:
        c.execute("ALTER TABLE assessments ADD COLUMN paused_at TEXT")
    if "clinician_intervening" not in cols:
        c.execute("ALTER TABLE assessments ADD COLUMN clinician_intervening INTEGER NOT NULL DEFAULT 0")
    if "intervening_clinician_id" not in cols:
        c.execute("ALTER TABLE assessments ADD COLUMN intervening_clinician_id TEXT")
    if "intervened_at" not in cols:
        c.execute("ALTER TABLE assessments ADD COLUMN intervened_at TEXT")
    mcols = {r["name"] for r in c.execute("PRAGMA table_info(assessment_messages)")}
    if "reasoning_json" not in mcols:
        c.execute("ALTER TABLE assessment_messages ADD COLUMN reasoning_json TEXT")
    tcols = {r["name"] for r in c.execute("PRAGMA table_info(therapy_sessions)")}
    if "clinician_intervening" not in tcols:
        c.execute("ALTER TABLE therapy_sessions ADD COLUMN clinician_intervening INTEGER NOT NULL DEFAULT 0")
    if "intervening_clinician_id" not in tcols:
        c.execute("ALTER TABLE therapy_sessions ADD COLUMN intervening_clinician_id TEXT")
    if "intervened_at" not in tcols:
        c.execute("ALTER TABLE therapy_sessions ADD COLUMN intervened_at TEXT")
    ccols = {r["name"] for r in c.execute("PRAGMA table_info(companion)")}
    if "prefs_json" not in ccols:
        c.execute("ALTER TABLE companion ADD COLUMN prefs_json TEXT NOT NULL DEFAULT '{}'")
    mbcols = {r["name"] for r in c.execute("PRAGMA table_info(monitoring_batches)")}
    if "trigger_type" not in mbcols:
        c.execute("ALTER TABLE monitoring_batches ADD COLUMN trigger_type TEXT NOT NULL DEFAULT 'manual'")
    if "clinician_id" not in mbcols:
        c.execute("ALTER TABLE monitoring_batches ADD COLUMN clinician_id TEXT")


def _pg_exec(sql: str, args: tuple, fetch: str):
    translated = _translate_sql(sql)
    tx_conn = getattr(_local, "tx_conn", None)
    if tx_conn is not None:
        with tx_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute(translated, args)
            if fetch == "all":
                return cur.fetchall()
            if fetch == "one":
                return cur.fetchone()
            return _Result(rowcount=cur.rowcount)

    pool = _get_pool()
    for attempt in range(2):
        pg_conn = pool.getconn()
        discard = False
        try:
            pg_conn.autocommit = True
            with pg_conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
                cur.execute(translated, args)
                if fetch == "all":
                    return cur.fetchall()
                if fetch == "one":
                    return cur.fetchone()
                return _Result(rowcount=cur.rowcount)
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            discard = True
            if attempt == 1:
                raise
        finally:
            pool.putconn(pg_conn, close=discard or bool(pg_conn.closed))


def q(sql: str, *args):
    if is_postgres():
        return _pg_exec(sql, args, "all")
    return _sqlite_conn().execute(sql, args).fetchall()


def one(sql: str, *args):
    if is_postgres():
        return _pg_exec(sql, args, "one")
    return _sqlite_conn().execute(sql, args).fetchone()


def run(sql: str, *args):
    if is_postgres():
        return _pg_exec(sql, args, "none")
    return _sqlite_conn().execute(sql, args)


@contextmanager
def tx():
    if is_postgres():
        pool = _get_pool()
        existing = getattr(_local, "tx_conn", None)
        if existing is not None:
            _local.tx_depth = getattr(_local, "tx_depth", 1) + 1
            try:
                yield existing
            finally:
                _local.tx_depth -= 1
            return

        pg_conn = pool.getconn()
        discard = False
        try:
            pg_conn.autocommit = False
            _local.tx_conn = pg_conn
            _local.tx_depth = 1
            yield pg_conn
            pg_conn.commit()
        except BaseException:
            if not pg_conn.closed:
                try:
                    pg_conn.rollback()
                except psycopg2.Error:
                    discard = True
            else:
                discard = True
            raise
        finally:
            _local.tx_conn = None
            _local.tx_depth = 0
            if not discard and not pg_conn.closed:
                try:
                    pg_conn.autocommit = True
                except psycopg2.Error:
                    discard = True
            pool.putconn(pg_conn, close=discard or bool(pg_conn.closed))
        return

    c = _sqlite_conn()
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
    return json_dumps(value)


def json_dumps(value) -> str:
    import json
    return json.dumps(value, ensure_ascii=False)


def jload(value, default=None):
    import json
    return json.loads(value) if value else default
