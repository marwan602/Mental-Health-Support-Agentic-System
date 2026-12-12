import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { api, ApiError, AssessmentView } from '../api'
import { Banner, ButtonLink, Card, Chip, Eyebrow, PageError, PageLoading, friendlyError } from '../components/ui'
import { Chat, ChatMsg, EndSheet } from '../components/Chat'
import { CrisisBody } from '../components/CrisisSheet'
import { Shell } from '../components/Shell'
import { limitNote } from '../util'
import { usePoll } from '../hooks'

export function AssessmentIntro() {
  const nav = useNavigate()
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  async function start() {
    setBusy(true); setErr('')
    try { await api.startAssessment(); nav('/assessment') }
    catch (e) {
      const a = e as ApiError
      if (a.code === 'ASSESSMENT_EXISTS') nav('/assessment/results'); else { setErr(friendlyError(e)); setBusy(false) }
    }
  }
  return (
    <Shell back="/home">
      <Eyebrow>Mental health assessment</Eyebrow>
      <h1 style={{ fontSize: 36 }}>Let’s understand you.</h1>
      <Card mint className="stack" style={{ padding: 22, gap: 14 }}>
        <h3 style={{ fontSize: 17 }}>What to expect</h3>
        <p className="ink2">You’ll answer questions about how you’ve been feeling.</p>
        <p className="ink2">Reply with the answers that best reflect how you’ve been feeling. There are no right or wrong answers.</p>
        <p className="ink2">Your responses help identify the support you may need.</p>
      </Card>
      {err && <p className="err" role="alert">{err}</p>}
      <button className="btn primary" onClick={start} disabled={busy}>{busy ? 'Starting…' : 'Start Mental Health Assessment'}</button>
      <p className="small" style={{ color: 'var(--crisis)' }}>Not for emergencies. Crisis Help is always available.</p>
    </Shell>
  )
}

function SafetyScreen({ onBack }: { onBack: () => void }) {
  const nav = useNavigate()
  return (
    <Shell back={onBack} tabs={false}>
      <Eyebrow style={{ color: 'var(--crisis)' }}>Your safety comes first</Eyebrow>
      <h1>Let’s get you support right now</h1>
      <p className="ink2 small">It sounds like you might be going through something really hard. The AI guide can’t help with this, so <b>your message wasn’t sent</b>. You don’t have to handle this alone.</p>
      <CrisisBody />
      <div style={{ flex: 1 }} />
      <button className="btn outline" onClick={() => nav('/crisis')}>Open crisis page</button>
      <button className="btn text" onClick={onBack}>Back to the conversation</button>
    </Shell>
  )
}

