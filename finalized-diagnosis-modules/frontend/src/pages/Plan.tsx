import { useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, PlanView } from '../api'
import { ButtonLink, Card, Chip, Eyebrow, PageError, PageLoading } from '../components/ui'
import { Shell } from '../components/Shell'
import { useLoad, usePoll } from '../hooks'

export function PlanPreparing() {
  const nav = useNavigate()
  const { data, reload, error } = useLoad<PlanView>(() => api.plan(), [])
  const s = data?.status
  useEffect(() => { if (s === 'ready' || s === 'approved' || s === 'returned') nav('/plan', { replace: true }) }, [s, nav])
  usePoll(() => reload(), 2000, s !== 'failed')
  const steps = [
    ['Reading what you shared', 'Your own words, nothing added'],
    ['Checking care guidelines', 'Evidence-based approaches'],
    ['Drafting your sessions', 'Goals, weekly focus and small practices'],
    ['Ready for you', 'A clinician reviews it before it’s final'],
  ]
  const [n, setN] = useState(1)
  useEffect(() => { const t = setInterval(() => setN(x => Math.min(3, x + 1)), 6000); return () => clearInterval(t) }, [])
  return (
    <Shell back="/home">
      <h1>Shaping your plan</h1>
      <p className="muted" style={{ marginTop: -8 }}>This usually takes a few minutes. You can leave; we’ll keep it ready for you.</p>
      {error && !data && <PageError error={error} reload={reload} />}
      {s === 'failed' && <Card className="warn"><h3>This is taking longer than expected</h3><p className="small">Your answers are safe. Your care team has been told, and your plan will appear here when it is ready.</p></Card>}
      <Card className="stack" style={{ gap: 16 }} >
        <div role="status" aria-live="polite" className="stack" style={{ gap: 16 }}>
          {steps.map(([t, d], i) => (
            <div key={t} className="row" style={{ opacity: i <= n ? 1 : .45 }}>
              <span className="ic" style={i < n ? { background: 'var(--green)', color: '#fff' } : undefined}>{i < n ? '✓' : i === n ? <span className="typing"><i /><i /><i /></span> : ''}</span>
              <div><h3>{t}</h3><span className="tiny muted">{d}</span></div>
            </div>
          ))}
        </div>
      </Card>
      <div style={{ flex: 1 }} />
      <ButtonLink to="/home" kind="outline">Go to Home while I wait</ButtonLink>
    </Shell>
  )
}

export function Plan() {
  const nav = useNavigate()
  const { data, error, loading, reload } = useLoad<PlanView>(() => api.plan(), [])
  const [tab, setTab] = useState<'focus' | 'sessions'>('focus')
  const [showAll, setShowAll] = useState(false)
  const s = data?.status
  useEffect(() => { if (s === 'generating') nav('/plan/preparing', { replace: true }) }, [s, nav])
  const p = data?.plan
  const returned = s === 'returned' || data?.decision.state === 'returned'
  const approved = s === 'approved' && data?.decision.state !== 'pending'
  const weeks = p?.weeks ?? []
  const shown = showAll ? weeks : weeks.slice(0, 4)

  return (
    <Shell back>
      {loading && !data && <PageLoading />}
      {error && !data && <PageError error={error} reload={reload} />}
      {data && !p && s !== 'generating' && (
        <>
          <h1>Your Treatment plan</h1>
          <Card mint className="stack"><h3>{s === 'failed' ? 'Your plan isn’t ready yet' : 'No plan yet'}</h3>
            <p className="small ink2">{data.gate.reasons[0] ?? 'Finish your assessment and we’ll shape a plan with you.'}</p>
            <ButtonLink to="/home">Back to Home</ButtonLink></Card>
        </>
      )}
      {p && data && (
        <>
          <Eyebrow>Support for your wellbeing</Eyebrow>
          <h1 style={{ fontSize: 30 }}>{approved ? 'Your Treatment plan' : 'Your preliminary Treatment plan'}</h1>
          {returned ? (
            <Card mint className="stack" style={{ gap: 6 }}><h3>Your clinician is revising your plan</h3><p className="small ink2">We’ll let you know when it’s ready. Sessions are paused until then.</p></Card>
          ) : !approved && (
            <Chip kind="warn">Preliminary · a clinician reviews it before it’s final</Chip>
          )}
          <Card mint className="stack" style={{ padding: 20, gap: 8 }}>
            <Eyebrow>{weeks.length ? `${weeks.length} sessions · ` : ''}{approved ? 'Reviewed plan' : 'Preliminary plan'}</Eyebrow>
            <h2>{p.goal}</h2>
            <p className="small ink2">{p.problem}</p>
          </Card>
          <div className="row" role="tablist">
            <button className="chip" role="tab" aria-pressed={tab === 'focus'} onClick={() => setTab('focus')}>What we’ll focus on</button>
            <button className="chip" role="tab" aria-pressed={tab === 'sessions'} onClick={() => setTab('sessions')}>Session by session</button>
          </div>
          {tab === 'focus' && (
            <>
              {p.objectives.map(o => (
                <div key={o.n} className="stack" style={{ gap: 10 }}>
                  <Card className="row">
                    <span className="ic"><svg className="icon"><use href="#heart" /></svg></span>
                    <div style={{ flex: 1 }}><h3>Objective {o.n}</h3><p className="small ink2">{o.title}</p></div>
                  </Card>
                  {o.interventions.length > 0 && <>
                    <span className="small muted">Interventions</span>
                    <div className="row" style={{ flexWrap: 'wrap', gap: 8 }}>{o.interventions.map(i => <Chip key={i}>{i}</Chip>)}</div>
                  </>}
                </div>
              ))}
            </>
          )}
          {tab === 'sessions' && (
            <>
              <Card className="list" style={{ padding: '4px 16px', opacity: returned ? .6 : 1 }}>
                {shown.map((w, i) => (
                  <div key={w.week} className="item" style={{ alignItems: 'flex-start' }}>
                    <span className="tlnum">{w.session}</span>
                    <div style={{ flex: 1 }}>
                      <div className="row between"><h3>{w.focus}</h3>{i === 0 && !returned && <Chip>Next</Chip>}</div>
                      <span className="tiny muted">Week {w.week}{w.homework ? ` · Homework: ${w.homework}` : ''}</span>
                      {w.summary && <p className="small ink2" style={{ marginTop: 4 }}>{w.summary}</p>}
                    </div>
                  </div>
                ))}
              </Card>
              {weeks.length > 4 && <button className="linkbtn" onClick={() => setShowAll(v => !v)}>{showAll ? 'Show fewer ↑' : `Show weeks 5–${weeks.length} ↓`}</button>}
              <p className="tiny muted">Session names and homework come from your plan. Your clinician may adjust them after review.</p>
            </>
          )}
          <ButtonLink to="/home">Continue</ButtonLink>
        </>
      )}
    </Shell>
  )
}
