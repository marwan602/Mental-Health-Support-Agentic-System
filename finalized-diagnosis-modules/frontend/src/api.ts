// Typed client for the hawen API (see docs/API_CONTRACT.md).
export type Role = 'patient' | 'clinician'
export interface User { id: string; name: string; email: string; role: Role; age: number }

export class ApiError extends Error {
  status: number
  code: string
  extra: any
  constructor(status: number, code: string, message: string, extra?: any) {
    super(message)
    this.status = status
    this.code = code
    this.extra = extra
  }
}

let unauthorizedHandler: (() => void) | null = null
export function setUnauthorizedHandler(fn: (() => void) | null) { unauthorizedHandler = fn }

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = {}
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (method !== 'GET') headers['X-Requested-With'] = 'hawen'
  let res: Response
  try {
    res = await fetch('/api' + path, {
      method, headers, credentials: 'include',
      body: body !== undefined ? JSON.stringify(body) : undefined,
    })
  } catch {
    throw new ApiError(0, 'NETWORK', 'We could not reach the server. Check your connection.')
  }
  if (res.status === 204) return undefined as T
  let data: any = null
  try { data = await res.json() } catch { /* empty */ }
  if (!res.ok) {
    const e = data?.error ?? {}
    if (res.status === 401 && e.code !== 'BAD_CREDENTIALS' && !path.startsWith('/auth/login') && !path.startsWith('/auth/signup')) unauthorizedHandler?.()
    throw new ApiError(res.status, e.code ?? 'ERROR', e.message ?? 'Something went wrong.', data)
  }
  return data as T
}
const get = <T>(p: string) => request<T>('GET', p)
const post = <T>(p: string, b?: unknown) => request<T>('POST', p, b ?? {})

/* ---- types ---- */
export interface TrustedContact { name: string; phone: string; note: string }
export interface Crisis { trusted_contact?: TrustedContact | null; country: string; emergency: { label: string; number: string }; hotline: { label: string; number: string } }

export type HomeStage = 'assessment_not_started' | 'assessment_in_progress' | 'assessment_done_no_plan' | 'plan_generating' | 'plan_ready' | 'plan_approved' | 'plan_returned'
export interface Practice { id: string; text: string; done: boolean; from_session: number }
export interface NextSession { number: number; focus: string; can_start: boolean; reason_blocked: string | null }
export interface Home {
  stage: HomeStage
  assessment: { id: string; state: string; accepted_replies: number } | null
  plan: { status: PlanStatus } | null
  next_session: NextSession | null
  active_session_id: string | null
  practices: Practice[]
  recent_activities: { id: string; title: string; at: string }[]
}

export interface AssessmentResult { title: string; summary: string; provisional: boolean; not_diagnosis_notice: string; plan_available: boolean; stopped_early: boolean }
export interface AssessmentView {
  assessment_id: string
  state: 'awaiting_reply' | 'processing' | 'paused' | 'complete' | 'failed'
  question: { question_id: string; seq: number; text: string } | null
  messages: { speaker: 'interviewer' | 'patient'; text: string; question_id?: string }[]
  accepted_replies: number
  end_reason: string | null
  reconnecting: boolean
  replay_action?: 'retry' | 'home' | null
  closing_text: string | null
  result: AssessmentResult | null
}

export type PlanStatus = 'none' | 'generating' | 'ready' | 'approved' | 'returned' | 'failed'
export interface PlanBody {
  goal: string; problem: string
  objectives: { n: number; title: string; interventions: string[] }[]
  weeks: { week: number; session: number; focus: string; summary: string; homework: string }[]
  monitoring: string; safety: string; gaps: string; references: string
  diagnosis?: unknown
}
export interface PlanView {
  status: PlanStatus
  gate: { allowed: boolean; reasons: string[] }
  plan: PlanBody | null
  decision: { state: 'pending' | 'approved' | 'returned'; rationale: string | null }
}

export interface TherapyView {
  session_id: string; number: number
  state: 'preparing' | 'awaiting_reply' | 'processing' | 'complete' | 'failed'
  reconnecting: boolean
  agenda: { goal: string; objectives: { phase: string; title: string }[] } | null
  phase: 'check_in' | 'agenda' | 'practice' | 'wrap_up' | null
  messages: { speaker: 'therapist' | 'patient'; text: string }[]
  practice_card: { title: string } | null
  safety_triggered?: boolean
  feedback?: { rating: number; note: string } | null
  summary: { focus: string; homework: string[]; next_topics: string[]; delivered: string[] } | null
}
export interface TherapyHub {
  sessions: { session_id: string; number: number; state: string; focus: string; completed_at: string | null }[]
  next_session: NextSession | null
  active_session_id: string | null
}

