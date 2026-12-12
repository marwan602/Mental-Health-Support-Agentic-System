// Plain Node mock of docs/API_CONTRACT.md for developing the frontend without the backend.
// Usage: node mock-server.mjs [port]   (default 8000)  -> then `npm run dev` (Vite proxies /api here).
// Accounts: barry@example.com / hawen123 (patient), harrison@example.com / hawen123 (clinician).
// Scenario switch (dev only): POST /api/_mock/stage {"stage":"first|mid|done|plan|approved|returned"} (or GET ?stage=).
import http from 'node:http'
import { randomUUID } from 'node:crypto'

const PORT = Number(process.argv[2] || process.env.PORT || 8000)
const now = () => Date.now()
const users = [
  { id: 'u1', name: 'Barry Allen', email: 'barry@example.com', password: 'hawen123', role: 'patient', age: 34 },
  { id: 'c1', name: 'Harrison Wells', email: 'harrison@example.com', password: 'hawen123', role: 'clinician', age: 45 },
]
const sessionsByToken = new Map()
const pub = u => ({ id: u.id, name: u.name, email: u.email, role: u.role, age: u.age })

const QUESTIONS = [
  'You mentioned feeling low lately. How has this been affecting your everyday routine?',
  'Have you noticed changes in your sleep or energy over the past two weeks?',
  'When you wake up early, what tends to be on your mind?',
  'How have things been with your appetite, or your interest in things you usually enjoy?',
  'Is there anything else you would like us to understand about how you have been?',
]
const WEEKS = [
  ['Assessment & Psychoeducation', 'Begin daily mood monitoring and a sleep log'],
  ['Psychoeducation & Behavioral Activation', 'A structured activity schedule (2-3 activities)'],
  ['Behavioral Activation & Sleep Hygiene', 'Keep the schedule, try 2-3 sleep habits'],
  ['Behavioral Activation & Cognitive Assessment', 'Start a thought record'],
  ['Cognitive Restructuring', 'Practise one thought record a day'],
  ['Relapse Prevention', 'Write your staying-well plan'],
]
const PLAN = () => ({
  goal: 'Re-engage in a daily work routine and restore sleep patterns within 12 weeks.',
  problem: 'Low mood, tiredness and disrupted sleep are affecting daily routine.',
  objectives: [
    { n: 1, title: 'Think better of yourself and start small daily routines', interventions: ['Cognitive Reframing', 'Behavioral Activation'] },
    { n: 2, title: 'Practice coping skills and prepare for setbacks', interventions: ['Emotional Regulation'] },
  ],
  weeks: WEEKS.map((w, i) => ({ week: i + 1, session: i + 1, focus: w[0], summary: 'We work on this together at your pace.', homework: w[1] })),
  monitoring: 'Reassess every 4 weeks.', safety: 'Ongoing assessment for risk; escalate immediately if it emerges.', gaps: 'No gaps identified.', references: '[G1]-[G3]',
})

// ---- patient state (single demo patient u1; new signups get a fresh empty state) ----
const states = new Map()
function fresh() { return { assessment: null, planAt: null, planStatus: 'none', decision: { state: 'pending', rationale: null }, sessions: [], practices: [], reviewed: false } }
function st(uid) { if (!states.has(uid)) states.set(uid, fresh()); return states.get(uid) }

