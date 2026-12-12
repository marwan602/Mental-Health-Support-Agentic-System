import { useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { api, TherapyView } from '../api'
import { Card, friendlyError, PageError, PageLoading } from '../components/ui'
import { Shell } from '../components/Shell'
import { useLoad } from '../hooks'
import { openCrisis } from '../theme'

export function SessionFeedback() {
  const { id = '' } = useParams()
  const nav = useNavigate()
  const { data, error, loading, reload } = useLoad<TherapyView>(() => api.session(id), [id])
  const [rating, setRating] = useState(0)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState<'' | 'check' | 'skip'>('')
  const [err, setErr] = useState('')

  async function save(next: string, kind: 'check' | 'skip') {
    if (!rating) return
    setBusy(kind); setErr('')
    try {
      const r = await api.sendFeedback(id, { rating, note: note.trim() || undefined })
      if (r.safety) openCrisis()
      nav(next, { replace: true })
    } catch (e) { setErr(friendlyError(e)); setBusy('') }
  }

  return (
    <Shell back={`/therapy/session/${id}/summary`} tabs={false}>
      {loading && !data && <PageLoading />}
      {error && !data && <PageError error={error} reload={reload} />}
      {data && (
        <>
          <h1>Thank you for showing up.</h1>
          <p className="muted" style={{ marginTop: -6 }}>Session {data.number} complete · a little space for you.</p>
          <fieldset className="card stack" style={{ gap: 14, border: '1px solid var(--line)' }}>
            <legend className="sr">How helpful did this session feel?</legend>
            <h2 aria-hidden="true">How helpful did this session feel?</h2>
            <div className="rate" role="group" aria-label="Helpfulness from 1 to 5">
              {[1, 2, 3, 4, 5].map(n => (
                <button key={n} type="button" aria-pressed={rating === n} aria-label={`${n}${n === 1 ? ', not helpful' : n === 5 ? ', very helpful' : ''}`} onClick={() => setRating(n)}>{n}</button>
              ))}
            </div>
            <div className="row between tiny muted"><span>1 · Not helpful</span><span>5 · Very helpful</span></div>
          </fieldset>
          <label className="f" htmlFor="fb-note">Anything you’d like us to know? (optional)</label>
          <textarea id="fb-note" className="in" rows={5} maxLength={1000} value={note} onChange={e => setNote(e.target.value)} />
          <Card mint className="stack" style={{ gap: 6 }}>
            <h2>A small check-in, next</h2>
            <p className="small ink2">The CORE-10 asks about the past week. Ten questions, around 3 minutes.</p>
          </Card>
          {err && <p className="err" role="alert">{err}</p>}
          <button className="btn primary" disabled={!rating || !!busy} onClick={() => save('/checkin', 'check')}>{busy === 'check' ? 'Saving…' : 'Save feedback & begin Progress Evaluation'}</button>
          <button className="btn text" disabled={!rating || !!busy} onClick={() => save('/home', 'skip')}>Save feedback & skip check-in for now</button>
          {!rating && <p className="tiny muted" style={{ textAlign: 'center' }}>Choose a number above to continue.</p>}
        </>
      )}
    </Shell>
  )
}
