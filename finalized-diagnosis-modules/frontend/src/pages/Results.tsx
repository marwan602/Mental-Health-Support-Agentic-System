import { useNavigate } from 'react-router-dom'
import { api, AssessmentView, PlanView } from '../api'
import { ButtonLink, Card, Eyebrow, PageError, PageLoading } from '../components/ui'
import { Shell } from '../components/Shell'
import { useLoad, usePoll } from '../hooks'
import { useEffect } from 'react'

export default function Results() {
  const nav = useNavigate()
  const a = useLoad<AssessmentView>(() => api.currentAssessment(), [])
  const plan = useLoad<PlanView | null>(async () => { try { return await api.plan() } catch { return null } }, [])
  const r = a.data?.result
  const status = plan.data?.status
  const generating = status === 'generating'
  useEffect(() => { if (a.data && a.data.state !== 'complete') nav('/assessment', { replace: true }) }, [a.data, nav])
  usePoll(() => plan.reload(), 3000, !!r?.plan_available && (status === 'none' || generating))

  const planReady = status === 'ready' || status === 'approved' || status === 'returned'
  const notEnough = r && (r.stopped_early || !r.plan_available)

  return (
    <Shell back="/home">
      <h1>Assessment Results</h1>
      <p className="muted" style={{ marginTop: -8 }}>A reflection on what you shared.</p>
      {a.loading && !r && <PageLoading />}
      {a.error && <PageError error={a.error} reload={a.reload} />}
      {r && (
        <>
          <Card mint className="stack" style={{ padding: 20, gap: 10 }}>
            <Eyebrow>AI-generated · Provisional</Eyebrow>
            <h2>{r.title}</h2>
            <p className="small ink2">{r.summary}</p>
            <p className="small" style={{ fontWeight: 600, color: 'var(--green-ink)' }}>{r.not_diagnosis_notice || 'This is not a confirmed clinical diagnosis.'}</p>
          </Card>
          {notEnough ? (
            <>
              <h2 style={{ fontSize: 20, marginTop: 4 }}>What happens next</h2>
              <p className="small muted" style={{ marginTop: -6 }}>A clinician will look at what you shared and may suggest a follow-up conversation. Activities and Crisis Help are available any time.</p>
              <ButtonLink to="/home">Go to Home</ButtonLink>
              <ButtonLink to="/activities" kind="text">Explore activities</ButtonLink>
            </>
          ) : (
            <>
              <h2 style={{ fontSize: 22, marginTop: 4 }}>{planReady ? 'Your Treatment plan is available' : 'We’re shaping your Treatment plan'}</h2>
              <p className="muted" style={{ marginTop: -6 }}>{planReady ? 'Explore a plan for the support that may help.' : 'It usually takes a few minutes.'}</p>
              {planReady || status === undefined || status === 'none' || status === 'failed'
                ? <ButtonLink to="/plan">Explore my Treatment plan</ButtonLink>
                : <ButtonLink to="/plan/preparing">Shaping your plan</ButtonLink>}
              <ButtonLink to="/home" kind="text">Continue</ButtonLink>
            </>
          )}
          <p className="small muted">AI support does not replace professional care. If you feel unsafe, open Crisis Help now.</p>
        </>
      )}
    </Shell>
  )
}
