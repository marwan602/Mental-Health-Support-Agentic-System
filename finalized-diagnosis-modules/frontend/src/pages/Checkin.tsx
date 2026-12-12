import { useState } from 'react'
import { Link } from 'react-router-dom'
import { api, Core10 } from '../api'
import { Card, Chip, Eyebrow, friendlyError, Icon, PageError, PageLoading } from '../components/ui'
import { Shell } from '../components/Shell'
import { useLoad } from '../hooks'
import { openCrisis } from '../theme'

export function Checkin() {
  const { data, error, loading, reload } = useLoad<Core10>(() => api.core10(), [])
  const [ans, setAns] = useState<(number | null)[]>(Array(10).fill(null))
  const [step, setStep] = useState(0)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [done, setDone] = useState(false)
  const answered = ans.filter(a => a !== null).length

  async function submit() {
    if (answered < 10 || busy) return
    setBusy(true); setErr('')
    try {
      const r = await api.submitCheckin(ans as number[])
      if (r.safety) openCrisis()
      setDone(true)
    } catch (e) { setErr(friendlyError(e)) } finally { setBusy(false) }
  }

  if (done) return (
    <Shell back="/home" tabs={false}>
      <Card mint className="stack" style={{ padding: 24, gap: 10, marginTop: 20 }}>
        <svg width="60" height="40" aria-hidden="true"><use href="#leaf" /></svg>
        <Eyebrow>Check-in saved</Eyebrow>
        <h1 style={{ fontSize: 30 }}>Thank you</h1>
        <p className="ink2">Taking a moment to notice how you’ve been is itself a kind of care. Your roadmap now has a new point.</p>
        <Link to="/progress" className="btn primary">See my progress</Link>
        <Link to="/home" className="btn text">Back to Home</Link>
      </Card>
    </Shell>
  )

  const items = data?.items.slice(step * 5, step * 5 + 5) ?? []
  return (
    <Shell back="/home" tabs={false}>
      {loading && !data && <PageLoading />}
      {error && !data && <PageError error={error} reload={reload} />}
      {data && (
        <>
          <h1>{step === 0 ? 'A little check-in.' : 'A little more reflection.'}</h1>
          <p className="muted" style={{ marginTop: -6 }}>CORE-10 · {step === 0 ? 'Thinking about the past week.' : 'Keep thinking about the past week.'}</p>
          <div><Chip>Questions {step * 5 + 1}–{step * 5 + 5} of 10</Chip></div>
          <Card mint className="stack" style={{ gap: 8 }}>
            <h3>Thinking about the past week, choose:</h3>
            {data.scale.map((l, i) => <div key={i} className="small row" style={{ gap: 14 }}><b style={{ color: 'var(--accent-text)', width: 12 }}>{i}</b><span>{l}</span></div>)}
          </Card>
          {items.map(it => (
            <div key={it.n} className="qcard" role="group" aria-labelledby={`q${it.n}`}>
              <h3 id={`q${it.n}`}>{it.n}. {it.text}</h3>
              <div className="opts">
                {data.scale.map((l, v) => (
                  <button key={v} type="button" className="opt" aria-pressed={ans[it.n - 1] === v} aria-label={`${v}, ${l}`}
                    onClick={() => setAns(a => a.map((x, i) => i === it.n - 1 ? v : x))}>{v}</button>
                ))}
              </div>
              <div className="chosen" aria-live="polite">{ans[it.n - 1] !== null ? data.scale[ans[it.n - 1]!] : ''}</div>
            </div>
          ))}
          <p className="small ink2">{answered} of 10 answered · You can review your answers before submitting.</p>
          {err && <p className="err" role="alert">{err}</p>}
          {step === 0
            ? <button className="btn primary" onClick={() => { setStep(1); window.scrollTo({ top: 0 }) }}>Next</button>
            : <>
              <button className="btn primary" disabled={answered < 10 || busy} onClick={submit}>{busy ? 'Saving…' : 'Submit check-in'}</button>
              <button className="btn text" onClick={() => { setStep(0); window.scrollTo({ top: 0 }) }}><Icon name="back" />Review questions 1–5</button>
            </>}
          <p className="small muted">No score is shown here. A qualified professional can help interpret your responses.</p>
        </>
      )}
    </Shell>
  )
}
