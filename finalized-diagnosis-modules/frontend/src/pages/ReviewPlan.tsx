import { useState } from 'react'
import { useParams } from 'react-router-dom'
import { api, PlanReview, SessionReview } from '../api'
import { Card, Chip, Eyebrow, PageError, PageLoading, friendlyError } from '../components/ui'
import { Shell } from '../components/Shell'
import { useLoad } from '../hooks'
import { txt } from '../util'

export function ReviewPlan() {
  const { pid = '' } = useParams()
  const { data, error, loading, reload } = useLoad<PlanReview>(() => api.planReview(pid), [pid])
  const [view, setView] = useState<'summary' | 'full'>('summary')
  const [rationale, setRationale] = useState('')
  const [msg, setMsg] = useState(''); const [err, setErr] = useState(''); const [busy, setBusy] = useState(false)
  const p = data?.plan
  const decided = data && data.decision.state !== 'pending'

  async function decide(decision: 'approve' | 'return') {
    if (!rationale.trim()) { setErr('A rationale is required for this decision.'); return }
    setBusy(true); setErr(''); setMsg('')
    try { await api.planDecision(pid, { decision, rationale: rationale.trim() }); setMsg(decision === 'approve' ? 'Plan approved.' : 'Plan returned for revision.'); reload() }
    catch (e) { setErr(friendlyError(e)) } finally { setBusy(false) }
  }
  return (
    <Shell>
      {loading && !data && <PageLoading />}
      {error && !data && <PageError error={error} reload={reload} />}
      {data && (
        <>
          <h1>Treatment plan review</h1>
          <p className="muted" style={{ marginTop: -8 }}>AI-generated · Provisional{decided ? ` · ${data.decision.state}` : ''}</p>
          {!p && <Card><p className="small muted">The plan isn’t ready yet (status: {data.status}).</p></Card>}
          {p && (
            <>
              <div className="row"><button className="chip" aria-pressed={view === 'summary'} onClick={() => setView('summary')}>AI plan summary</button><button className="chip" aria-pressed={view === 'full'} onClick={() => setView('full')}>Full AI plan</button></div>
              {view === 'summary' ? (
                <div className="review-grid">
                  <div className="stack">
                    <Card className="stack" style={{ gap: 8 }}>
                      <Chip>AI-generated · Provisional</Chip>
                      {p.diagnosis != null && <p className="small"><b>Diagnosis:</b> {txt(p.diagnosis)}</p>}
                      <Eyebrow>Problem</Eyebrow><p className="small ink2">{p.problem}</p>
                      <Eyebrow>Goal</Eyebrow><p className="small ink2">{p.goal}</p>
                    </Card>
                    {p.objectives.map(o => <Card key={o.n}><h3>Objective {o.n}</h3><p className="small ink2">{o.title}</p><div className="row" style={{ flexWrap: 'wrap', gap: 6, marginTop: 8 }}>{o.interventions.map(i => <Chip key={i}>{i}</Chip>)}</div></Card>)}
                    {p.safety && <Card mint><h3>Safety &amp; escalation</h3><p className="small ink2">{p.safety}</p></Card>}
                    <Card className="stack" style={{ gap: 4 }}><h3>Gaps · Monitoring · References</h3>
                      <p className="small ink2">{p.gaps}</p><p className="small ink2">{p.monitoring}</p><p className="tiny muted">{p.references}</p></Card>
                  </div>
                  <Card className="stack"><h3>Timeline · {p.weeks.length} sessions</h3>
                    <div className="tl">{p.weeks.map(w => (
                      <div key={w.week} className="tlrow"><span className="tlnum">{w.week}</span><div><h3>{w.focus}</h3><p className="small ink2">{w.summary}</p>{w.homework && <p className="tiny muted">Homework: {w.homework}</p>}</div></div>
                    ))}</div></Card>
                </div>
              ) : <Card><div className="raw">{data.raw_text}</div></Card>}
            </>
          )}
          {data.status !== 'none' && (
            <Card className="stack" style={{ gap: 10 }}>
              <h3>Decision</h3>
              {decided && data.decision.rationale && <p className="small ink2">Recorded: {data.decision.state}. “{data.decision.rationale}”</p>}
              <label className="f">Decision rationale (required)
                <textarea className="in" value={rationale} onChange={e => setRationale(e.target.value)} placeholder="Why are you approving or returning this plan?" /></label>
              {err && <p className="err" role="alert">{err}</p>}
              {msg && <p className="small" style={{ color: 'var(--green-ink)' }} role="status">{msg}</p>}
              <div className="row"><button className="btn outline" disabled={busy || !p} onClick={() => decide('return')}>Return for revision</button><button className="btn primary" disabled={busy || !p} onClick={() => decide('approve')}>Approve plan</button></div>
            </Card>
          )}
        </>
      )}
    </Shell>
  )
}

export function ReviewSession() {
  const { id = '' } = useParams()
  const { data, error, loading, reload } = useLoad<SessionReview>(() => api.sessionReview(id), [id])
  const [open, setOpen] = useState(false)
  const u = data?.updates
  const List = ({ t, items }: { t: string; items?: unknown[] }) => items && items.length > 0 ? <p className="small"><b>{t}:</b> {items.map(txt).join('; ')}</p> : null
  return (
    <Shell>
      {loading && !data && <PageLoading />}
      {error && !data && <PageError error={error} reload={reload} />}
      {data && (
        <>
          <h1>Session {data.number}</h1>
          {data.feedback ? <p className="muted" style={{ marginTop: -8 }}>Feedback: {txt(data.feedback)}</p> : null}
          <Card mint className="stack" style={{ gap: 4 }}><h3>Session goal</h3><p className="small ink2">{data.goal}</p></Card>
          <Card className="stack" style={{ gap: 6 }}><h3>Agenda</h3>{data.agenda.map((a, i) => <p key={i} className="small ink2">✓ {txt(a)}</p>)}
            {data.delivered.length > 0 && <><h3 style={{ marginTop: 6 }}>Delivered</h3>{data.delivered.map((a, i) => <p key={i} className="small ink2">✓ {txt(a)}</p>)}</>}</Card>
          <Card className="stack" style={{ gap: 6 }}><h3>Updates recorded</h3>
            <List t="Thoughts" items={u?.thoughts} /><List t="Homework" items={u?.homework} /><List t="Coping" items={u?.coping} />
            <p className="small"><b>Safety note:</b> {u?.risk_note || 'none raised'}</p></Card>
          <button className="linkbtn" style={{ alignSelf: 'flex-start' }} onClick={() => setOpen(o => !o)}>{open ? 'Hide transcript' : 'Open full transcript'}</button>
          {open && <Card className="stack" style={{ gap: 8 }}>{data.transcript.map((m, i) => <div key={i}><div className="tiny muted">{m.speaker === 'patient' ? 'Patient' : 'AI guide'}</div><p className="small">{m.text}</p></div>)}</Card>}
        </>
      )}
    </Shell>
  )
}
