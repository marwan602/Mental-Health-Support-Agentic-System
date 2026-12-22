-- Haven Mental Health Support Agentic System
-- Initial PostgreSQL schema for Supabase (all 23 tables, FK indexes, partial unique indexes, RLS lockdown).
-- Because the FastAPI backend connects directly as the Postgres role over TLS,
-- anon/authenticated Data API roles are revoked and RLS is enabled on every table as defense in depth.

CREATE TABLE IF NOT EXISTS public.users (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  email TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('patient','clinician')),
  age INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS public.auth_sessions (
  token_hash TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES public.users(id),
  expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS public.assignments (
  patient_id TEXT PRIMARY KEY REFERENCES public.users(id),
  clinician_id TEXT NOT NULL REFERENCES public.users(id)
);

CREATE TABLE IF NOT EXISTS public.assessments (
  id TEXT PRIMARY KEY,
  patient_id TEXT NOT NULL REFERENCES public.users(id),
  engine_mode TEXT NOT NULL,
  engine_ref TEXT NOT NULL,
  state TEXT NOT NULL,
  end_reason TEXT,
  engine_end_reason TEXT,
  accepted_replies INTEGER NOT NULL DEFAULT 0,
  current_question_id TEXT,
  reconnecting INTEGER NOT NULL DEFAULT 0,
  closing_text TEXT,
  handoff_json TEXT,
  stopped_early INTEGER NOT NULL DEFAULT 0,
  last_error TEXT,
  outcome TEXT,
  interpretation TEXT,
  info_request TEXT,
  reviewed_at TEXT,
  paused_at TEXT,
  clinician_intervening INTEGER NOT NULL DEFAULT 0,
  intervening_clinician_id TEXT,
  intervened_at TEXT,
  created_at TEXT NOT NULL,
  completed_at TEXT
);

CREATE TABLE IF NOT EXISTS public.assessment_messages (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  assessment_id TEXT NOT NULL REFERENCES public.assessments(id),
  seq INTEGER NOT NULL,
  speaker TEXT NOT NULL,
  kind TEXT NOT NULL,
  text TEXT NOT NULL,
  question_id TEXT,
  engine_ref TEXT,
  reasoning_json TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS public.assessment_replies (
  id TEXT PRIMARY KEY,
  assessment_id TEXT NOT NULL REFERENCES public.assessments(id),
  question_id TEXT NOT NULL,
  idempotency_key TEXT,
  kind TEXT NOT NULL,
  text TEXT NOT NULL,
  status TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(assessment_id, question_id)
);

CREATE TABLE IF NOT EXISTS public.plans (
  id TEXT PRIMARY KEY,
  patient_id TEXT NOT NULL REFERENCES public.users(id),
  assessment_id TEXT NOT NULL REFERENCES public.assessments(id),
  status TEXT NOT NULL,
  mode TEXT NOT NULL,
  raw_text TEXT,
  error TEXT,
  decision TEXT NOT NULL DEFAULT 'pending',
  rationale TEXT,
  decided_by TEXT,
  decided_at TEXT,
  created_at TEXT NOT NULL,
  ready_at TEXT
);

CREATE TABLE IF NOT EXISTS public.therapy_state (
  patient_id TEXT PRIMARY KEY REFERENCES public.users(id),
  state_json TEXT NOT NULL,
  sessions_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS public.therapy_sessions (
  id TEXT PRIMARY KEY,
  patient_id TEXT NOT NULL REFERENCES public.users(id),
  plan_id TEXT NOT NULL REFERENCES public.plans(id),
  number INTEGER NOT NULL,
  mode TEXT NOT NULL,
  engine_ref TEXT,
  state TEXT NOT NULL,
  reconnecting INTEGER NOT NULL DEFAULT 0,
  agenda_json TEXT,
  phase TEXT,
  practice_card TEXT,
  summary_json TEXT,
  archive_json TEXT,
  error TEXT,
  clinician_intervening INTEGER NOT NULL DEFAULT 0,
  intervening_clinician_id TEXT,
  intervened_at TEXT,
  created_at TEXT NOT NULL,
  completed_at TEXT
);

CREATE TABLE IF NOT EXISTS public.therapy_messages (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  session_id TEXT NOT NULL REFERENCES public.therapy_sessions(id),
  seq INTEGER NOT NULL,
  speaker TEXT NOT NULL,
  text TEXT NOT NULL,
  turn_id TEXT,
  meta_json TEXT,
  created_at TEXT NOT NULL,
  UNIQUE(session_id, turn_id)
);

CREATE TABLE IF NOT EXISTS public.practices (
  id TEXT PRIMARY KEY,
  patient_id TEXT NOT NULL REFERENCES public.users(id),
  session_id TEXT,
  text TEXT NOT NULL,
  done INTEGER NOT NULL DEFAULT 0,
  from_session INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS public.jobs (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  ref TEXT NOT NULL,
  status TEXT NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS public.session_feedback (
  session_id TEXT PRIMARY KEY REFERENCES public.therapy_sessions(id),
  patient_id TEXT NOT NULL REFERENCES public.users(id),
  rating INTEGER NOT NULL,
  note TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS public.checkins (
  id TEXT PRIMARY KEY,
  patient_id TEXT NOT NULL REFERENCES public.users(id),
  week INTEGER NOT NULL,
  answers_json TEXT NOT NULL,
  total INTEGER NOT NULL,
  level INTEGER NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS public.safety_flags (
  id TEXT PRIMARY KEY,
  patient_id TEXT NOT NULL REFERENCES public.users(id),
  source TEXT NOT NULL,
  detail TEXT,
  created_at TEXT NOT NULL,
  handled_by TEXT,
  handled_at TEXT
);

CREATE TABLE IF NOT EXISTS public.journal_entries (
  id TEXT PRIMARY KEY,
  patient_id TEXT NOT NULL REFERENCES public.users(id),
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  tag TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS public.user_prefs (
  patient_id TEXT PRIMARY KEY REFERENCES public.users(id),
  prefs_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS public.trusted_contacts (
  patient_id TEXT PRIMARY KEY REFERENCES public.users(id),
  name TEXT NOT NULL,
  phone TEXT,
  note TEXT
);

CREATE TABLE IF NOT EXISTS public.progress_reviews (
  id TEXT PRIMARY KEY,
  patient_id TEXT NOT NULL REFERENCES public.users(id),
  clinician_id TEXT NOT NULL REFERENCES public.users(id),
  decision TEXT NOT NULL,
  note TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS public.activity_logs (
  id TEXT PRIMARY KEY,
  patient_id TEXT NOT NULL REFERENCES public.users(id),
  activity_id TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS public.talk_messages (
  id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  patient_id TEXT NOT NULL REFERENCES public.users(id),
  speaker TEXT NOT NULL,
  text TEXT NOT NULL,
  created_at TEXT NOT NULL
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
  actor_id TEXT,
  action TEXT NOT NULL,
  target TEXT,
  at TEXT NOT NULL
);

-- Partial unique indexes enforcing at most one open assessment or therapy session per patient
CREATE UNIQUE INDEX IF NOT EXISTS one_open_assessment
  ON public.assessments(patient_id) WHERE state IN ('awaiting_reply','processing','paused');

CREATE UNIQUE INDEX IF NOT EXISTS one_open_therapy_session
  ON public.therapy_sessions(patient_id) WHERE state IN ('preparing','awaiting_reply','processing');

-- Foreign key & query performance indexes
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

-- Enable Row Level Security on every exposed table & revoke public Data API privileges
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

REVOKE ALL ON ALL TABLES IN SCHEMA public FROM anon, authenticated;