function newAssessment(replies = 0) {
  const a = { id: 'a-' + randomUUID().slice(0, 8), replies: [], idem: {}, processingUntil: 0, ended: false, complete: false, stoppedEarly: false }
  for (let i = 0; i < replies; i++) a.replies.push({ qi: i, text: ['I have felt low for about three weeks.', 'I wake up early and feel tired most of the day.', 'Mostly work and what I have not done.'][i] || 'I am not sure.' })
  return a
}
function aView(a) {
  const processing = now() < a.processingUntil
  const messages = []
  a.replies.forEach(r => { messages.push({ speaker: 'interviewer', text: QUESTIONS[r.qi], question_id: 'q_' + r.qi }); messages.push({ speaker: 'patient', text: r.text, question_id: 'q_' + r.qi }) })
  const qi = a.replies.length
  const complete = a.complete || (!processing && a.ended) || (!processing && qi >= QUESTIONS.length)
  if (complete) a.complete = true
  const base = { assessment_id: a.id, accepted_replies: a.replies.length, end_reason: complete ? (a.stoppedEarly ? 'participant_stop' : 'completed') : null, reconnecting: processing && now() > a.processingUntil - 1200 && a.slow === true, closing_text: null, result: null }
  if (complete) {
    const early = a.stoppedEarly && a.replies.length < 3
    return { ...base, state: 'complete', question: null, messages, closing_text: 'Thank you for sharing all of that with me.',
      result: early
        ? { title: 'Not enough to go on yet', summary: 'We talked about feeling low. Some details are still unclear, so it is not possible to describe a pattern yet.', provisional: true, not_diagnosis_notice: 'This is not a confirmed clinical diagnosis.', plan_available: false, stopped_early: true }
        : { title: 'Depression-related symptoms', summary: 'Your answers suggest patterns of low mood, tiredness, reduced enjoyment and disrupted sleep.', provisional: true, not_diagnosis_notice: 'This is not a confirmed clinical diagnosis.', plan_available: true, stopped_early: a.stoppedEarly } }
  }
  if (processing) return { ...base, state: 'processing', question: null, messages }
  return { ...base, state: 'awaiting_reply', question: { question_id: 'q_' + qi, seq: qi + 1, text: QUESTIONS[qi] }, messages: messages }
}
function planStatus(s) {
  if (s.planStatus === 'generating' && now() >= s.planAt + 6000) s.planStatus = 'ready'
  return s.planStatus
}
function maybeStartPlan(s) {
  const a = s.assessment
  if (a && a.complete && s.planStatus === 'none' && !(a.stoppedEarly && a.replies.length < 3)) { s.planStatus = 'generating'; s.planAt = now() }
}

function newSession(s, n) {
  const t = { id: 's-' + randomUUID().slice(0, 8), number: n, createdAt: now(), msgs: [], processingUntil: 0, complete: false, phase: 'check_in', turns: 0 }
  return t
}
function sView(t) {
  const preparing = now() < t.createdAt + 5000
  const processing = now() < t.processingUntil
  const agenda = preparing ? null : { goal: 'Identify the automatic thought behind over-committing at work.', objectives: [{ phase: 'CHECK_IN', title: 'Check-in: mood and homework review' }, { phase: 'EXPLAIN_AGENDA', title: 'Agree today’s focus' }, { phase: 'WORK', title: 'Thought record' }, { phase: 'CLOSING', title: 'Homework and close' }] }
  const opening = { speaker: 'therapist', text: 'Welcome back, Barry. How has your week been since we last spoke?' }
  const phases = ['check_in', 'agenda', 'practice', 'wrap_up']
  const phase = phases[Math.min(3, t.turns)]
  const state = t.complete ? 'complete' : preparing ? 'preparing' : processing ? 'processing' : 'awaiting_reply'
  return {
    session_id: t.id, number: t.number, state, reconnecting: false,
    agenda: preparing && now() < t.createdAt + 2500 ? null : agenda ? agenda : { goal: 'Identify the automatic thought behind over-committing at work.', objectives: [] },
    phase: preparing ? null : phase, messages: preparing ? [] : [opening, ...t.msgs],
    practice_card: !preparing && t.turns >= 2 ? { title: 'Thought record' } : null,
    summary: t.complete ? { focus: 'Noticing the moment you agree to more than you can carry, and the thought behind it.', homework: ['Pause for one breath before saying yes at work', 'Write one thought record when you feel stretched'], next_topics: ['How the pause went', 'Talking to your manager about workload'], delivered: ['Check-in', 'Thought record'] } : null,
  }
}

function seed(uid, stage) {
  const s = fresh(); states.set(uid, s)
  if (stage === 'first') return
  s.assessment = newAssessment(stage === 'mid' ? 3 : 5)
  if (stage === 'mid') { s.assessment.ended = false; return }
  s.assessment.complete = true
  if (stage === 'done') return
  s.planStatus = stage === 'plan' ? 'ready' : stage === 'approved' ? 'approved' : stage === 'returned' ? 'returned' : 'generating'
  s.planAt = stage === 'generating' ? now() : now() - 60000
  if (stage === 'approved') s.decision = { state: 'approved', rationale: 'Plan fits the assessment.' }
  if (stage === 'returned') s.decision = { state: 'returned', rationale: 'Please add a sleep objective.' }
  if (stage !== 'generating') s.practices = [{ id: 'p1', text: 'Pause for one breath before saying yes at work', done: true, from_session: 1 }, { id: 'p2', text: 'Write one thought record when you feel stretched', done: false, from_session: 1 }]
}
seed('u1', 'first')

