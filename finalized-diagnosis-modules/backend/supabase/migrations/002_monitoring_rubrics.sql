CREATE TABLE IF NOT EXISTS public.monitoring_batches (
  id TEXT PRIMARY KEY,
  week_key TEXT NOT NULL,
  batch_job_name TEXT,
  state TEXT NOT NULL,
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

CREATE INDEX IF NOT EXISTS idx_monitoring_batches_week_key ON public.monitoring_batches(week_key);
CREATE INDEX IF NOT EXISTS idx_monitoring_batches_state_created ON public.monitoring_batches(state, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_monitoring_evaluations_batch_id ON public.monitoring_evaluations(batch_id);
CREATE INDEX IF NOT EXISTS idx_monitoring_evaluations_patient_week ON public.monitoring_evaluations(patient_id, week_key);
CREATE INDEX IF NOT EXISTS idx_monitoring_evaluations_created ON public.monitoring_evaluations(created_at DESC);

ALTER TABLE public.monitoring_batches ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.monitoring_evaluations ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE public.monitoring_batches, public.monitoring_evaluations FROM anon, authenticated;