export interface QueueItem { patient_id: string; name: string; kind: 'assessment' | 'plan' | 'session'; label: string; due: string; status: string; id?: string; assessment_id?: string; session_id?: string }
export interface SafetyFlagRow { id: string; patient_id: string; name: string; source: string; at: string }
export interface Queue { due: number; done: number; items: QueueItem[]; recent: { text: string; at: string }[]; safety_flags?: SafetyFlagRow[] }
export interface PatientRow { patient_id: string; name: string; status_line: string; kind: string }
export interface CaseSection { key: 'assessment' | 'plan' | 'sessions'; title: string; status: string; open: boolean; id?: string; assessment_id?: string; items?: { id?: string; session_id?: string; number?: number; title?: string }[] }
export interface PatientCase { patient: { id: string; name: string; age: number }; case_status: string; sections: CaseSection[] }
export interface AssessmentReview {
  patient: { id?: string; name: string; age?: number } | string
  category: string; ended_because: string; provisional: boolean; label_display: string
  alternatives: { label: string; reason: string }[]
  limits: unknown[]
  evidence: { finding_id: string; topic: string; status: string; quote: string; message_id: string }[]
  planning_context: { field: string; status: string; statements: string[] }[]
  open_questions: { question: string; why_it_matters: string }[]
  next_step_preference: string | null
  transcript: { message_id: string; speaker: string; text: string }[]
  outcome: { state: string; interpretation: string | null }
}
export interface PlanReview { status: PlanStatus; plan: PlanBody | null; raw_text: string; decision: PlanView['decision'] }
export interface SessionReview {
  number: number; goal: string; agenda: unknown[]; delivered: unknown[]
  updates: { thoughts: unknown[]; homework: unknown[]; coping: unknown[]; risk_note: string | null }
  transcript: { speaker: string; text: string }[]
  feedback: unknown
}

export interface Core10 { instrument: string; window: string; scale: string[]; items: { n: number; text: string }[]; note: string }
export interface Milestone { key: string; title: string; status: 'done' | 'now' | 'next'; date?: string | null; weeks?: string | null; start?: number; end?: number; focus?: string; practices_done?: number; practices_total?: number }
export interface Progress {
  weeks_total: number; current_week: number
  points: { week: number; level: number }[]
  milestones: Milestone[]
  chips: { week_of: string; practices_done: number; trend: string | null }
  has_plan: boolean; has_checkin: boolean
  feedback: { session_number: number; rating: number; note: string; at: string }[]
  checkins_saved: number
}
export interface ActivityCategory { key: string; title: string; blurb: string; color: 'mint' | 'sand' | 'lilac' | 'peach' | 'pink' | 'aqua'; count: number }
export interface ActivityDetail {
  key: string; title: string; blurb: string; color: ActivityCategory['color']
  learn: { id: string; title: string; text: string; minutes: number }[]
  practices: { id: string; title: string; minutes: number; steps: string[]; done_before: boolean }[]
}
export interface JournalEntry { id: string; title: string; body: string; tag: string | null; at: string }
export interface TalkView { messages: { speaker: 'guide' | 'patient'; text: string }[]; scripted?: boolean; note: string; safety?: boolean }
export interface Prefs {
  session_pace: 'gentle' | 'balanced' | 'steady'; appearance: 'light' | 'dark'; country?: string
  notifications: { daily_checkin: boolean; activity_reminders: boolean; session_reminders: boolean }
  quiet_hours: { start: string; end: string }
}
export interface ProfileView { user: User; prefs: Prefs | null; trusted_contact: TrustedContact | null }
export interface ProgressReview {
  patient: { id?: string; name: string; age?: number } | string
  weeks_total: number
  checkins: { week: number; total: number; item6: number; at: string }[]
  scale: { min: number; max: number; note: string }
  feedback: { session_number: number; rating: number; note: string; at: string }[]
  engagement: { week: number; assigned: number; done: number }[]
  activities_completed: number
  safety_flags: { id: string; source: string; detail: string; at: string; handled: boolean }[]
  decisions: { decision: string; note: string; created_at: string }[]
  next_step: string
}

