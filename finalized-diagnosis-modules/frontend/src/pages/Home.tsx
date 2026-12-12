import { Link } from 'react-router-dom'
import { api, Home as HomeData, PlanView, Practice } from '../api'
import { useAuth } from '../auth'
import { Shell } from '../components/Shell'
import { ButtonLink, Card, Chip, Eyebrow, Icon, PageError, PageLoading } from '../components/ui'
import { useLoad } from '../hooks'
import { when } from '../util'

const greeting = () => { const h = new Date().getHours(); return h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening' }
const today = () => new Date().toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long' })

export function PracticeList({ items, onToggle }: { items: Practice[]; onToggle: (p: Practice) => void }) {
  return (
    <div>
      {items.map(p => (
        <label key={p.id} className={`todo ${p.done ? 'done' : ''}`}>
          <input type="checkbox" checked={p.done} onChange={() => onToggle(p)} /><span>{p.text}</span>
        </label>
      ))}
    </div>
  )
}

function WhileYoureHere({ recent = [] }: { recent?: HomeData['recent_activities'] }) {
  return (
    <>
      <div className="row between"><h2 style={{ fontSize: 20 }}>While you’re here</h2><Link to="/activities" className="small" style={{ color: 'var(--green-ink)', fontWeight: 600 }}>See all →</Link></div>
      <Card className="list" style={{ padding: '4px 16px' }}>
        <Link to="/activities/grounding" className="item"><span className="ic"><Icon name="spark" /></span><div><h3>Grounding · 2 min</h3><span className="tiny muted">Find steadiness in this moment</span></div></Link>
        <Link to="/activities/mindfulness" className="item"><span className="ic"><Icon name="wave" /></span><div><h3>Mindful breathing</h3><span className="tiny muted">Return to the present with your breath</span></div></Link>
      </Card>
      {recent.length > 0 && (
        <Card className="stack" style={{ gap: 6 }}>
          <h3>Recently practised</h3>
          <ul className="small ink2" style={{ paddingLeft: 18 }}>{recent.slice(0, 3).map(a => <li key={a.id + a.at}>{a.title} · {when(a.at)}</li>)}</ul>
        </Card>
      )}
    </>
  )
}

export default function Home() {
  const { user } = useAuth()
  const { data, setData, error, loading, reload } = useLoad<HomeData>(() => api.home(), [])
  const { data: plan } = useLoad<PlanView | null>(async () => { try { return await api.plan() } catch { return null } }, [])
  const first = user?.name.split(' ')[0] ?? ''

  async function toggle(p: Practice) {
    if (!data) return
    const flip = (done: boolean) => setData({ ...data, practices: data.practices.map(x => x.id === p.id ? { ...x, done } : x) })
    flip(!p.done)
    try { const r = await api.togglePractice(p.id); flip(r.done) } catch { flip(p.done) }
  }

  const stage = data?.stage
  const planStage = stage === 'plan_ready' || stage === 'plan_approved' || stage === 'plan_returned'
  const practices = data?.practices ?? []
  const done = practices.filter(p => p.done).length
  const ns = data?.next_session
  const weeks = plan?.plan?.weeks.length

  return (
    <Shell>
      <Eyebrow style={{ color: 'var(--muted)' }}>{today()}</Eyebrow>
      <h1 style={{ fontSize: 28 }}>{stage === 'assessment_in_progress' ? 'Welcome back' : greeting()}{first ? `, ${first}` : ''}</h1>
      <p className="muted" style={{ marginTop: -8 }}>{stage === 'assessment_in_progress' ? 'Pick up whenever you’re ready.' : 'A little space for you, today.'}</p>

      {loading && !data && <PageLoading />}
      {error && !data && <PageError error={error} reload={reload} />}

      {stage === 'assessment_not_started' && (
        <>
          <Card mint className="stack" style={{ padding: 20, gap: 10 }}>
            <svg width="60" height="40" aria-hidden="true"><use href="#leaf" /></svg>
            <Eyebrow>Start here · about 10–15 min</Eyebrow>
            <h2>Let’s understand how you’ve been</h2>
            <p className="small ink2">A short conversation with the AI guide, one question at a time. Everything is saved as you go, so you can leave whenever you like.</p>
            <ButtonLink to="/assessment/intro">Start Mental Health Assessment</ButtonLink>
          </Card>
          <WhileYoureHere recent={data?.recent_activities} />
          <p className="tiny muted">Your plan, progress and sessions appear here after your assessment.</p>
        </>
      )}

      {stage === 'assessment_in_progress' && (
        <>
          <Card mint className="stack" style={{ padding: 20, gap: 12 }}>
            <div className="row between"><Eyebrow>Assessment · in progress</Eyebrow>{data?.assessment && <Chip kind="out">{data.assessment.accepted_replies} answers saved</Chip>}</div>
            <h2>Your conversation is waiting for you</h2>
            <div className="progress"><b style={{ width: `${Math.min(90, 10 + (data?.assessment?.accepted_replies ?? 0) * 8)}%` }} /></div>
            <ButtonLink to="/assessment">Continue where you left off</ButtonLink>
          </Card>
          <Card className="row" style={{ alignItems: 'flex-start' }}>
            <span className="ic"><Icon name="check" /></span>
            <div><h3>Everything you shared is saved</h3><p className="small muted">Nothing is lost if you close the app. A clinician reviews it only once the assessment ends.</p></div>
          </Card>
        </>
      )}

      {(stage === 'assessment_done_no_plan' || stage === 'plan_generating') && (
        <Card mint className="stack" style={{ padding: 20, gap: 10 }}>
          <Eyebrow>{stage === 'plan_generating' ? 'Your plan' : 'Assessment complete'}</Eyebrow>
          <h2>{stage === 'plan_generating' ? 'We’re shaping your plan' : 'Thank you for sharing'}</h2>
          <p className="small ink2">{stage === 'plan_generating' ? 'This usually takes a few minutes. You can leave; we’ll keep it ready for you.' : 'Your reflection is ready to read.'}</p>
          {stage === 'plan_generating'
            ? <ButtonLink to="/plan/preparing">See how it’s going</ButtonLink>
            : <ButtonLink to="/assessment/results">Read my results</ButtonLink>}
        </Card>
      )}

      {planStage && data && (
        <>
          {stage === 'plan_returned' && (
            <Card mint className="stack" style={{ gap: 6 }}>
              <Eyebrow>Your plan</Eyebrow>
              <h3>Your clinician is revising your plan</h3>
              <p className="small ink2">We’ll let you know when it’s ready. Sessions are paused until then. Everything else here is still yours.</p>
            </Card>
          )}
          {practices.length > 0 && (
            <Card className="stack" style={{ gap: 6 }}>
              <div className="row between"><h2 style={{ fontSize: 20 }}>This week’s practice</h2><Chip kind="out">{done} of {practices.length}</Chip></div>
              {practices[0] && <span className="tiny muted">From Session {practices[0].from_session}</span>}
              <PracticeList items={practices} onToggle={toggle} />
            </Card>
          )}
          <div className="row between"><h2 style={{ fontSize: 20 }}>Your plan</h2><Link to="/plan" className="small" style={{ color: 'var(--green-ink)', fontWeight: 600 }}>View plan →</Link></div>
          <Card className="stack" style={{ gap: 8 }}>
            <Eyebrow>Your active plan</Eyebrow>
            <h2 style={{ fontSize: 20, fontFamily: 'Inter', fontWeight: 600 }}>{plan?.plan?.goal ? 'Manage your symptoms, one step at a time' : 'Your treatment plan'}</h2>
            <p className="small muted">{weeks ? `${weeks} sessions · ` : ''}{stage === 'plan_approved' ? 'Reviewed by your clinician' : 'Preliminary plan'}</p>
            {plan?.plan?.goal && <p className="small ink2">Your goal: {plan.plan.goal}</p>}
            {ns && stage !== 'plan_returned' && (
              <div className="card mint row between" style={{ marginTop: 6, flexWrap: 'wrap' }}>
                <div style={{ flex: 1, minWidth: 150 }}>
                  <Eyebrow>Up next · at your pace</Eyebrow>
                  <h2>Session {ns.number}</h2>
                  <p className="tiny muted">{ns.focus} · AI-guided · Start when you’re ready</p>
                  {!ns.can_start && ns.reason_blocked && <p className="tiny" style={{ color: 'var(--warn)' }}>{ns.reason_blocked}</p>}
                </div>
                {ns.can_start || data.active_session_id
                  ? <Link className="btn primary sm" to={data.active_session_id ? `/therapy/session/${data.active_session_id}` : '/therapy'}>{data.active_session_id ? 'Continue session →' : 'Begin session →'}</Link>
                  : <span className="btn primary sm disabled">Begin session →</span>}
              </div>
            )}
          </Card>
          <WhileYoureHere recent={data?.recent_activities} />
        </>
      )}
    </Shell>
  )
}
