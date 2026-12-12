import { useState } from 'react'
import { api, JournalEntry } from '../api'
import { Chip, friendlyError, Icon, PageError, PageLoading } from '../components/ui'
import { Shell } from '../components/Shell'
import { useLoad } from '../hooks'
import { openCrisis } from '../theme'

const TAGS = ['Journaling', 'Grounding', 'Gratitude']
const stamp = (iso: string) => { const d = new Date(iso); return isNaN(+d) ? iso : `${d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric' })} · ${d.toLocaleTimeString('en-GB', { hour: 'numeric', minute: '2-digit', hour12: true }).toUpperCase()}` }

export function Journal() {
  const { data, error, loading, reload } = useLoad(() => api.journal(), [])
  const [form, setForm] = useState(false)
  const [title, setTitle] = useState('')
  const [body, setBody] = useState('')
  const [tag, setTag] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [open, setOpen] = useState<string | null>(null)
  const [confirm, setConfirm] = useState<string | null>(null)

  async function save() {
    if (!body.trim() || busy) return
    setBusy(true); setErr('')
    try {
      const r = await api.addJournal({ title: title.trim() || undefined, body: body.trim(), tag: tag || undefined })
      setTitle(''); setBody(''); setTag(''); setForm(false)
      if (r.safety) openCrisis()
      await reload()
    } catch (e) { setErr(friendlyError(e)) } finally { setBusy(false) }
  }
  async function del(id: string) {
    try { await api.deleteJournal(id); setConfirm(null); await reload() } catch (e) { setErr(friendlyError(e)) }
  }
  const entries: JournalEntry[] = data?.entries ?? []

  return (
    <Shell back="/activities">
      <h1>Journal</h1>
      <div className="row between">
        <h2 style={{ fontSize: 20 }}>Previous entries</h2>
        <button className="btn sm outline" style={{ background: 'var(--card)', border: 0 }} onClick={() => setForm(f => !f)} aria-expanded={form}><span aria-hidden="true">+</span> New entry</button>
      </div>
      {form && (
        <form className="stack card" style={{ gap: 12 }} onSubmit={e => { e.preventDefault(); save() }} aria-label="New journal entry">
          <label className="f">Title (optional)<input className="in" value={title} maxLength={120} onChange={e => setTitle(e.target.value)} /></label>
          <label className="f">What’s on your mind?<textarea className="in" rows={6} maxLength={8000} value={body} onChange={e => setBody(e.target.value)} required /></label>
          <div role="group" aria-label="Tag (optional)" className="row" style={{ flexWrap: 'wrap', gap: 8 }}>
            {TAGS.map(t => <button type="button" key={t} className="chip" aria-pressed={tag === t} onClick={() => setTag(tag === t ? '' : t)}>{t}</button>)}
          </div>
          {err && <p className="err" role="alert">{err}</p>}
          <div className="row"><button className="btn primary" type="submit" disabled={!body.trim() || busy}>{busy ? 'Saving…' : 'Save entry'}</button>
            <button className="btn text auto" type="button" onClick={() => setForm(false)}>Cancel</button></div>
        </form>
      )}
      {loading && !data && <PageLoading />}
      {error && !data && <PageError error={error} reload={reload} />}
      {data && entries.length === 0 && !form && <p className="muted">Nothing here yet. Your entries are private, and you can write as little or as much as you like.</p>}
      {entries.map(e => {
        const isOpen = open === e.id
        return (
          <article key={e.id} className="entry">
            <h3>{e.title || 'Untitled entry'}</h3>
            <span className="small muted">{stamp(e.at)}</span>
            <p className={isOpen ? 'body' : 'body small'} style={isOpen ? undefined : { display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical', overflow: 'hidden' }}>{e.body}</p>
            {e.tag && <div><Chip>{e.tag}</Chip></div>}
            <div className="row between">
              <button className="linkbtn" style={{ padding: 0 }} aria-expanded={isOpen} onClick={() => setOpen(isOpen ? null : e.id)}>{isOpen ? 'Close entry ↑' : 'Open entry →'}</button>
              {confirm === e.id ? (
                <span className="row" style={{ gap: 4 }} role="alertdialog" aria-label="Confirm delete">
                  <span className="small">Delete this entry?</span>
                  <button className="linkbtn danger" onClick={() => del(e.id)}>Delete</button>
                  <button className="linkbtn" onClick={() => setConfirm(null)}>Keep</button>
                </span>
              ) : <button className="linkbtn danger" onClick={() => setConfirm(e.id)} aria-label={`Delete ${e.title || 'entry'}`}>Delete</button>}
            </div>
          </article>
        )
      })}
      <p className="tiny muted"><Icon name="check" /> Entries are private to you. Crisis Help is always one tap away.</p>
    </Shell>
  )
}
