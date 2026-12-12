import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, ApiError, PlanView, TherapyHub } from '../api'
import { Card, Eyebrow, PageError, PageLoading, friendlyError, ButtonLink } from '../components/ui'
import { Shell } from '../components/Shell'
import { useLoad } from '../hooks'

export default function Therapy() {
  const nav = useNavigate()
  const hub = useLoad<TherapyHub>(() => api.therapyHub(), [])
  const plan = useLoad<PlanView | null>(async () => { try { return await api.plan() } catch { return null } }, [])
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const d = hub.data
  const ns = d?.next_session
  const total = plan.data?.plan?.weeks.length
  const returned = plan.data?.status === 'returned'
  const noPlan = plan.data && !plan.data.plan

  async function start() {
    if (d?.active_session_id) { nav(`/therapy/session/${d.active_session_id}`); return }
    setBusy(true); setErr('')
    try { const v = await api.startSession(); nav(`/therapy/session/${v.session_id}`) }
    catch (e) {
      const a = e as ApiError
      if (a.code === 'SESSION_ACTIVE') { const h = await api.therapyHub(); if (h.active_session_id) { nav(`/therapy/session/${h.active_session_id}`); return } }
      setErr(a.code === 'PLAN_NOT_READY' ? 'Your plan isn’t ready yet. We’ll let you know when sessions open.' : friendlyError(e)); setBusy(false)
    }
  }
  const blocked = returned || noPlan || (ns && !ns.can_start && !d?.active_session_id)

  return (
    <Shell>
      <h1>Therapy</h1>
      <p className="muted" style={{ marginTop: -8 }}>A planned session, or a little support in between.</p>
      {hub.loading && !d && <PageLoading />}
      {hub.error && !d && <PageError error={hub.error} reload={hub.reload} />}
      {d && (
        <>
          <Card className="stack" style={{ padding: 20, gap: 8 }}>
            <Eyebrow>Once a week · AI therapist</Eyebrow>
            <h2>Your weekly session</h2>
            <p className="small ink2">Work through your treatment plan with your AI therapist, once a week.</p>
            {ns && <p className="small" style={{ color: 'var(--green-ink)', fontWeight: 600 }}>Session {ns.number}{total ? ` of ${total}` : ''} · {ns.focus}</p>}
            {returned && <p className="small" style={{ color: 'var(--warn)' }}>Your clinician is revising your plan, so sessions are paused for now.</p>}
            {!returned && ns && !ns.can_start && ns.reason_blocked && <p className="small" style={{ color: 'var(--warn)' }}>{ns.reason_blocked}</p>}
            {noPlan && <p className="small" style={{ color: 'var(--warn)' }}>Sessions open once your plan is ready.</p>}
            {err && <p className="err" role="alert">{err}</p>}
            <button className="btn primary" onClick={start} disabled={busy || !!blocked}>{busy ? 'Starting…' : d.active_session_id ? 'Continue session' : 'Start session'}</button>
          </Card>
          <Card mint className="stack" style={{ padding: 20, gap: 8 }}>
            <Eyebrow>Between sessions</Eyebrow>
            <h2>You don’t have to carry it alone.</h2>
            <p className="small ink2">Talk about what’s on your mind, without starting a planned session.</p>
            <Link className="btn outline" to="/talk">Talk it through</Link>
          </Card>
          {d.sessions.length > 0 && (
            <Card className="list" style={{ padding: '4px 16px' }}>
              {d.sessions.map(s => (
                <div key={s.session_id} className="item"><span className="tlnum">{s.number}</span>
                  <div style={{ flex: 1 }}><h3>Session {s.number}</h3><span className="tiny muted">{s.focus}</span></div>
                  {s.state === 'complete' ? <a className="small" style={{ color: 'var(--green-ink)', fontWeight: 600 }} href={`/therapy/session/${s.session_id}/summary`} onClick={e => { e.preventDefault(); nav(`/therapy/session/${s.session_id}/summary`) }}>Summary →</a> : <span className="tiny muted">In progress</span>}
                </div>
              ))}
            </Card>
          )}
          <p className="small muted">Both options are AI-guided. For urgent support, use Crisis Help.</p>
        </>
      )}
    </Shell>
  )
}