// ---- clinician data ----
const patientsList = [
  { patient_id: 'u1', name: 'Barry Allen', status_line: 'Assessment findings · due today', kind: 'assessment' },
  { patient_id: 'p2', name: 'Nadia Hassan', status_line: 'Additional assessment · stopped by patient', kind: 'assessment' },
  { patient_id: 'p3', name: 'Lina Saad', status_line: 'Treatment plan · decision pending', kind: 'plan' },
  { patient_id: 'p4', name: 'Omar Nabil', status_line: 'Treatment plan · decision pending', kind: 'plan' },
]
const transcript = [
  { message_id: 'm0001', speaker: 'interviewer', text: 'How have you been feeling lately?' },
  { message_id: 'm0002', speaker: 'patient', text: 'I have felt low for about three weeks. Mornings are the worst.' },
  { message_id: 'm0003', speaker: 'interviewer', text: 'How has this affected your routine?' },
  { message_id: 'm0004', speaker: 'patient', text: 'I have been putting things off. Even making breakfast feels like a lot some days.' },
  { message_id: 'm0005', speaker: 'interviewer', text: 'Any changes in sleep or energy?' },
  { message_id: 'm0006', speaker: 'patient', text: 'I wake up early and feel tired most of the day.' },
]
const outcomes = {}

// ---- http helpers ----
const send = (res, code, body, headers = {}) => { res.writeHead(code, { 'Content-Type': 'application/json', ...headers }); res.end(body === undefined ? '' : JSON.stringify(body)) }
const fail = (res, code, c, message) => send(res, code, { error: { code: c, message } })
const body = req => new Promise(r => { let d = ''; req.on('data', c => (d += c)); req.on('end', () => { try { r(d ? JSON.parse(d) : {}) } catch { r({}) } }) })
const cookie = req => (req.headers.cookie || '').split(/;\s*/).map(c => c.split('=')).find(c => c[0] === 'hawen_session')?.[1]

