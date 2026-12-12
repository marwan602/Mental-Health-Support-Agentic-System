import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api, ApiError, Practice, TherapyView } from '../api'
import { Banner, ButtonLink, Card, Chip, Eyebrow, Icon, PageError, PageLoading } from '../components/ui'
import { Chat, ChatMsg, EndSheet } from '../components/Chat'
import { Shell } from '../components/Shell'
import { limitNote } from '../util'
import { useLoad, usePoll } from '../hooks'
import { PracticeList } from './Home'
import { openCrisis } from '../theme'

const PHASES: [string, string][] = [['check_in', 'Check-in'], ['agenda', 'Agenda'], ['practice', 'Practice'], ['wrap_up', 'Wrap-up']]

export function TherapySession() {
  const { id = '' } = useParams()
  const nav = useNavigate()
  const [view, setView] = useState<TherapyView | null>(null)
  const [error, setError] = useState<ApiError | null>(null)
  const [pending, setPending] = useState<string | null>(null)
  const [endOpen, setEndOpen] = useState(false)
  const [ending, setEnding] = useState(false)
  const [endNote, setEndNote] = useState('')

  const load = async () => { try { setView(await api.session(id)); setError(null) } catch (e) { setError(e as ApiError) } }
  useEffect(() => { load() }, [id])
  const crisisShown = useRef(false)
  useEffect(() => { if (view?.safety_triggered && !crisisShown.current) { crisisShown.current = true; openCrisis() } }, [view?.safety_triggered])
  useEffect(() => { if (view?.state === 'complete') nav(`/therapy/session/${id}/summary`, { replace: true }) }, [view?.state, id, nav])
  usePoll(async () => setView(await api.session(id)), 1500, view?.state === 'preparing' || view?.state === 'processing')

  const messages: ChatMsg[] = useMemo(() => {
    if (!view) return []
    const out: ChatMsg[] = view.messages.map(m => ({ role: m.speaker === 'patient' ? 'me' : 'ai', text: m.text, saved: m.speaker === 'patient' }))
    if (pending && !out.some(m => m.role === 'me' && m.text === pending)) out.push({ role: 'me', text: pending })
    return out
  }, [view, pending])

  if (error && !view) return <Shell back="/therapy"><PageError error={error} reload={load} /></Shell>
  if (!view) return <Shell back="/therapy"><PageLoading text="Opening your session…" /></Shell>

  if (view.state === 'preparing') {
    return (
      <Shell back="/therapy">
        <Eyebrow>Session {view.number}</Eyebrow>
        <h1>Settling in</h1>
        <p className="muted" style={{ marginTop: -8 }}>Your AI guide is preparing today’s session from your plan and last time.</p>
        <div role="status" aria-live="polite">
          {view.reconnecting && <Banner title="Still working on it">This is taking a little longer than usual. We’ll keep going automatically.</Banner>}
        </div>
        {view.agenda?.goal && <Card mint className="stack" style={{ gap: 6 }}><h3>Today’s goal</h3><p className="small ink2">{view.agenda.goal}</p></Card>}
        <Card className="stack" style={{ gap: 6 }}><h3>While you wait, take a breath</h3><p className="small muted">Breathe in for 4, hold for 2, out slowly for 6.</p></Card>
        <div style={{ flex: 1 }} />
        <div className="row" style={{ justifyContent: 'center' }}><span className="typing"><i /><i /><i /></span></div>
        <p className="tiny muted" style={{ textAlign: 'center' }}>Private · about 30–40 minutes · saved as you go</p>
      </Shell>
    )
  }

  const processing = view.state === 'processing'
  const phaseIdx = PHASES.findIndex(p => p[0] === view.phase)

  async function send(text: string, key: string) {
    setPending(text)
    try { setView(await api.replySession(id, { text, turn_id: key })) } finally { setPending(null) }
  }
  async function endNow() {
    setEnding(true)
    try { setView(await api.endSession(id)); setEndOpen(false); setEndNote('') }
    catch { setEndNote('The guide is still replying. Give it a moment, then try again.') }
    finally { setEnding(false) }
  }

  return (
    <Shell back="/therapy" tabs={false} chat>
      <div className="chat-grid">
        <div className="stack chat-main" style={{ gap: 12 }}>
          <div className="row"><span className="ic" style={{ borderRadius: '50%' }}>AI</span><div><h2 style={{ fontSize: 20 }}>Session {view.number}</h2><span className="tiny muted">AI-guided · Private</span></div></div>
          <div className="steps" aria-label="Session steps">
            {PHASES.map(([k, label], i) => <span key={k} className={`step ${i < phaseIdx ? 'done' : ''} ${i === phaseIdx ? 'now' : ''}`} aria-current={i === phaseIdx ? 'step' : undefined}>{label}{i < phaseIdx ? ' ✓' : ''}</span>)}
          </div>
          <Chat
            messages={messages}
            aiLabel="AI guide"
            canReply={view.state === 'awaiting_reply'}
            thinking={processing}
            thinkingText="AI guide is thinking…"
            placeholder="Share your thoughts…"
            onSend={send}
            footer={<>
              {view.reconnecting && <Banner title="Still working on it">The connection is slow, so we’re reconnecting automatically. What you wrote is saved.</Banner>}
              {view.practice_card && <Card className="row" style={{ padding: 12 }}><span className="ic"><Icon name="t-ther" /></span><div><h3>{view.practice_card.title}</h3><span className="tiny muted">Today’s practice</span></div></Card>}
              <p className="tiny muted">Saved as you go ✓ · <button className="linkbtn" style={{ fontSize: 12 }} onClick={() => setEndOpen(true)}>End session</button></p>
            </>}
          />
          {view.state === 'failed' && <p className="err" role="alert">{limitNote((view as { error?: string | null }).error) || 'This session ran into a problem. What you shared is saved. You can come back from Therapy later.'}</p>}
        </div>
        <aside className="chat-aside">
          {view.agenda && <Card mint className="stack" style={{ gap: 8 }}><h3>Today’s goal</h3><p className="small ink2">{view.agenda.goal}</p>
            <ul className="small ink2" style={{ paddingLeft: 18 }}>{view.agenda.objectives.map((o, i) => <li key={i}>{o.title}</li>)}</ul></Card>}
          <Card className="stack" style={{ gap: 6 }}><h3>Private and saved</h3><p className="small muted">Everything is saved as you go. You can leave and come back.</p></Card>
        </aside>
      </div>
      {endOpen && <EndSheet title="End the session now?" intro="Need a break instead? Just leave. Everything is saved as you go."
        body="If you end now, we’ll summarise what you’ve covered so far, and you can pick up the rest next time."
        keepLabel="Keep going" endLabel="End session" onKeep={() => setEndOpen(false)} onEnd={endNow} ending={ending} note={endNote} />}
    </Shell>
  )
}