export function Assessment() {
  const nav = useNavigate()
  const [view, setView] = useState<AssessmentView | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const [pending, setPending] = useState<string | null>(null)
  const [safety, setSafety] = useState(false)
  const [endOpen, setEndOpen] = useState(false)
  const [ending, setEnding] = useState(false)

  const load = useCallback(async () => {
    try { setView(await api.currentAssessment()); setError(null) }
    catch (e) { const a = e as ApiError; if (a.status === 404) nav('/assessment/intro', { replace: true }); else setError(a) }
  }, [nav])
  useEffect(() => { load() }, [load])

  useEffect(() => { if (view?.state === 'complete') nav('/assessment/results', { replace: true }) }, [view?.state, nav])
  usePoll(async () => { if (view) setView(await api.assessment(view.assessment_id)) }, 1500, view?.state === 'processing')

  const messages: ChatMsg[] = useMemo(() => {
    if (!view) return []
    const out: ChatMsg[] = view.messages.map(m => ({ role: m.speaker === 'patient' ? 'me' : 'ai', text: m.text, saved: m.speaker === 'patient' }))
    const q = view.question
    if (view.state === 'awaiting_reply' && q) {
      const last = out[out.length - 1]
      if (!(last && last.role === 'ai' && last.text === q.text)) out.push({ role: 'ai', text: q.text })
    }
    if (pending && view.state !== 'processing' && !out.some(m => m.role === 'me' && m.text === pending)) out.push({ role: 'me', text: pending })
    return out
  }, [view, pending])

  if (safety) return <SafetyScreen onBack={() => setSafety(false)} />
  if (error && !view) return <Shell back="/home"><PageError error={error} reload={load} /></Shell>
  if (!view) return <Shell back="/home"><PageLoading text="Opening your conversation…" /></Shell>

  const processing = view.state === 'processing'
  const progress = Math.min(92, 8 + view.accepted_replies * 8)

  async function send(text: string, key: string) {
    if (!view?.question) return
    setPending(text)
    try {
      const v = await api.replyAssessment(view.assessment_id, { question_id: view.question.question_id, text, idempotency_key: key })
      setView(v)
    } finally { setPending(null) }
  }
  async function retrySavedReply() {
    if (!view) return
    try { setView(await api.retryAssessment(view.assessment_id)); setError(null) }
    catch (e) { setError(e as ApiError); await load() }
  }

  async function resumeNow() {
    if (!view) return
    try { setView(await api.resumeAssessment(view.assessment_id)); setError(null) }
    catch (e) { setError(e as ApiError) }
  }

  async function endNow() {
    if (!view) return
    setEnding(true)
    try { setView(await api.endAssessment(view.assessment_id)); setEndOpen(false) }
    catch { setEndOpen(false) }
    finally { setEnding(false) }
  }

  return (
    <Shell back="/home" tabs={false} chat>
      <div className="chat-grid">
        <div className="stack chat-main" style={{ gap: 12 }}>
          <h1>Let’s understand you.</h1>
          <p className="muted" style={{ marginTop: -8 }}>Mental Health Assessment</p>
          <div className="row between"><Chip>Conversation</Chip><span className="tiny muted">Saved automatically ✓ · <button className="linkbtn" style={{ fontSize: 12 }} onClick={() => setEndOpen(true)}>End early</button></span></div>
          <div className="progress" role="progressbar" aria-valuenow={progress} aria-valuemin={0} aria-valuemax={100} aria-label="Conversation progress"><b style={{ width: `${progress}%` }} /></div>
          <Chat
            messages={messages}
            canReply={view.state === 'awaiting_reply'}
            thinking={processing}
            thinkingText="AI guide is thinking about your answer…"
            onSend={send}
            onOutOfScope={() => setSafety(true)}
            footer={
              view.reconnecting
                ? <Banner title="Still working on it">The connection is slow, so we’re reconnecting automatically. Your answer is saved. You can stay, or leave and we’ll continue from here when you’re back.</Banner>
                : <p className="tiny muted">{processing ? 'Your answer is saved. You can close the app and come back.' : 'You can skip a question or stop any time.'}</p>
            }
          />
          {view.state === 'paused' && <button className="btn" onClick={resumeNow}>Resume assessment</button>}
          {error && <PageError error={error} reload={load} />}
          {view.state === 'failed' && view.replay_action === 'retry' && (
            <div role="alert"><p>Your reply is saved. Retry it to continue this assessment.</p>
              <button className="btn" onClick={retrySavedReply}>Retry saved reply</button></div>
          )}
          {view.state === 'failed' && view.replay_action === 'home' && (
            <div role="alert"><p>This conversation could not be resumed safely. Your messages and reply are still saved.</p>
              <button className="btn" onClick={() => nav('/home')}>Return to Home</button></div>
          )}
          {view.state === 'failed' && !view.replay_action && <p className="err" role="alert">{limitNote((view as { error?: string | null }).error) ? `${limitNote((view as { error?: string | null }).error)} We’ll carry on from this question when you come back.` : 'This conversation ran into a problem. Your answers are saved. Please come back to it from Home in a little while.'}</p>}
        </div>
        <aside className="chat-aside">
          <Card mint className="stack" style={{ gap: 6 }}><h3>What to expect</h3><p className="small ink2">Questions about how you’ve been feeling. There are no right or wrong answers.</p></Card>
          <Card className="stack" style={{ gap: 6 }}><h3>You’re in control</h3><p className="small muted">Every answer is saved automatically. Leave any time and continue later from Home. Say “skip” to move on.</p><button className="btn outline sm" onClick={() => setEndOpen(true)}>End early</button></Card>
          <p className="tiny muted">Not for emergencies. Crisis Help is always available.</p>
        </aside>
      </div>
      {endOpen && (
        <EndSheet
          title="End the assessment now?"
          intro="Need a break instead? Just leave. Everything is saved automatically and you can continue from Home."
          body={`If you end now, the conversation finishes here and a clinician reviews what you’ve shared so far (${view.accepted_replies} answers).`}
          onKeep={() => setEndOpen(false)} onEnd={endNow} ending={ending}
        />
      )}
    </Shell>
  )
}