http.createServer(async (req, res) => {
  const url = new URL(req.url, 'http://x')
  const path = url.pathname.replace(/^\/api/, '')
  const method = req.method
  const b = method === 'GET' ? {} : await body(req)
  const log = `${method} ${path}`
  if (method !== 'GET' && !path.startsWith('/_mock') && req.headers['x-requested-with'] !== 'hawen') return fail(res, 403, 'CSRF', 'Missing X-Requested-With header')

  // dev scenario switch
  if (path === '/_mock/stage') { seed('u1', b.stage || url.searchParams.get('stage') || 'first'); return send(res, 200, { ok: true }) }

  if (path === '/crisis') return send(res, 200, { country: 'EG', emergency: { label: 'Ambulance', number: '123' }, hotline: { label: 'Egypt mental-health hotline', number: '16328' } })

  if (path === '/auth/login' && method === 'POST') {
    const u = users.find(x => x.email === String(b.email).toLowerCase() && x.password === b.password)
    if (!u) return fail(res, 401, 'BAD_CREDENTIALS', 'Email or password is incorrect.')
    const tok = randomUUID(); sessionsByToken.set(tok, u.id)
    return send(res, 200, { user: pub(u) }, { 'Set-Cookie': `hawen_session=${tok}; HttpOnly; Path=/; SameSite=Lax` })
  }
  if (path === '/auth/signup' && method === 'POST') {
    if (b.age < 18) return fail(res, 422, 'AGE_NOT_ELIGIBLE', 'You must be 18 or over.')
    if (!b.password || b.password.length < 8 || !/[A-Za-z]/.test(b.password) || !/\d/.test(b.password)) return fail(res, 422, 'WEAK_PASSWORD', 'Password is too weak.')
    if (users.some(x => x.email === String(b.email).toLowerCase())) return fail(res, 409, 'EMAIL_TAKEN', 'That email is already registered.')
    const u = { id: 'u' + (users.length + 10), name: b.name, email: String(b.email).toLowerCase(), password: b.password, role: 'patient', age: b.age }
    users.push(u); const tok = randomUUID(); sessionsByToken.set(tok, u.id)
    return send(res, 201, { user: pub(u) }, { 'Set-Cookie': `hawen_session=${tok}; HttpOnly; Path=/; SameSite=Lax` })
  }
  if (path === '/auth/logout') { sessionsByToken.delete(cookie(req)); return send(res, 204, undefined, { 'Set-Cookie': 'hawen_session=; Path=/; Max-Age=0' }) }

  const uid = sessionsByToken.get(cookie(req))
  const me = users.find(u => u.id === uid)
  if (!me) return fail(res, 401, 'UNAUTHENTICATED', 'Please sign in.')
  if (path === '/me') return send(res, 200, { user: pub(me) })

  if (me.role === 'patient') {
    const s = st(me.id)
    // advance assessment lifecycle
    if (s.assessment) { aView(s.assessment); maybeStartPlan(s) }
    const ps = () => planStatus(s)
    const isPlanOpen = () => ['ready', 'approved'].includes(ps())
    if (path === '/home') {
      const a = s.assessment; const p = ps()
      const av = a ? aView(a) : null
      const stage = !a ? 'assessment_not_started' : av.state !== 'complete' ? 'assessment_in_progress' : p === 'none' ? 'assessment_done_no_plan' : p === 'generating' ? 'plan_generating' : p === 'ready' ? 'plan_ready' : p === 'approved' ? 'plan_approved' : p === 'returned' ? 'plan_returned' : 'assessment_done_no_plan'
      const done = s.sessions.filter(x => x.complete).length
      const active = s.sessions.find(x => !x.complete)
      return send(res, 200, { stage, assessment: a ? { id: a.id, state: av.state, accepted_replies: a.replies.length } : null, plan: { status: p }, next_session: isPlanOpen() || p === 'returned' ? { number: done + 1, focus: WEEKS[done]?.[0] ?? 'Review', can_start: isPlanOpen() && !active, reason_blocked: p === 'returned' ? 'Your clinician is revising your plan.' : null } : null, active_session_id: active?.id ?? null, practices: s.practices, recent_activities: [] })
    }
    let m
    if ((m = path.match(/^\/practices\/(.+)\/toggle$/)) && method === 'POST') { const p = s.practices.find(x => x.id === m[1]); if (!p) return fail(res, 404, 'NOT_FOUND', 'No such practice'); p.done = !p.done; return send(res, 200, { id: p.id, done: p.done }) }

    if (path === '/assessments' && method === 'POST') {
      if (s.assessment?.complete) return fail(res, 409, 'ASSESSMENT_EXISTS', 'Assessment already complete.')
      if (!s.assessment) s.assessment = newAssessment(0)
      return send(res, 201, aView(s.assessment))
    }
    if (path === '/assessments/current') { if (!s.assessment) return fail(res, 404, 'NONE', 'No assessment yet.'); return send(res, 200, aView(s.assessment)) }
    if ((m = path.match(/^\/assessments\/([^/]+)(\/replies|\/end)?$/)) && s.assessment?.id === m[1]) {
      const a = s.assessment
      if (!m[2] && method === 'GET') return send(res, 200, aView(a))
      if (m[2] === '/replies' && method === 'POST') {
        if (/suicide/i.test(b.text || '')) return fail(res, 422, 'OUT_OF_SCOPE_CONTENT', 'This message can’t be handled here.')
        if (!b.text || !b.text.trim()) return fail(res, 422, 'INVALID_INPUT', 'Please write a reply.')
        if (a.idem[b.idempotency_key]) return send(res, 202, aView(a))
        const v = aView(a)
        if (v.state !== 'awaiting_reply') return fail(res, 409, 'REPLY_CONFLICT', 'The guide is still thinking.')
        if (v.question.question_id !== b.question_id) return fail(res, 409, 'QUESTION_MISMATCH', 'That question has moved on.')
        a.idem[b.idempotency_key] = true
        a.replies.push({ qi: a.replies.length, text: b.text })
        a.processingUntil = now() + 2800; a.slow = a.replies.length === 2
        return send(res, 202, { ...aView(a), state: 'processing', question: null })
      }
      if (m[2] === '/end' && method === 'POST') { a.ended = true; a.stoppedEarly = true; a.processingUntil = now() + 1500; return send(res, 202, { ...aView(a), state: 'processing', question: null }) }
    }
    if (path === '/plan' && method === 'GET') {
      const p = ps()
      const has = ['ready', 'approved', 'returned'].includes(p)
      return send(res, 200, { status: p, gate: { allowed: true, reasons: [] }, plan: has ? PLAN() : null, decision: s.decision })
    }
    if (path === '/plan/generate' && method === 'POST') { if (s.planStatus !== 'none') return fail(res, 409, 'PLAN_EXISTS', 'Plan exists'); s.planStatus = 'generating'; s.planAt = now(); return send(res, 202, { status: 'generating' }) }

    if (path === '/therapy') {
      const done = s.sessions.filter(x => x.complete).length
      const active = s.sessions.find(x => !x.complete)
      const p = ps()
      return send(res, 200, { sessions: s.sessions.map(x => ({ session_id: x.id, number: x.number, state: x.complete ? 'complete' : sView(x).state, focus: WEEKS[x.number - 1]?.[0], completed_at: x.complete ? new Date().toISOString() : null })), next_session: { number: done + 1, focus: WEEKS[done]?.[0] ?? 'Review', can_start: ['ready', 'approved'].includes(p) && !active, reason_blocked: p === 'returned' ? 'Your clinician is revising your plan.' : !['ready', 'approved'].includes(p) ? 'Your plan is not ready yet.' : null }, active_session_id: active?.id ?? null })
    }
    if (path === '/therapy/sessions' && method === 'POST') {
      if (!isPlanOpen()) return fail(res, 403, 'PLAN_NOT_READY', 'Plan not ready.')
      if (s.sessions.some(x => !x.complete)) return fail(res, 409, 'SESSION_ACTIVE', 'A session is already active.')
      const t = newSession(s, s.sessions.length + 1); s.sessions.push(t); return send(res, 201, { ...sView(t), state: 'preparing' })
    }
    if ((m = path.match(/^\/therapy\/sessions\/([^/]+)(\/replies|\/end)?$/))) {
      const t = s.sessions.find(x => x.id === m[1]); if (!t) return fail(res, 404, 'NOT_FOUND', 'No such session')
      if (!m[2]) return send(res, 200, sView(t))
      if (m[2] === '/replies') {
        if (t.msgs.some(x => x.turn === b.turn_id)) return send(res, 202, sView(t))
        t.msgs.push({ speaker: 'patient', text: b.text, turn: b.turn_id })
        t.processingUntil = now() + 2200; t.turns++
        const replies = ['That sounds like a lot to carry. What thought came up in that moment?', 'Let us write that thought down and look at the evidence for and against it.', 'Thank you. That took some honesty. Shall we plan one small practice for this week?']
        setTimeout(() => t.msgs.push({ speaker: 'therapist', text: replies[Math.min(t.turns - 1, 2)] }), 2000)
        return send(res, 202, { ...sView(t), state: 'processing' })
      }
      if (m[2] === '/end') {
        t.complete = true
        s.practices.push({ id: 'p' + (s.practices.length + 1), text: 'Pause for one breath before saying yes at work', done: false, from_session: t.number })
        return send(res, 202, sView(t))
      }
    }
    return fail(res, 404, 'NOT_FOUND', 'Unknown endpoint ' + log)
  }

  // clinician
  let m
  if (path === '/review/queue') return send(res, 200, { due: 2, done: 1, items: [
    { patient_id: 'u1', name: 'Barry Allen', kind: 'assessment', label: 'Assessment findings', due: 'today', status: 'Interview complete', assessment_id: 'a-demo' },
    { patient_id: 'p2', name: 'Nadia Hassan', kind: 'assessment', label: 'Additional assessment', due: 'today', status: 'Stopped by patient', assessment_id: 'a-demo' },
    { patient_id: 'p3', name: 'Lina Saad', kind: 'plan', label: 'Treatment plan', due: 'Thu', status: 'Draft · decision pending' }],
    recent: [{ text: 'Lina Saad · Session feedback: marked helpful, 4 of 5', at: new Date().toISOString() }] })
  if (path === '/review/patients') { const f = url.searchParams.get('filter') || 'all'; return send(res, 200, { patients: patientsList.filter(p => f === 'all' || p.kind === f) }) }
  if ((m = path.match(/^\/review\/patients\/([^/]+)$/))) { const p = patientsList.find(x => x.patient_id === m[1]); if (!p) return fail(res, 404, 'NOT_FOUND', 'No such patient')
    return send(res, 200, { patient: { id: p.patient_id, name: p.name, age: 34 }, case_status: p.status_line, sections: [
      { key: 'assessment', title: 'Assessment', status: 'Awaiting review', open: true, id: 'a-demo' },
      { key: 'plan', title: 'Treatment plan', status: 'Draft', open: true },
      { key: 'sessions', title: 'Sessions', status: '1 completed', open: true, items: [{ id: 'sess-demo', number: 1 }] }] }) }
  if ((m = path.match(/^\/review\/assessments\/([^/]+)$/)) && method === 'GET') return send(res, 200, {
    patient: { id: 'u1', name: 'Barry Allen' }, category: 'depression', ended_because: 'completed', provisional: true, label_display: 'Depression-related symptoms',
    alternatives: [{ label: 'Adjustment disorder with depressed mood', reason: 'Stressor timing not yet clear' }], limits: ['Earlier similar periods not discussed'],
    evidence: [{ finding_id: 'f0001', topic: 'Low mood · 3 weeks', status: 'Reported', quote: 'I have felt low for about three weeks. Mornings are the worst.', message_id: 'm0002' },
      { finding_id: 'f0003', topic: 'Daily functioning · routine', status: 'Reported', quote: 'I have been putting things off. Even making breakfast feels like a lot some days.', message_id: 'm0004' },
      { finding_id: 'f0005', topic: 'Sleep · early waking', status: 'Unclear', quote: 'I wake up early and feel tired most of the day.', message_id: 'm0006' }],
    planning_context: [{ field: 'Work', status: 'present', statements: ['Putting things off at work'] }],
    open_questions: [{ question: 'Earlier similar periods', why_it_matters: 'Affects the episode specifier' }, { question: 'Appetite or weight change', why_it_matters: 'Core symptom check' }],
    next_step_preference: 'Wants to discuss', transcript, outcome: outcomes[m[1]] || { state: 'pending', interpretation: null } })
  if ((m = path.match(/^\/review\/assessments\/([^/]+)\/(outcome|request-info)$/)) && method === 'POST') { if (m[2] === 'outcome') outcomes[m[1]] = { state: b.outcome, interpretation: b.interpretation }; return send(res, 200, { ok: true }) }
  if ((m = path.match(/^\/review\/patients\/([^/]+)\/plan$/)) && method === 'GET') { const s = st('u1'); const p = planStatus(s); const plan = PLAN(); plan.diagnosis = 'Major depressive disorder, single episode'
    return send(res, 200, { status: p === 'none' ? 'ready' : p, plan, raw_text: 'PROBLEM 1\nDepressive symptoms with low mood, tiredness and disrupted sleep.\n\nGOAL\n' + plan.goal + '\n\nOBJECTIVES\n1. Think better of yourself [G1]\n2. Practice coping skills [G2]\n\nSAFETY\n' + plan.safety, decision: s.decision }) }
  if ((m = path.match(/^\/review\/patients\/([^/]+)\/plan\/decision$/)) && method === 'POST') {
    if (!b.rationale?.trim()) return fail(res, 422, 'INVALID_INPUT', 'A rationale is required.')
    const s = st('u1'); if (s.planStatus === 'none') s.planStatus = 'ready'
    s.planStatus = b.decision === 'approve' ? 'approved' : 'returned'; s.decision = { state: b.decision === 'approve' ? 'approved' : 'returned', rationale: b.rationale }; return send(res, 200, { ok: true }) }
  if ((m = path.match(/^\/review\/sessions\/([^/]+)$/))) return send(res, 200, { number: 2, goal: 'Identify the automatic thought behind over-committing at work.', agenda: ['Check-in: mood and homework review', 'Agree today’s focus', 'Thought record', 'Homework and close'], delivered: ['Thought record'],
    updates: { thoughts: ['“Saying no makes me look lazy” (identified)'], homework: ['2 assigned'], coping: ['paced breathing'], risk_note: null },
    transcript: [{ speaker: 'therapist', text: 'How has your week been?' }, { speaker: 'patient', text: 'Work was a lot again.' }], feedback: { helpful: '4 of 5' } })
  return fail(res, 404, 'NOT_FOUND', 'Unknown endpoint ' + log)
}).listen(PORT, '127.0.0.1', () => console.log(`hawen mock API on http://127.0.0.1:${PORT}`))
