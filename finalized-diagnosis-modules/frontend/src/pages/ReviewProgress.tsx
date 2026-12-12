import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api, ProgressReview } from '../api'
import { Card, Chip, friendlyError, PageError, PageLoading } from '../components/ui'
import { Shell } from '../components/Shell'
import { useLoad } from '../hooks'
import { when } from '../util'

export const SOURCE_WORDS: Record<string, string> = {
  assessment: 'assessment', therapy: 'therapy session', core10_item6: 'weekly check-in', journal: 'journal', feedback: 'session feedback', talk: 'talk space',
}
export const sourceWord = (s: string) => SOURCE_WORDS[s] ?? s.replace(/_/g, ' ')
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)
const helpful = (n: number) => (n >= 4 ? 'Helpful' : n === 3 ? 'Neutral' : 'Not very helpful')

function CoreChart({ d }: { d: ProgressReview }) {
  const W = 360, H = 240, pl = 40, pr = 20, pt = 20, pb = 36
  const max = d.scale?.max ?? 40
  const weeks = d.checkins
  const x = (i: number) => weeks.length <= 1 ? (pl + W - pr) / 2 : pl + (i / (weeks.length - 1)) * (W - pl - pr)
  const y = (v: number) => H - pb - (v / max) * (H - pt - pb)
  const path = weeks.map((c, i) => `${i ? 'L' : 'M'}${x(i)},${y(c.total)}`).join(' ')
  return (
    <svg viewBox={`0 0 ${W} ${H}`} style={{ width: '100%', height: 'auto' }} role="img" aria-label={`CORE-10 totals by week: ${weeks.map(c => `week ${c.week} ${c.total}`).join(', ')}`}>
      {[0, 10, 20, 30, 40].map(v => (
        <g key={v}><line x1={pl} x2={W - pr} y1={y(v)} y2={y(v)} stroke="var(--line)" /><text x={pl - 8} y={y(v) + 4} textAnchor="end" className="gtext">{v}</text></g>
      ))}
      {weeks.length > 1 && <path d={`${path} L${x(weeks.length - 1)},${y(0)} L${x(0)},${y(0)} Z`} fill="var(--card)" opacity=".7" />}
      {weeks.length > 1 && <path d={path} fill="none" stroke="var(--green)" strokeWidth="3" strokeLinejoin="round" />}
      {weeks.map((c, i) => (
        <g key={c.week}>
          <circle cx={x(i)} cy={y(c.total)} r={c.item6 > 0 ? 6 : 4.5} fill={c.item6 > 0 ? 'var(--warn)' : 'var(--green)'} stroke="var(--surface)" strokeWidth="2" />
          <text x={x(i)} y={y(c.total) - 12} textAnchor="middle" className="gtext" style={{ fill: c.item6 > 0 ? 'var(--warn)' : 'var(--green-ink)', fontWeight: 700, fontSize: 13 }}>{c.total}</text>
          <text x={x(i)} y={H - 12} textAnchor="middle" className="gtext">W{c.week}</text>
        </g>
      ))}
    </svg>
  )
}