/* ---- endpoints ---- */
export const api = {
  signup: (b: { name: string; email: string; password: string; age: number }) => post<{ user: User }>('/auth/signup', b),
  login: (b: { email: string; password: string }) => post<{ user: User }>('/auth/login', b),
  logout: () => post<void>('/auth/logout'),
  me: () => get<{ user: User }>('/me'),
  crisis: () => get<Crisis>('/crisis'),
  home: () => get<Home>('/home'),
  togglePractice: (id: string) => post<{ id: string; done: boolean }>(`/practices/${id}/toggle`),

  startAssessment: () => post<AssessmentView>('/assessments'),
  currentAssessment: () => get<AssessmentView>('/assessments/current'),
  assessment: (id: string) => get<AssessmentView>(`/assessments/${id}`),
  replyAssessment: (id: string, b: { question_id: string; text: string; idempotency_key: string }) => post<AssessmentView>(`/assessments/${id}/replies`, b),
  retryAssessment: (id: string) => post<AssessmentView>(`/assessments/${id}/retry`),
  resumeAssessment: (id: string) => post<AssessmentView>(`/assessments/${id}/resume`),
  endAssessment: (id: string) => post<AssessmentView>(`/assessments/${id}/end`),

  plan: () => get<PlanView>('/plan'),
  generatePlan: () => post<{ status: string }>('/plan/generate'),

  therapyHub: () => get<TherapyHub>('/therapy'),
  startSession: () => post<TherapyView>('/therapy/sessions'),
  session: (id: string) => get<TherapyView>(`/therapy/sessions/${id}`),
  replySession: (id: string, b: { text: string; turn_id: string }) => post<TherapyView>(`/therapy/sessions/${id}/replies`, b),
  endSession: (id: string) => post<TherapyView>(`/therapy/sessions/${id}/end`),

  queue: () => get<Queue>('/review/queue'),
  patients: (filter: 'all' | 'assessment' | 'plan' = 'all') => get<{ patients: PatientRow[] }>(`/review/patients?filter=${filter}`),
  patientCase: (pid: string) => get<PatientCase>(`/review/patients/${pid}`),
  assessmentReview: (id: string) => get<AssessmentReview>(`/review/assessments/${id}`),
  saveOutcome: (id: string, b: { outcome: 'agree' | 'amend' | 'insufficient_evidence'; interpretation: string }) => post<unknown>(`/review/assessments/${id}/outcome`, b),
  requestInfo: (id: string, note: string) => post<unknown>(`/review/assessments/${id}/request-info`, { note }),
  planReview: (pid: string) => get<PlanReview>(`/review/patients/${pid}/plan`),
  planDecision: (pid: string, b: { decision: 'approve' | 'return'; rationale: string }) => post<unknown>(`/review/patients/${pid}/plan/decision`, b),
  sessionReview: (id: string) => get<SessionReview>(`/review/sessions/${id}`),

  // P1 patient
  sendFeedback: (id: string, b: { rating: number; note?: string }) => post<{ saved: boolean; safety: boolean }>(`/therapy/sessions/${id}/feedback`, b),
  core10: () => get<Core10>('/checkins/core10'),
  submitCheckin: (answers: number[]) => post<{ saved: boolean; week: number; safety: boolean }>('/checkins', { answers }),
  progress: () => get<Progress>('/progress'),
  activities: () => get<{ categories: ActivityCategory[] }>('/activities'),
  activity: (key: string) => get<ActivityDetail>(`/activities/${key}`),
  completeActivity: (id: string) => post<{ ok: boolean; count: number }>(`/activities/${id}/complete`),
  journal: () => get<{ entries: JournalEntry[] }>('/journal'),
  addJournal: (b: { title?: string; body: string; tag?: string }) => post<{ id: string; safety: boolean }>('/journal', b),
  deleteJournal: (id: string) => request<{ ok: boolean }>('DELETE', `/journal/${id}`),
  talk: () => get<TalkView>('/talk'),
  sendTalk: (text: string) => post<TalkView>('/talk', { text }),
  profile: () => get<ProfileView>('/profile'),
  patchProfile: (b: { name?: string; prefs?: Partial<Omit<Prefs, 'notifications' | 'quiet_hours'>> & { notifications?: Partial<Prefs['notifications']>; quiet_hours?: Partial<Prefs['quiet_hours']> } }) => request<ProfileView>('PATCH', '/profile', b),
  saveContact: (b: TrustedContact) => request<{ trusted_contact: TrustedContact }>('PUT', '/trusted-contact', b),
  removeContact: () => request<unknown>('DELETE', '/trusted-contact'),
  exportData: () => post<unknown>('/me/export'),
  deleteAccount: (password: string) => post<{ deleted: boolean }>('/me/delete', { password }),

  // P1 clinician
  progressReview: (pid: string) => get<ProgressReview>(`/review/patients/${pid}/progress`),
  progressDecision: (pid: string, b: { decision: 'approve' | 'escalate'; note: string }) => post<{ decision: string }>(`/review/patients/${pid}/progress/decision`, b),
  safetyHandled: (id: string) => post<{ handled: boolean }>(`/review/safety/${id}/handled`),
}

export function newId(): string {
  return (globalThis.crypto && 'randomUUID' in globalThis.crypto) ? crypto.randomUUID() : 'k' + Math.random().toString(36).slice(2) + Date.now().toString(36)
}