export function TherapySummary() {
  const { id = '' } = useParams()
  const { data, error, loading, reload } = useLoad<TherapyView>(() => api.session(id), [id])
  const home = useLoad(() => api.home(), [id])
  const [practices, setPractices] = useState<Practice[] | null>(null)
  useEffect(() => {
    if (home.data && data) setPractices(home.data.practices.filter(p => p.from_session === data.number))
  }, [home.data, data])
  async function toggle(p: Practice) {
    setPractices(ps => ps!.map(x => x.id === p.id ? { ...x, done: !x.done } : x))
    try { await api.togglePractice(p.id) } catch { setPractices(ps => ps!.map(x => x.id === p.id ? { ...x, done: p.done } : x)) }
  }
  const s = data?.summary
  return (
    <Shell>
      {loading && !data && <PageLoading />}
      {error && !data && <PageError error={error} reload={reload} />}
      {data && (
        <>
          <Eyebrow>Session {data.number} complete</Eyebrow>
          <h1>What you worked on today</h1>
          {!s ? <p className="muted">Your summary is on its way.</p> : (
            <>
              <Card mint className="stack" style={{ gap: 6 }}><h3>Today’s focus</h3><p className="small ink2">{s.focus}</p></Card>
              {s.delivered.length > 0 && <Card className="stack" style={{ gap: 6 }}><h3>What we covered</h3><ul className="small ink2" style={{ paddingLeft: 18 }}>{s.delivered.map(d => <li key={d}>{d}</li>)}</ul></Card>}
              <Card className="stack" style={{ gap: 4 }}>
                <h3>Your practice this week</h3>
                {practices && practices.length > 0
                  ? <PracticeList items={practices} onToggle={toggle} />
                  : <ul className="small ink2" style={{ paddingLeft: 18 }}>{s.homework.map(h => <li key={h}>{h}</li>)}</ul>}
              </Card>
              {s.next_topics.length > 0 && <Card className="stack" style={{ gap: 6 }}><h3>Next time</h3><p className="small ink2">{s.next_topics.join(' · ')}</p></Card>}
            </>
          )}
          <ButtonLink to={data.feedback ? '/home' : `/therapy/session/${id}/feedback`}>Continue</ButtonLink>
          <p className="tiny muted">Your practices also appear on Home.</p>
        </>
      )}
    </Shell>
  )
}
