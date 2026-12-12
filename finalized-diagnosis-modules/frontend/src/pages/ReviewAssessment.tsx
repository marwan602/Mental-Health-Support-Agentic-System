import { useRef, useState } from 'react'
import { useParams } from 'react-router-dom'
import { api, ApiError, AssessmentReview } from '../api'
import { Card, Chip, Eyebrow, PageError, PageLoading, friendlyError } from '../components/ui'
import { Shell } from '../components/Shell'
import { useLoad } from '../hooks'
import { txt } from '../util'

const OUTCOMES: ['agree' | 'amend' | 'insufficient_evidence', string][] = [['agree', 'Agree'], ['amend', 'Amend'], ['insufficient_evidence', 'Insufficient evidence']]
const ENDED: Record<string, string> = { completed: 'Interview complete', participant_stop: 'Stopped by patient', question_limit: 'Question limit reached', no_more_topics: 'No more topics to cover', no_direction: 'No clear direction', engine_limit: 'Session limit reached' }

export function ReviewAssessment() {
  const { id = '' } = useParams()
  const { data, error, loading, reload } = useLoad<AssessmentReview>(() => api.assessmentReview(id), [id])
  const [outcome, setOutcome] = useState<'agree' | 'amend' | 'insufficient_evidence' | ''>('')
  const [interp, setInterp] = useState('')
  const [note, setNote] = useState('')
  const [askOpen, setAskOpen] = useState(false)
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')
  const [hl, setHl] = useState('')
  const refs = useRef<Record<string, HTMLDivElement | null>>({})

  const saved = data?.outcome?.state && data.outcome.state !== 'pending' && data.outcome.state !== 'none' ? data.outcome : null
  const patientName = typeof data?.patient === 'string' ? data.patient : data?.patient?.name

  function jump(mid: string) {
    setHl(mid)
    refs.current[mid]?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }
  async function record() {
    if (!outcome) { setErr('Choose an outcome first.'); return }
    setErr(''); setMsg('')
    try { await api.saveOutcome(id, { outcome, interpretation: interp }); setMsg('Review recorded. It is stored separately from the AI handoff.') }
    catch (e) { setErr(friendlyError(e)) }
  }
  async function ask() {
    if (!note.trim()) { setErr('Add a short note for the patient’s care team.'); return }
    setErr(''); setMsg('')
    try { await api.requestInfo(id, note.trim()); setMsg('Request sent.'); setAskOpen(false); setNote('') }
    catch (e) { setErr((e as ApiError).message) }
  }

  return (
    <Shell>
      {loading && !data && <PageLoading />}
      {error && !data && <PageError error={error} reload={reload} />}
      {data && (
        <>
          <div className="tiny muted">Patients › {patientName}</div>
          <h1>Assessment review</h1>
          <p className="muted" style={{ marginTop: -8 }}>{patientName} · Diagnostic handoff · {ENDED[data.ended_because] ?? data.ended_because}</p>
          <div className="review-grid">
            <div className="stack">
              <Card className="stack" style={{ gap: 10 }}>
                <span><Chip>AI-generated · Provisional</Chip></span>
                <h2 style={{ fontFamily: 'Inter', fontWeight: 600, fontSize: 19 }}>{data.label_display}</h2>
                {data.alternatives.length > 0 && <div><h3 style={{ marginBottom: 4 }}>Alternatives considered</h3>
                  {data.alternatives.map((a, i) => <p key={i} className="small ink2"><b>{a.label}</b>: {a.reason}</p>)}</div>}
                {(data.limits.length > 0 || data.open_questions.length > 0) && <div><h3 style={{ marginBottom: 4 }}>Limits &amp; open questions</h3>
                  {data.limits.map((l, i) => <p key={'l' + i} className="small ink2">• {txt(l)}</p>)}
                  {data.open_questions.map((o, i) => <p key={'q' + i} className="small ink2">• {o.question}{o.why_it_matters ? <span className="muted"> ({o.why_it_matters})</span> : null}</p>)}</div>}
                {data.next_step_preference && <p className="small muted">Next step: {data.next_step_preference}</p>}
              </Card>
              <Card className="stack" style={{ gap: 12 }}>
                <div className="row between"><h3>Patient-reported evidence</h3><span className="tiny muted">{data.evidence.length} findings</span></div>
                {data.evidence.map(ev => (
                  <div key={ev.finding_id} className="stack" style={{ gap: 6 }}>
                    <div className="row between"><span className="small" style={{ fontWeight: 600 }}>{ev.topic}</span><Chip kind="out">{ev.status}</Chip></div>
                    <div className="quote">“{ev.quote}”</div>
                    <div className="row" style={{ gap: 8, flexWrap: 'wrap' }}><span className="ref">{ev.finding_id}</span><span className="tiny muted">from</span>
                      <button className="ref" onClick={() => jump(ev.message_id)} aria-label={`Show message ${ev.message_id} in transcript`}>{ev.message_id}</button>
                      <button className="linkbtn" style={{ fontSize: 12.5 }} onClick={() => jump(ev.message_id)}>View in transcript →</button></div>
                  </div>
                ))}
                {data.planning_context.length > 0 && <div><h3 style={{ marginBottom: 4 }}>Planning context</h3>
                  {data.planning_context.map((p, i) => <p key={i} className="small ink2"><b>{p.field}</b> · {p.status}{p.statements?.length ? `: ${p.statements.join('; ')}` : ''}</p>)}</div>}
              </Card>
              <h3>Professional review outcome</h3>
              {saved && <p className="small" style={{ color: 'var(--green-ink)' }}>Recorded: {saved.state.replace('_', ' ')}{saved.interpretation ? ` · ${saved.interpretation}` : ''}</p>}
              <div className="row" role="group" aria-label="Outcome" style={{ flexWrap: 'wrap', gap: 8 }}>
                {OUTCOMES.map(([k, l]) => <button key={k} className="chip" aria-pressed={outcome === k} onClick={() => setOutcome(k)}>{l}</button>)}
              </div>
              <label className="f">Professional interpretation
                <textarea className="in" value={interp} onChange={e => setInterp(e.target.value)} placeholder="Add interpretation and rationale" /></label>
              {askOpen && <label className="f">Note for the care team<textarea className="in" value={note} onChange={e => setNote(e.target.value)} placeholder="What more do you need to know?" />
                <button className="btn primary sm" onClick={ask}>Send request</button></label>}
              {err && <p className="err" role="alert">{err}</p>}
              {msg && <p className="small" style={{ color: 'var(--green-ink)' }} role="status">{msg}</p>}
              <div className="row">
                <button className="btn outline" onClick={() => setAskOpen(o => !o)}>Request more info</button>
                <button className="btn primary" onClick={record}>Record review</button>
              </div>
              <p className="tiny muted">Your review is stored separately. The AI handoff and transcript can’t be edited.</p>
            </div>
            <Card className="stack transcript" style={{ gap: 8 }}>
              <h3>Transcript</h3>
              {data.transcript.map(m => (
                <div key={m.message_id} ref={el => { refs.current[m.message_id] = el }} className={`tmsg ${hl === m.message_id ? 'hl' : ''}`} tabIndex={-1}>
                  <div className="tiny muted"><span className="ref">{m.message_id}</span> {m.speaker === 'patient' ? 'Patient' : 'AI guide'}</div>
                  <p className="small">{m.text}</p>
                </div>
              ))}
            </Card>
          </div>
        </>
      )}
    </Shell>
  )
}