export function ReviewProgress() {
  const { pid = '' } = useParams()
  const { data, error, loading, reload } = useLoad<ProgressReview>(() => api.progressReview(pid), [pid])
  const [sheet, setSheet] = useState(false)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [ok, setOk] = useState('')

  async function decide(decision: 'approve' | 'escalate') {
    if (decision === 'escalate' && !note.trim()) { setErr('Please add a note for the escalation.'); return }
    setBusy(true); setErr(''); setOk('')
    try {
      await api.progressDecision(pid, { decision, note: note.trim() })
      setSheet(false); setNote(''); setOk(decision === 'approve' ? 'Progress approved.' : 'Patient escalated.')
      await reload()
    } catch (e) { setErr(friendlyError(e)) } finally { setBusy(false) }
  }
  async function handled(id: string) {
    try { await api.safetyHandled(id); await reload() } catch (e) { setErr(friendlyError(e)) }
  }
  const name = data ? (typeof data.patient === 'string' ? data.patient : data.patient.name) : ''
  const latest = data?.feedback[0]
  const maxAssigned = Math.max(1, ...(data?.engagement.map(e => Math.max(e.assigned, e.done)) ?? [1]))
  const flagged = data?.checkins.some(c => c.item6 > 0)

  return (
    <Shell back={`/review/patients/${pid}`}>
      {loading && !data && <PageLoading />}
      {error && !data && <PageError error={error} reload={reload} />}
      {data && (
        <>
          <h1>Progress & feedback</h1>
          <p className="muted" style={{ marginTop: -8 }}>{name} · Recent review</p>
          {ok && <p role="status" className="chip" style={{ alignSelf: 'flex-start' }}>{ok}</p>}

          {data.safety_flags.some(f => !f.handled) || data.safety_flags.length > 0 ? (
            <Card className="rose stack" style={{ gap: 8 }}>
              <h2 style={{ fontSize: 20 }}>Safety flags</h2>
              {data.safety_flags.map(f => (
                <div key={f.id} className="row between" style={{ alignItems: 'flex-start' }}>
                  <div><h3>{cap(sourceWord(f.source))}</h3><span className="tiny muted">{when(f.at)}{f.detail ? ` · ${f.detail}` : ''}</span></div>
                  {f.handled ? <Chip kind="out">Handled</Chip> : <button className="btn outline sm" onClick={() => handled(f.id)}>Mark handled</button>}
                </div>
              ))}
            </Card>
          ) : null}

          <div className="review-grid">
            <div className="stack">
              <Card className="stack" style={{ gap: 8 }}>
                <h3 style={{ fontSize: 17 }}>CORE-10</h3>
                <p className="muted small">Weekly totals · {data.scale?.min ?? 0}–{data.scale?.max ?? 40} (clinician view only)</p>
                {data.checkins.length === 0 ? <p className="small muted">No weekly check-ins yet.</p> : <CoreChart d={data} />}
                <p className="small muted">{data.scale?.note || 'Higher scores indicate greater distress.'}</p>
                {flagged && <div className="cwarn" role="note">Item 6 answered above 0 (weeks {data.checkins.filter(c => c.item6 > 0).map(c => c.week).join(', ')}). Marked in colour on the chart.</div>}
              </Card>
              <Card className="stack" style={{ gap: 6 }}>
                <h3 style={{ fontSize: 17 }}>Session feedback</h3>
                {latest ? <>
                  <p className="small">Latest rating · {helpful(latest.rating)} · {latest.rating} of 5 (Session {latest.session_number})</p>
                  {latest.note && <p className="quote">“{latest.note}”</p>}
                  {data.feedback.slice(1).map(f => <p key={f.session_number} className="tiny muted">Session {f.session_number} · {f.rating} of 5{f.note ? ` · “${f.note}”` : ''}</p>)}
                </> : <p className="small muted">No session feedback yet.</p>}
                <span className="tiny muted">Shown separately from clinical measures.</span>
              </Card>
            </div>
            <div className="stack">
              <Card className="stack" style={{ gap: 10 }}>
                <h3 style={{ fontSize: 17 }}>Activity engagement</h3>
                {data.engagement.length === 0 ? <p className="small muted">No activity data yet.</p> : (
                  <div className="row" style={{ alignItems: 'flex-end', justifyContent: 'space-around', height: 140 }} role="img" aria-label={`Activities done of assigned: ${data.engagement.map(e => `week ${e.week}, ${e.done} of ${e.assigned}`).join('; ')}`}>
                    {data.engagement.map(e => (
                      <div key={e.week} className="stack" style={{ alignItems: 'center', gap: 4, flex: 1 }}>
                        <span className="small" style={{ color: 'var(--green-ink)', fontWeight: 600 }}>{e.done}/{e.assigned}</span>
                        <div style={{ width: 28, height: Math.max(10, (e.assigned / maxAssigned) * 80), borderRadius: 14, background: 'var(--track)', position: 'relative', overflow: 'hidden' }}>
                          <div style={{ position: 'absolute', bottom: 0, width: '100%', height: e.assigned ? `${(e.done / e.assigned) * 100}%` : 0, background: 'var(--green)' }} />
                        </div>
                        <span className="tiny muted">W{e.week}</span>
                      </div>
                    ))}
                  </div>
                )}
                <div><b style={{ fontSize: 28, fontWeight: 600 }}>{data.activities_completed}</b><div className="small muted">Activities completed</div></div>
                <span className="tiny muted">Done out of assigned each week · Not symptom change</span>
              </Card>
              <div><h3>Next step</h3><p className="small muted">{data.next_step}</p></div>
              {data.decisions.length > 0 && (
                <Card className="stack" style={{ gap: 6 }}>
                  <h3>Previous decisions</h3>
                  {data.decisions.map((x, i) => <p key={i} className="small"><b>{cap(x.decision)}d</b> · {when(x.created_at)}{x.note ? ` · ${x.note}` : ''}</p>)}
                </Card>
              )}
              {err && !sheet && <p className="err" role="alert">{err}</p>}
              <div className="row">
                <button className="btn outline" onClick={() => { setSheet(true); setErr('') }}>Escalate patient</button>
                <button className="btn primary" disabled={busy} onClick={() => decide('approve')}>Approve Progress</button>
              </div>
              <Link className="linkbtn" to={`/review/patients/${pid}`}>View sessions & transcripts ›</Link>
            </div>
          </div>

          {sheet && (
            <div className="scrim" onClick={() => setSheet(false)}>
              <form className="sheet" role="dialog" aria-modal="true" aria-label="Escalate patient" onClick={e => e.stopPropagation()} onSubmit={e => { e.preventDefault(); decide('escalate') }}>
                <div className="grab" />
                <h2>Escalate this patient</h2>
                <p className="small muted">Add a note for the record. It is required.</p>
                <label className="f">Note<textarea className="in" rows={4} value={note} onChange={e => setNote(e.target.value)} autoFocus /></label>
                {err && <p className="err" role="alert">{err}</p>}
                <button className="btn primary" disabled={busy}>{busy ? 'Saving…' : 'Escalate patient'}</button>
                <button type="button" className="btn text" onClick={() => setSheet(false)}>Cancel</button>
              </form>
            </div>
          )}
        </>
      )}
    </Shell>
  )
}
