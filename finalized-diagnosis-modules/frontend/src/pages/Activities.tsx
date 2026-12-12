import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api, ActivityDetail } from '../api'
import { Card, Chip, Eyebrow, friendlyError, PageError, PageLoading } from '../components/ui'
import { Shell } from '../components/Shell'
import { useLoad } from '../hooks'

const Arrow = () => <svg className="arrow" width="20" height="20" viewBox="0 0 20 20" aria-hidden="true"><path d="M6 14L14 6M7 6h7v7" fill="none" stroke="currentColor" strokeWidth="1.6" /></svg>

export function Activities() {
  const { data, error, loading, reload } = useLoad(() => api.activities(), [])
  return (
    <Shell>
      <h1>Activities</h1>
      <p className="muted" style={{ marginTop: -8 }}>Find support for what you need today. Choose a category to explore exercises.</p>
      {loading && !data && <PageLoading />}
      {error && !data && <PageError error={error} reload={reload} />}
      {data && (
        <>
          <h2 style={{ fontSize: 22 }}>Explore by category</h2>
          <div className="tile-grid">
            {data.categories.map(c => (
              <Link key={c.key} to={`/activities/${c.key}`} className={`ctile ${c.color}`} aria-label={`${c.title}. ${c.blurb}`}>
                <div><h2>{c.title}</h2><p style={{ marginTop: 8 }}>{c.blurb}</p></div>
                <Arrow />
              </Link>
            ))}
          </div>
          <Link to="/journal" className="btn outline">Open journal</Link>
        </>
      )}
    </Shell>
  )
}

export function ActivityCategory() {
  const { key = '' } = useParams()
  const { data, setData, error, loading, reload } = useLoad<ActivityDetail>(() => api.activity(key), [key])
  const [tab, setTab] = useState<'learn' | 'practice'>('learn')
  const [doneNow, setDoneNow] = useState<Record<string, boolean>>({})
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState('')

  async function complete(id: string) {
    setBusy(id); setErr('')
    try { await api.completeActivity(id); setDoneNow(d => ({ ...d, [id]: true })); if (data) setData({ ...data, practices: data.practices.map(p => p.id === id ? { ...p, done_before: true } : p) }) }
    catch (e) { setErr(friendlyError(e)) } finally { setBusy('') }
  }

  return (
    <Shell back="/activities">
      {loading && !data && <PageLoading />}
      {error && !data && <PageError error={error} reload={reload} />}
      {data && (
        <>
          <div className={`hdr ${data.color}`}>
            <Eyebrow>{data.title}</Eyebrow>
            <h1 style={{ fontSize: 30 }}>{data.blurb}</h1>
            <p className="small">Short reads and practices. Formal exercises happen with your AI guide in sessions.</p>
          </div>
          <div className="tabs" role="tablist" aria-label="Activity sections">
            <button role="tab" id="t-learn" aria-selected={tab === 'learn'} aria-controls="p-learn" onClick={() => setTab('learn')}>Learn · {data.learn.length}</button>
            <button role="tab" id="t-practice" aria-selected={tab === 'practice'} aria-controls="p-practice" onClick={() => setTab('practice')}>Practice · {data.practices.length}</button>
          </div>
          {tab === 'learn' && (
            <div className="stack" role="tabpanel" id="p-learn" aria-labelledby="t-learn">
              {data.learn.map(l => (
                <details key={l.id} className="acard">
                  <summary><span className="k">{l.minutes} min read</span><h3>{l.title}</h3></summary>
                  <p className="small ink2" style={{ whiteSpace: 'pre-wrap' }}>{l.text}</p>
                </details>
              ))}
              {data.learn.length === 0 && <p className="small muted">Nothing to read here yet.</p>}
            </div>
          )}
          {tab === 'practice' && (
            <div className="stack" role="tabpanel" id="p-practice" aria-labelledby="t-practice">
              {data.practices.map(p => (
                <div key={p.id} className="acard">
                  <span className="k">Practice · {p.minutes} min</span>
                  <h3>{p.title}</h3>
                  <ol>{p.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
                  {doneNow[p.id]
                    ? <div role="status"><Chip>Done today ✓</Chip><p className="small ink2" style={{ marginTop: 8 }}>Well done for making the time. That counts, however it felt.</p></div>
                    : <>
                      {p.done_before && <span className="tiny muted">You’ve done this one before.</span>}
                      <button className="btn outline sm" disabled={busy === p.id} onClick={() => complete(p.id)}>{busy === p.id ? 'Saving…' : 'Mark as done'}</button>
                    </>}
                </div>
              ))}
              {err && <p className="err" role="alert">{err}</p>}
            </div>
          )}
          <Card><p className="small muted">These are gentle self-help ideas, not treatment. If things feel heavy, Crisis Help is always one tap away.</p></Card>
        </>
      )}
    </Shell>
  )
}
